"""PDF standard security handler, pure standard library.

Many publisher PDFs are "permissions encrypted": /Encrypt is present but the
user password is empty, so any viewer opens them. Naive extractors that skip
decryption silently produce empty text on exactly these files -- which are
common among IEEE / Elsevier / ACS / CNKI downloads. This module implements
the standard security handler so the reader keeps its text layer.

Supported:
  V=1,2  RC4 40..128 bit      (R=2,3)
  V=4    /StmF /StrF crypt filters, CFM = V2 (RC4) or AESV2 (AES-128)
  V=5    AESV3, R=5 (SHA-256) and R=6 (SHA-256 + iterative hash)

AES is implemented from the FIPS-197 definition rather than a transcribed
S-box table, then checked against the published test vectors in self_check().
"""

import hashlib
import struct

# --------------------------------------------------------------- GF(2^8) / AES

_EXP = [0] * 512
_LOG = [0] * 256


def _init_tables():
    x = 1
    for i in range(255):
        _EXP[i] = x
        _LOG[x] = i
        x ^= (x << 1) ^ (0x11B if x & 0x80 else 0)
        x &= 0xFF
        x ^= 0  # keep flake quiet about the conditional expression above
    for i in range(255, 512):
        _EXP[i] = _EXP[i - 255]


_init_tables()


def _mul(a, b):
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _rotl8(v, n):
    return ((v << n) | (v >> (8 - n))) & 0xFF


def _build_sbox():
    sbox = [0] * 256
    for i in range(256):
        inv = 0 if i == 0 else _EXP[255 - _LOG[i]]
        sbox[i] = (inv ^ _rotl8(inv, 1) ^ _rotl8(inv, 2)
                   ^ _rotl8(inv, 3) ^ _rotl8(inv, 4) ^ 0x63)
    return sbox


SBOX = _build_sbox()
INV_SBOX = [0] * 256
for _i, _v in enumerate(SBOX):
    INV_SBOX[_v] = _i
MUL2 = [_mul(x, 2) for x in range(256)]
MUL3 = [_mul(x, 3) for x in range(256)]
MUL9 = [_mul(x, 9) for x in range(256)]
MUL11 = [_mul(x, 11) for x in range(256)]
MUL13 = [_mul(x, 13) for x in range(256)]
MUL14 = [_mul(x, 14) for x in range(256)]


def _expand_key(key):
    nk = len(key) // 4
    if nk not in (4, 6, 8):
        raise ValueError("bad AES key size %d" % len(key))
    nr = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (nr + 1)):
        temp = list(w[i - 1])
        if i % nk == 0:
            temp = temp[1:] + temp[:1]
            temp = [SBOX[b] for b in temp]
            temp[0] ^= rcon
            rcon = MUL2[rcon]
        elif nk > 6 and i % nk == 4:
            temp = [SBOX[b] for b in temp]
        w.append([w[i - nk][j] ^ temp[j] for j in range(4)])
    return [sum(w[4 * r:4 * r + 4], []) for r in range(nr + 1)], nr


def _add_round_key(state, rk):
    return [state[i] ^ rk[i] for i in range(16)]


def _shift_rows(s):
    return [s[0], s[5], s[10], s[15],
            s[4], s[9], s[14], s[3],
            s[8], s[13], s[2], s[7],
            s[12], s[1], s[6], s[11]]


def _inv_shift_rows(s):
    return [s[0], s[13], s[10], s[7],
            s[4], s[1], s[14], s[11],
            s[8], s[5], s[2], s[15],
            s[12], s[9], s[6], s[3]]


def _mix_columns(s):
    out = [0] * 16
    for c in range(4):
        a = s[4 * c:4 * c + 4]
        out[4 * c + 0] = MUL2[a[0]] ^ MUL3[a[1]] ^ a[2] ^ a[3]
        out[4 * c + 1] = a[0] ^ MUL2[a[1]] ^ MUL3[a[2]] ^ a[3]
        out[4 * c + 2] = a[0] ^ a[1] ^ MUL2[a[2]] ^ MUL3[a[3]]
        out[4 * c + 3] = MUL3[a[0]] ^ a[1] ^ a[2] ^ MUL2[a[3]]
    return out


def _inv_mix_columns(s):
    out = [0] * 16
    for c in range(4):
        a = s[4 * c:4 * c + 4]
        out[4 * c + 0] = MUL14[a[0]] ^ MUL11[a[1]] ^ MUL13[a[2]] ^ MUL9[a[3]]
        out[4 * c + 1] = MUL9[a[0]] ^ MUL14[a[1]] ^ MUL11[a[2]] ^ MUL13[a[3]]
        out[4 * c + 2] = MUL13[a[0]] ^ MUL9[a[1]] ^ MUL14[a[2]] ^ MUL11[a[3]]
        out[4 * c + 3] = MUL11[a[0]] ^ MUL13[a[1]] ^ MUL9[a[2]] ^ MUL14[a[3]]
    return out


def encrypt_block(rk_list, nr, block):
    state = _add_round_key(list(block), rk_list[0])
    for rnd in range(1, nr):
        state = [SBOX[b] for b in state]
        state = _shift_rows(state)
        state = _mix_columns(state)
        state = _add_round_key(state, rk_list[rnd])
    state = [SBOX[b] for b in state]
    state = _shift_rows(state)
    return bytes(_add_round_key(state, rk_list[nr]))


def decrypt_block(rk_list, nr, block):
    state = _add_round_key(list(block), rk_list[nr])
    for rnd in range(nr - 1, 0, -1):
        state = _inv_shift_rows(state)
        state = [INV_SBOX[b] for b in state]
        state = _add_round_key(state, rk_list[rnd])
        state = _inv_mix_columns(state)
    state = _inv_shift_rows(state)
    state = [INV_SBOX[b] for b in state]
    return bytes(_add_round_key(state, rk_list[0]))


def aes_cbc_decrypt(key, data, iv=None):
    """CBC decrypt; without an explicit iv the first block is the IV.
    PKCS#5 padding is stripped when it looks valid (streams may omit it)."""
    if not data:
        return b""
    rk_list, nr = _expand_key(key)
    if iv is None:
        iv, data = data[:16], data[16:]
    prev = iv
    out = bytearray()
    for i in range(0, len(data) - len(data) % 16, 16):
        blk = data[i:i + 16]
        dec = decrypt_block(rk_list, nr, blk)
        out += bytes(x ^ y for x, y in zip(dec, prev))
        prev = blk
    if out and 1 <= out[-1] <= 16 and out.endswith(bytes([out[-1]]) * out[-1]):
        out = out[:-out[-1]]
    return bytes(out)


def aes_cbc_encrypt(key, iv, data):
    """CBC encrypt without padding (used by the R6 hash loop)."""
    rk_list, nr = _expand_key(key)
    prev = iv
    out = bytearray()
    for i in range(0, len(data) - len(data) % 16, 16):
        blk = bytes(x ^ y for x, y in zip(data[i:i + 16], prev))
        prev = encrypt_block(rk_list, nr, blk)
        out += prev
    return bytes(out)


def rc4(key, data):
    s = list(range(256))
    j = 0
    klen = len(key) or 1
    for i in range(256):
        j = (j + s[i] + key[i % klen]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray(len(data))
    i = j = 0
    for n, ch in enumerate(data):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out[n] = ch ^ s[(s[i] + s[j]) & 0xFF]
    return bytes(out)


# ------------------------------------------------------- standard security

PAD = bytes([
    0x28, 0xBF, 0x4E, 0x5E, 0x4E, 0x75, 0x8A, 0x41, 0x64, 0x00, 0x4E, 0x56,
    0xFF, 0xFA, 0x01, 0x08, 0x2E, 0x2E, 0x00, 0xB6, 0xD0, 0x68, 0x3E, 0x80,
    0x2F, 0x0C, 0xA9, 0xFE, 0x64, 0x53, 0x69, 0x7A])


def _md5(data):
    return hashlib.md5(data).digest()


def _hash2b(password, salt, udata=b""):
    """Algorithm 2.B: iterative hash used by R=6."""
    k = hashlib.sha256(password + salt + udata).digest()
    rnd = 0
    while True:
        k1 = (password + k + udata) * 64
        e = aes_cbc_encrypt(k[:16], k[16:32], k1)
        mod = sum(e[:16]) % 3
        if mod == 0:
            k = hashlib.sha256(e).digest()
        elif mod == 1:
            k = hashlib.sha384(e).digest()
        else:
            k = hashlib.sha512(e).digest()
        rnd += 1
        if rnd >= 64 and e[-1] <= rnd - 32:
            break
    return k[:32]


class StandardSecurity(object):
    """Decrypts strings and streams for the standard security handler."""

    def __init__(self, enc, file_id, doc=None):
        self.note = ""
        self.ok = False
        self.key = b""
        self.v = int(enc.get("V") or 0)
        self.r = int(enc.get("R") or 0)
        self.length = int(enc.get("Length") or 40)
        self.o = enc.get("O") or b""
        self.u = enc.get("U") or b""
        self.p = int(enc.get("P") or 0)
        self.encrypt_metadata = enc.get("EncryptMetadata")
        if self.encrypt_metadata is None:
            self.encrypt_metadata = True
        self.file_id = file_id or b""
        self.stm_method = "V2"
        self.str_method = "V2"
        self._aes256 = self.v == 5
        if self._aes256:
            self.stm_method = self.str_method = "AESV3"
            self.key = self._key_v5(enc)
        else:
            self.key = self._key_legacy(enc)
        if self.key:
            self.ok = self._verify_user()

    # -- key derivation --------------------------------------------------
    def _key_legacy(self, enc):
        n = 5 if self.r == 2 else max(5, self.length // 8)
        buf = PAD + self.o[:32] + struct.pack("<i", self.p) + self.file_id
        if self.r >= 4 and not self.encrypt_metadata:
            buf += b"\xff\xff\xff\xff"
        h = _md5(buf)
        if self.r >= 3:
            for _ in range(50):
                h = _md5(h[:n])
        key = h[:n]
        cf = enc.get("CF")
        stmf = str(enc.get("StmF") or "")
        strf = str(enc.get("StrF") or "")
        self.stm_method = self._cfm(cf, stmf)
        self.str_method = self._cfm(cf, strf)
        return key

    def _cfm(self, cf, name):
        if self.v < 4 or not isinstance(cf, dict):
            return "V2"
        if name == "Identity":
            return "None"
        sub = cf.get(name)
        if sub is None and cf:
            sub = list(cf.values())[0]
        if isinstance(sub, dict):
            cfm = str(sub.get("CFM") or "V2")
            if cfm:
                return cfm
        return "V2"

    def _key_v5(self, enc):
        ue = enc.get("UE") or b""
        u = self.u
        if len(u) < 48 or len(ue) < 32:
            self.note = "V5 security dict incomplete"
            return b""
        vsalt, ksalt = u[32:40], u[40:48]
        pw = b""
        # ISO 32000-2 alg. 2.A: the validation salt only checks the password;
        # the *key* salt derives the intermediate key that unwraps UE.
        if self.r == 5:
            inter = hashlib.sha256(pw + ksalt).digest()
        else:
            inter = _hash2b(pw, ksalt)
        fk = aes_cbc_decrypt(inter, ue, iv=b"\x00" * 16)
        if len(fk) < 32:
            self.note = "AES-256 file key unavailable"
            return b""
        self._ksalt = ksalt
        return fk[:32]

    # -- password check --------------------------------------------------
    def _verify_user(self):
        if self._aes256:
            u = self.u
            if self.r == 5:
                got = hashlib.sha256(b"" + u[32:40]).digest()
            else:
                got = _hash2b(b"", u[32:40])
            if got != u[:32]:
                self.note = "user password required"
                return False
            return True
        if self.r == 2:
            return rc4(self.key, PAD)[:32] == self.u[:32]
        h = _md5(PAD + self.file_id)
        for _ in range(50):
            h = _md5(h[:len(self.key)])
        k = h[:len(self.key)]
        x = rc4(k, PAD)
        for i in range(1, 20):
            x = rc4(bytes(b ^ i for b in k), x)
        if x[:16] != self.u[:16]:
            self.note = "user password required"
            return False
        return True

    # -- object decryption ----------------------------------------------
    def _obj_key(self, num, gen, method):
        n = len(self.key)
        buf = self.key + struct.pack("<i", num)[:3] + struct.pack("<i", gen)[:2]
        if method in ("AESV2", "AESV3"):
            buf += b"sAlT"
        return _md5(buf)[:min(n + 5, 16)]

    def decrypt(self, data, num=0, gen=0, method=None):
        method = method or self.stm_method
        if method == "None" or not self.ok or not data:
            return data
        if method == "V2":
            return rc4(self._obj_key(num, gen, method), data)
        if method == "AESV2":
            return aes_cbc_decrypt(self._obj_key(num, gen, method), data)
        if method == "AESV3":
            return aes_cbc_decrypt(self.key, data)
        return data


def self_check():
    """FIPS-197 vectors + RC4 vector. Returns list of failures."""
    bad = []
    k128 = bytes(range(16))
    pt = bytes.fromhex("00112233445566778899aabbccddeeff")
    want = bytes.fromhex("69c4e0d86a7b0430d8cdb78070b4c55a")
    rk, nr = _expand_key(k128)
    if encrypt_block(rk, nr, pt) != want:
        bad.append("AES-128 encrypt")
    if decrypt_block(rk, nr, want) != pt:
        bad.append("AES-128 decrypt")
    k256 = bytes(range(32))
    want256 = bytes.fromhex("8ea2b7ca516745bfeafc49904b496089")
    rk, nr = _expand_key(k256)
    if encrypt_block(rk, nr, pt) != want256:
        bad.append("AES-256 encrypt")
    if decrypt_block(rk, nr, want256) != pt:
        bad.append("AES-256 decrypt")
    if SBOX[0] != 0x63 or SBOX[1] != 0x7C or SBOX[0x53] != 0xED:
        bad.append("S-box")
    if rc4(b"Key", b"Plaintext") != bytes.fromhex("bbf316e8d940af0ad3"):
        bad.append("RC4")
    return bad


if __name__ == "__main__":
    fails = self_check()
    print("pdfcrypt self-check:", "PASS" if not fails else "FAIL " + ", ".join(fails))
