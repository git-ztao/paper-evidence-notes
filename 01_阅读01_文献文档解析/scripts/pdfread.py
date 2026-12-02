#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A tolerant, dependency-free PDF text+layout reader.

    from pdfread import PDFDocument
    doc = PDFDocument(path)
    for page in doc.pages:
        for run in page.runs:
            print(page.index, round(run.x), round(run.y), run.size, run.text)

Why it exists
-------------
The evaluation image ships no poppler, no mutool and no pdfminer, so a parse
skill that only wraps a CLI is a dead end there.  This module reads the file
itself: object scan (including compressed object streams), Flate/ASCII85/
ASCIIHex + PNG predictor filters, page tree, font ToUnicode CMaps, and a content
stream interpreter that keeps the text matrix and CTM, so every run carries real
device-space coordinates.

What it deliberately does not do
--------------------------------
It does not render, does not OCR, does not repair damaged xref tables beyond
scanning for objects, and does not guess the scientific meaning of a glyph.  If
a page has no text operators it says so instead of inventing text.
"""

import re
import zlib

try:
    import pdfcrypt
except ImportError:  # pragma: no cover
    from . import pdfcrypt

WS = b"\x00\t\n\x0c\r "
DELIM = b"()<>[]{}/%"


# ------------------------------------------------------------------ objects

class Ref(object):
    __slots__ = ("num", "gen")

    def __init__(self, num, gen):
        self.num, self.gen = num, gen

    def __repr__(self):
        return "Ref(%d,%d)" % (self.num, self.gen)


class Name(str):
    pass


class Stream(object):
    __slots__ = ("dic", "raw", "num", "gen")

    def __init__(self, dic, raw, num=0, gen=0):
        self.dic, self.raw = dic, raw
        self.num, self.gen = num, gen


class Lexer(object):
    def __init__(self, buf, pos=0):
        self.buf, self.pos = buf, pos

    def skip_ws(self):
        n = len(self.buf)
        while self.pos < n:
            c = self.buf[self.pos]
            if c in WS:
                self.pos += 1
            elif c == 0x25:                       # % comment
                while self.pos < n and self.buf[self.pos] not in b"\r\n":
                    self.pos += 1
            else:
                return
        return

    def parse(self):
        self.skip_ws()
        if self.pos >= len(self.buf):
            return None
        c = self.buf[self.pos:self.pos + 1]
        if c == b"/":
            return self._name()
        if c == b"(":
            return self._string()
        if c == b"<":
            if self.buf[self.pos:self.pos + 2] == b"<<":
                return self._dict()
            return self._hexstring()
        if c == b"[":
            return self._array()
        if c in b"+-.0123456789":
            return self._number_or_ref()
        return self._keyword()

    def _name(self):
        self.pos += 1
        start = self.pos
        n = len(self.buf)
        while self.pos < n and self.buf[self.pos] not in WS and self.buf[self.pos] not in DELIM:
            self.pos += 1
        raw = self.buf[start:self.pos]
        raw = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), raw)
        return Name(raw.decode("latin-1"))

    def _string(self):
        self.pos += 1
        out = bytearray()
        depth = 1
        n = len(self.buf)
        while self.pos < n:
            c = self.buf[self.pos]
            if c == 0x5C:                          # backslash
                self.pos += 1
                if self.pos >= n:
                    break
                e = self.buf[self.pos]
                mapping = {0x6e: 10, 0x72: 13, 0x74: 9, 0x62: 8, 0x66: 12,
                           0x28: 40, 0x29: 41, 0x5C: 92}
                if e in mapping:
                    out.append(mapping[e])
                    self.pos += 1
                elif 0x30 <= e <= 0x37:
                    oct_digits = bytearray()
                    for _ in range(3):
                        if self.pos < n and 0x30 <= self.buf[self.pos] <= 0x37:
                            oct_digits.append(self.buf[self.pos])
                            self.pos += 1
                        else:
                            break
                    out.append(int(oct_digits.decode("latin-1"), 8) & 0xFF)
                elif e in (0x0A, 0x0D):
                    self.pos += 1
                    if e == 0x0D and self.pos < n and self.buf[self.pos] == 0x0A:
                        self.pos += 1
                else:
                    out.append(e)
                    self.pos += 1
                continue
            if c == 0x28:
                depth += 1
            elif c == 0x29:
                depth -= 1
                if depth == 0:
                    self.pos += 1
                    break
            out.append(c)
            self.pos += 1
        return bytes(out)

    def _hexstring(self):
        self.pos += 1
        start = self.pos
        while self.pos < len(self.buf) and self.buf[self.pos] != 0x3E:
            self.pos += 1
        raw = re.sub(rb"[^0-9A-Fa-f]", b"", self.buf[start:self.pos])
        self.pos += 1
        if len(raw) % 2:
            raw += b"0"
        return bytes.fromhex(raw.decode("latin-1"))

    def _array(self):
        self.pos += 1
        out = []
        while True:
            self.skip_ws()
            if self.pos >= len(self.buf):
                return out
            if self.buf[self.pos] == 0x5D:
                self.pos += 1
                return out
            val = self.parse()
            if val is _END:
                return out
            out.append(val)

    def _dict(self):
        self.pos += 2
        out = {}
        while True:
            self.skip_ws()
            if self.pos >= len(self.buf):
                return out
            if self.buf[self.pos:self.pos + 2] == b">>":
                self.pos += 2
                return out
            key = self.parse()
            if key is _END:
                return out
            val = self.parse()
            if isinstance(key, Name):
                out[str(key)] = val

    def _number_or_ref(self):
        start = self.pos
        n = len(self.buf)
        while self.pos < n and self.buf[self.pos] in b"+-.0123456789":
            self.pos += 1
        raw = self.buf[start:self.pos].decode("latin-1")
        try:
            ival = int(raw)
        except ValueError:
            try:
                return float(raw)
            except ValueError:
                return 0
        # look ahead for "gen R"
        save = self.pos
        self.skip_ws()
        gstart = self.pos
        while self.pos < n and self.buf[self.pos] in b"0123456789":
            self.pos += 1
        if self.pos > gstart:
            gen = self.buf[gstart:self.pos].decode("latin-1")
            self.skip_ws()
            if self.pos < n and self.buf[self.pos:self.pos + 1] == b"R":
                self.pos += 1
                return Ref(ival, int(gen))
        self.pos = save
        return ival

    def _keyword(self):
        start = self.pos
        n = len(self.buf)
        while self.pos < n and self.buf[self.pos] not in WS and self.buf[self.pos] not in DELIM:
            self.pos += 1
        word = self.buf[start:self.pos].decode("latin-1")
        if word == "true":
            return True
        if word == "false":
            return False
        if word == "null":
            return None
        if word == "":
            self.pos += 1
            return None
        return Key(word)


class Key(str):
    """A bare content-stream operator."""
    pass


_END = object()


# ------------------------------------------------------------------ filters

def _png_unpredict(data, columns, colors, bpc):
    bpp = max(1, (colors * bpc + 7) // 8)
    row_len = (columns * colors * bpc + 7) // 8
    out = bytearray()
    prev = bytearray(row_len)
    i = 0
    while i + row_len < len(data) + 1:
        tag = data[i]
        row = bytearray(data[i + 1:i + 1 + row_len])
        if len(row) < row_len:
            row += bytes(row_len - len(row))
        for x in range(row_len):
            left = row[x - bpp] if x >= bpp else 0
            up = prev[x]
            ul = prev[x - bpp] if x >= bpp else 0
            if tag == 1:
                row[x] = (row[x] + left) & 0xFF
            elif tag == 2:
                row[x] = (row[x] + up) & 0xFF
            elif tag == 3:
                row[x] = (row[x] + ((left + up) >> 1)) & 0xFF
            elif tag == 4:
                p = left + up - ul
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - ul)
                pr = left if (pa <= pb and pa <= pc) else (up if pb <= pc else ul)
                row[x] = (row[x] + pr) & 0xFF
        out += row
        prev = row
        i += row_len + 1
    return bytes(out)


def _flate(data, parms):
    try:
        out = zlib.decompress(data)
    except zlib.error:
        try:
            out = zlib.decompressobj().decompress(data)
        except zlib.error:
            return b""
    if isinstance(parms, dict) and int(parms.get("Predictor", 1) or 1) >= 10:
        out = _png_unpredict(out, int(parms.get("Columns", 1) or 1),
                             int(parms.get("Colors", 1) or 1),
                             int(parms.get("BitsPerComponent", 8) or 8))
    return out


def _ascii85(data):
    data = re.sub(rb"\s", b"", data)
    if data.startswith(b"<~"):
        data = data[2:]
    end = data.find(b"~>")
    if end >= 0:
        data = data[:end]
    out = bytearray()
    group = []
    for ch in data:
        if ch == 0x7A and not group:                 # 'z'
            out += b"\x00\x00\x00\x00"
            continue
        group.append(ch - 33)
        if len(group) == 5:
            val = 0
            for g in group:
                val = val * 85 + g
            out += val.to_bytes(4, "big")
            group = []
    if group:
        pad = 5 - len(group)
        group += [84] * pad
        val = 0
        for g in group:
            val = val * 85 + g
        out += val.to_bytes(4, "big")[:4 - pad]
    return bytes(out)


def decode_stream(stream, sec=None):
    data = stream.raw
    dic = stream.dic
    if sec is not None and getattr(sec, "ok", False):
        try:
            data = sec.decrypt(data, getattr(stream, "num", 0),
                               getattr(stream, "gen", 0))
        except Exception:                              # noqa: BLE001
            pass
    filters = dic.get("Filter")
    parms = dic.get("DecodeParms") or dic.get("DP")
    if filters is None:
        return data
    if not isinstance(filters, list):
        filters = [filters]
        parms = [parms]
    elif not isinstance(parms, list):
        parms = [parms] * len(filters)
    for f, p in zip(filters, parms):
        name = str(f)
        if name in ("FlateDecode", "Fl"):
            data = _flate(data, p)
        elif name in ("ASCII85Decode", "A85"):
            data = _ascii85(data)
        elif name in ("ASCIIHexDecode", "AHx"):
            raw = re.sub(rb"[^0-9A-Fa-f]", b"", data.split(b">")[0])
            if len(raw) % 2:
                raw += b"0"
            data = bytes.fromhex(raw.decode("latin-1"))
        else:
            return b""                                # unsupported: say nothing
    return data


# ------------------------------------------------------------------- fonts

class Font(object):
    def __init__(self, pdf, dic):
        self.name = ""
        self.two_byte = False
        self.tounicode = {}
        self.widths = {}
        self.default_width = None
        if not isinstance(dic, dict):
            return
        subtype = str(dic.get("Subtype") or "")
        enc = dic.get("Encoding")
        if subtype == "Type0" or str(enc) in ("Identity-H", "Identity-V"):
            self.two_byte = True
        elif isinstance(enc, dict) and str(enc.get("Type") or "") == "Encoding":
            self.two_byte = True
        tu = pdf.resolve(dic.get("ToUnicode"))
        if isinstance(tu, Stream):
            self.tounicode = _parse_tounicode(decode_stream(tu, pdf.security))
        if self.two_byte:
            try:
                desc = pdf.resolve((dic.get("DescendantFonts") or [None])[0])
                self.default_width = float(desc.get("DW", 1000) or 1000) / 1000.0
                pdf._load_cid_widths(self, desc)
            except Exception:                          # noqa: BLE001
                self.default_width = 1.0
        else:
            first = dic.get("FirstChar")
            widths = pdf.resolve(dic.get("Widths"))
            if isinstance(first, int) and isinstance(widths, list):
                for i, w in enumerate(widths):
                    w = pdf.resolve(w)
                    if isinstance(w, (int, float)):
                        self.widths[first + i] = float(w) / 1000.0
                self.default_width = 0.5

    def decode(self, raw):
        if not raw:
            return ""
        if self.two_byte:
            codes = [(raw[i] << 8) | (raw[i + 1] if i + 1 < len(raw) else 0)
                     for i in range(0, len(raw), 2)]
        else:
            codes = list(raw)
        if self.tounicode:
            out = []
            for c in codes:
                u = self.tounicode.get(c)
                if u is None:
                    u = self.tounicode.get(c & 0xFF, "")
                out.append(u)
            return "".join(out)
        # No ToUnicode: fall back to Latin-1 for simple fonts; for 2-byte fonts an
        # unmapped CID is unknowable, so emit the replacement char rather than
        # pretend a letter.
        if self.two_byte:
            return "\ufffd" * len(codes)
        return "".join(chr(c) for c in codes)

    def width(self, raw):
        if not raw:
            return 0.0
        if self.two_byte:
            codes = [(raw[i] << 8) | (raw[i + 1] if i + 1 < len(raw) else 0)
                     for i in range(0, len(raw), 2)]
        else:
            codes = list(raw)
        total = 0.0
        for c in codes:
            w = self.widths.get(c)
            if w is None:
                w = self.default_width if self.default_width is not None else (
                    1.0 if self.two_byte else 0.5)
            total += w
        return total


def _parse_tounicode(data):
    """Parse bfchar/bfrange mappings.  Returns {code:int -> str}."""
    mapping = {}
    text = data.decode("latin-1", errors="replace")

    def hex_to_str(hexstr):
        hexstr = re.sub(r"\s", "", hexstr)
        if len(hexstr) % 4:
            hexstr = hexstr.zfill(4) if len(hexstr) <= 4 else hexstr + "0" * (4 - len(hexstr) % 4)
        try:
            raw = bytes.fromhex(hexstr)
        except ValueError:
            return ""
        try:
            return raw.decode("utf-16-be")
        except UnicodeDecodeError:
            return raw.decode("latin-1")

    for block in re.findall(r"beginbfchar(.*?)endbfchar", text, re.S):
        for src, dst in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>", block):
            try:
                mapping[int(src, 16)] = hex_to_str(dst)
            except ValueError:
                continue
    for block in re.findall(r"beginbfrange(.*?)endbfrange", text, re.S):
        for lo, hi, rest in re.findall(
                r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(\[[^\]]*\]|<[0-9A-Fa-f]*>)", block):
            try:
                a, b = int(lo, 16), int(hi, 16)
            except ValueError:
                continue
            if b - a > 65535 or b < a:
                continue
            if rest.startswith("["):
                items = re.findall(r"<([0-9A-Fa-f]*)>", rest)
                for k, item in enumerate(items):
                    if a + k > b:
                        break
                    mapping[a + k] = hex_to_str(item)
            else:
                base = hex_to_str(rest[1:-1])
                if not base:
                    continue
                for k in range(b - a + 1):
                    mapping[a + k] = base[:-1] + chr(ord(base[-1]) + k) if base else ""
    return mapping


# ------------------------------------------------------------------- pages

class Run(object):
    __slots__ = ("x", "y", "x_end", "size", "text", "font")

    def __init__(self, x, y, x_end, size, text, font):
        self.x, self.y, self.x_end, self.size, self.text, self.font = x, y, x_end, size, text, font

    def __repr__(self):
        return "Run(%.1f,%.1f,%.1f,%s)" % (self.x, self.y, self.size, self.text[:20])


class Page(object):
    def __init__(self, index, width, height, rotate):
        self.index = index
        self.width = width
        self.height = height
        self.rotate = rotate
        self.runs = []
        self.rules = []
        self.raw_ops = 0
        self.notes = []


OBJ_RE = re.compile(rb"(?<![0-9])(\d{1,7})\s+(\d{1,5})\s+obj\b")


class PDFDocument(object):
    def __init__(self, path, max_pages=400):
        self.path = path
        with open(path, "rb") as fh:
            self.data = fh.read()
        self.objects = {}
        self.trailer = {}
        self.notes = []
        self.security = None
        self._scan_objects()
        self._find_trailer()
        self._init_security()
        self._expand_object_streams()
        self._find_trailer()
        self.pages = []
        self._build_pages(max_pages)

    # -- encryption ------------------------------------------------------
    def _init_security(self):
        enc = self.resolve(self.trailer.get("Encrypt"))
        if not isinstance(enc, dict):
            return
        ids = self.resolve(self.trailer.get("ID"))
        file_id = b""
        if isinstance(ids, list) and ids:
            first = self.resolve(ids[0])
            if isinstance(first, bytes):
                file_id = first
        try:
            self.security = pdfcrypt.StandardSecurity(enc, file_id)
        except Exception as exc:                       # noqa: BLE001
            self.notes.append("encryption unsupported: %s" % exc)
            return
        if not self.security.ok:
            self.notes.append("encrypted document: %s; text layer unavailable"
                              % (self.security.note or "cannot decrypt"))
        elif self.security._aes256:
            self.notes.append("decrypted AES-256 (V5/R%d)" % self.security.r)
        else:
            self.notes.append("decrypted RC4/AES (V%d/R%d, %s)"
                              % (self.security.v, self.security.r,
                                 self.security.stm_method))

    # -- object level ----------------------------------------------------
    def _scan_objects(self):
        data = self.data
        for m in OBJ_RE.finditer(data):
            num = int(m.group(1))
            lex = Lexer(data, m.end())
            try:
                obj = lex.parse()
            except Exception:                          # noqa: BLE001
                continue
            if isinstance(obj, dict):
                save = lex.pos
                lex.skip_ws()
                if data[lex.pos:lex.pos + 6] == b"stream":
                    pos = lex.pos + 6
                    if data[pos:pos + 2] == b"\r\n":
                        pos += 2
                    elif data[pos:pos + 1] in (b"\n", b"\r"):
                        pos += 1
                    length = obj.get("Length")
                    raw = None
                    if isinstance(length, int) and length >= 0:
                        probe = data[pos:pos + length]
                        after = data[pos + length:pos + length + 20]
                        if b"endstream" in after:
                            raw = probe
                    if raw is None:
                        end = data.find(b"endstream", pos)
                        raw = data[pos:end] if end > 0 else b""
                    obj = Stream(obj, raw, num, int(m.group(2)))
                else:
                    lex.pos = save
            self.objects[num] = obj

    def _expand_object_streams(self):
        extra = {}
        for num, obj in list(self.objects.items()):
            if not isinstance(obj, Stream):
                continue
            if str(obj.dic.get("Type") or "") != "ObjStm":
                continue
            data = decode_stream(obj, self.security)
            if not data:
                continue
            first = obj.dic.get("First")
            count = obj.dic.get("N")
            if not isinstance(first, int) or not isinstance(count, int):
                continue
            header = data[:first].split()
            pairs = []
            for i in range(0, min(len(header), count * 2) - 1, 2):
                try:
                    pairs.append((int(header[i]), int(header[i + 1])))
                except ValueError:
                    break
            for objnum, off in pairs:
                if objnum in self.objects:
                    continue
                lex = Lexer(data, first + off)
                try:
                    extra[objnum] = lex.parse()
                except Exception:                      # noqa: BLE001
                    continue
        self.objects.update(extra)

    def _find_trailer(self):
        for m in re.finditer(rb"trailer", self.data):
            lex = Lexer(self.data, m.end())
            try:
                t = lex.parse()
            except Exception:                          # noqa: BLE001
                continue
            if isinstance(t, dict):
                self.trailer.update(t)
        if "Root" not in self.trailer:
            for num, obj in self.objects.items():
                if isinstance(obj, dict) and str(obj.get("Type") or "") == "Catalog":
                    self.trailer["Root"] = Ref(num, 0)
                    break

    def resolve(self, obj, depth=0):
        while isinstance(obj, Ref) and depth < 32:
            obj = self.objects.get(obj.num)
            depth += 1
        return obj

    def _load_cid_widths(self, font, desc):
        w = self.resolve(desc.get("W"))
        if not isinstance(w, list):
            return
        i = 0
        while i < len(w):
            start = self.resolve(w[i])
            if isinstance(start, list):
                for k, val in enumerate(start):
                    val = self.resolve(val)
                    if isinstance(val, (int, float)):
                        font.widths[k] = float(val) / 1000.0
                i += 1
                continue
            if i + 1 >= len(w):
                break
            nxt = self.resolve(w[i + 1])
            if isinstance(nxt, list):
                for k, val in enumerate(nxt):
                    val = self.resolve(val)
                    if isinstance(val, (int, float)):
                        font.widths[int(start) + k] = float(val) / 1000.0
                i += 2
            else:
                i += 3

    # -- page level ------------------------------------------------------
    def _build_pages(self, max_pages):
        collected = []
        root = self.resolve(self.trailer.get("Root"))
        pages_ref = root.get("Pages") if isinstance(root, dict) else None
        seen = set()

        def walk(node, inherited, depth=0):
            node = self.resolve(node)
            if not isinstance(node, dict) or depth > 40:
                return
            here = dict(inherited)
            for key in ("Resources", "MediaBox", "Rotate"):
                if key in node:
                    here[key] = node[key]
            kids = self.resolve(node.get("Kids"))
            if isinstance(kids, list):
                for kid in kids:
                    walk(kid, here, depth + 1)
                return
            if str(node.get("Type") or "") == "Page" or "Contents" in node:
                collected.append((node, here))

        if pages_ref is not None:
            walk(pages_ref, {})
        if not collected:
            for num in sorted(self.objects):
                obj = self.objects[num]
                if isinstance(obj, dict) and str(obj.get("Type") or "") == "Page":
                    collected.append((obj, {k: obj[k] for k in
                                            ("Resources", "MediaBox", "Rotate") if k in obj}))
            if collected:
                self.notes.append("page tree unusable; pages ordered by object number")

        self.pages_available = len(collected)
        for idx, (node, inh) in enumerate(collected[:max_pages], 1):
            box = self.resolve(inh.get("MediaBox") or node.get("MediaBox")) or [0, 0, 612, 792]
            try:
                box = [float(self.resolve(v)) for v in box]
            except Exception:                          # noqa: BLE001
                box = [0, 0, 612, 792]
            width = abs(box[2] - box[0]) or 612.0
            height = abs(box[3] - box[1]) or 792.0
            rotate = int(self.resolve(inh.get("Rotate", node.get("Rotate", 0))) or 0) % 360
            page = Page(idx, width, height, rotate)
            if rotate in (90, 270):
                page.width, page.height = height, width
            res = self.resolve(inh.get("Resources") or node.get("Resources")) or {}
            fonts = self._page_fonts(res)
            contents = self.resolve(node.get("Contents"))
            chunks = []
            if isinstance(contents, list):
                for c in contents:
                    s = self.resolve(c)
                    if isinstance(s, Stream):
                        chunks.append(decode_stream(s, self.security))
            elif isinstance(contents, Stream):
                chunks.append(decode_stream(contents, self.security))
            data = b"\n".join(chunks)
            if not data:
                page.notes.append("no content stream")
            else:
                _Interpreter(self, page, fonts).run(data)
            self.pages.append(page)

    def _page_fonts(self, res):
        fonts = {}
        fd = self.resolve((res or {}).get("Font")) or {}
        if isinstance(fd, dict):
            for key, val in fd.items():
                fonts[str(key)] = Font(self, self.resolve(val))
        return fonts


# ----------------------------------------------------------- interpreter

def _mul(m, n):
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return [a * A + b * C, a * B + b * D,
            c * A + d * C, c * B + d * D,
            e * A + f * C + E, e * B + f * D + F]


class _Interpreter(object):
    def __init__(self, pdf, page, fonts):
        self.pdf = pdf
        self.page = page
        self.fonts = fonts
        self.ctm = [1, 0, 0, 1, 0, 0]
        self.stack = []
        self.tm = [1, 0, 0, 1, 0, 0]
        self.tlm = [1, 0, 0, 1, 0, 0]
        self.font = None
        self.size = 12.0
        self.tc = 0.0
        self.tw = 0.0
        self.tz = 100.0
        self.tl = 0.0
        self.rise = 0.0
        self.ops = 0
        self.rule_path = []
        self.rule_current = None
        self.rule_start = None

    def run(self, data):
        lex = Lexer(data)
        operands = []
        n = len(data)
        while lex.pos < n:
            lex.skip_ws()
            if lex.pos >= n:
                break
            c = data[lex.pos]
            if c in b"+-.0123456789/[(<" or data[lex.pos:lex.pos + 4] in (b"true", b"fals", b"null"):
                try:
                    val = lex.parse()
                except Exception:                      # noqa: BLE001
                    lex.pos += 1
                    continue
                if isinstance(val, Key):
                    self.dispatch(val, operands)
                    operands = []
                else:
                    operands.append(val)
                continue
            # operator or inline image
            start = lex.pos
            while lex.pos < n and data[lex.pos] not in WS and data[lex.pos] not in b"[]<>{}()/%":
                lex.pos += 1
            if lex.pos == start:
                lex.pos += 1
                continue
            word = data[start:lex.pos].decode("latin-1")
            if word == "BI":
                end = data.find(b"EI", lex.pos)
                lex.pos = (end + 2) if end > 0 else n
                operands = []
                continue
            self.dispatch(Key(word), operands)
            operands = []
        self.page.raw_ops = self.ops

    def dispatch(self, op, args):
        op = str(op)
        self.ops += 1
        try:
            if op == "q":
                self.stack.append((list(self.ctm), self.font, self.size, self.tc,
                                   self.tw, self.tz, self.tl, self.rise))
            elif op == "Q":
                if self.stack:
                    (self.ctm, self.font, self.size, self.tc,
                     self.tw, self.tz, self.tl, self.rise) = self.stack.pop()
            elif op == "cm" and len(args) == 6:
                self.ctm = _mul([float(a) for a in args], self.ctm)
            elif op == "m" and len(args) == 2:
                self.rule_start = self.rule_current = self._rule_point(args)
            elif op == "l" and len(args) == 2:
                self._rule_to(self._rule_point(args))
            elif op == "re" and len(args) == 4:
                x, y, w, h = (float(v) for v in args)
                self.rule_start = self.rule_current = self._rule_point((x, y))
                for target in ((x + w, y), (x + w, y + h), (x, y + h), (x, y)):
                    self._rule_to(self._rule_point(target))
            elif op == "h":
                if self.rule_start is not None:
                    self._rule_to(self.rule_start)
            elif op in ("c", "v", "y"):
                self.rule_current = self._rule_point(args[-2:]) if len(args) >= 2 else None
            elif op in ("S", "s", "b", "B", "b*", "B*", "f", "F", "f*", "n"):
                if op in ("s", "b", "b*") and self.rule_start is not None:
                    self._rule_to(self.rule_start)
                if op in ("S", "s", "b", "B", "b*", "B*"):
                    available = max(0, 1801 - len(self.page.rules))
                    self.page.rules.extend(self.rule_path[:available])
                self.rule_path = []
                self.rule_start = self.rule_current = None
            elif op == "BT":
                self.tm = [1, 0, 0, 1, 0, 0]
                self.tlm = [1, 0, 0, 1, 0, 0]
            elif op == "Tf" and len(args) >= 2:
                self.font = self.fonts.get(str(args[0]))
                self.size = float(args[1])
            elif op == "Td" and len(args) == 2:
                self._td(float(args[0]), float(args[1]))
            elif op == "TD" and len(args) == 2:
                self.tl = -float(args[1])
                self._td(float(args[0]), float(args[1]))
            elif op == "Tm" and len(args) == 6:
                self.tm = [float(a) for a in args]
                self.tlm = list(self.tm)
            elif op == "T*":
                self._td(0, -self.tl)
            elif op == "TL" and args:
                self.tl = float(args[0])
            elif op == "Tc" and args:
                self.tc = float(args[0])
            elif op == "Tw" and args:
                self.tw = float(args[0])
            elif op == "Tz" and args:
                self.tz = float(args[0])
            elif op == "Ts" and args:
                self.rise = float(args[0])
            elif op == "Tj" and args:
                self._show(args[-1])
            elif op == "TJ" and args and isinstance(args[-1], list):
                for item in args[-1]:
                    if isinstance(item, bytes):
                        self._show(item)
                    elif isinstance(item, (int, float)):
                        self._advance(-float(item) / 1000.0)
            elif op == "'" and args:
                self._td(0, -self.tl)
                self._show(args[-1])
            elif op == '"' and len(args) >= 3:
                self.tw = float(args[0])
                self.tc = float(args[1])
                self._td(0, -self.tl)
                self._show(args[2])
            elif op == "Do":
                pass
        except Exception:                              # noqa: BLE001
            return

    def _rule_point(self, values):
        x, y = (float(v) for v in values)
        a, b, c, d, e, f = self.ctm
        return a * x + c * y + e, b * x + d * y + f

    def _rule_to(self, target):
        current = self.rule_current
        self.rule_current = target
        if current is None or len(self.rule_path) >= 1801:
            return
        dx, dy = abs(target[0]-current[0]), abs(target[1]-current[1])
        if max(dx, dy) >= 4.0 and min(dx, dy) <= 0.5:
            self.rule_path.append((*current, *target))

    def _td(self, tx, ty):
        self.tlm = _mul([1, 0, 0, 1, tx, ty], self.tlm)
        self.tm = list(self.tlm)

    def _matrix(self):
        return _mul(self.tm, self.ctm)

    def _advance(self, tx):
        self.tm = _mul([1, 0, 0, 1, tx * self.size, 0], self.tm)

    def _show(self, raw):
        if not isinstance(raw, (bytes, bytearray)):
            return
        raw = bytes(raw)
        font = self.font
        text = font.decode(raw) if font else raw.decode("latin-1", errors="replace")
        if not text:
            return
        m = self._matrix()
        x, y = m[4], m[5]
        scale_y = (m[2] ** 2 + m[3] ** 2) ** 0.5 or 1.0
        scale_x = (m[0] ** 2 + m[1] ** 2) ** 0.5 or 1.0
        size = abs(self.size) * max(scale_y, 0.01)
        adv_em = font.width(raw) if font else 0.5 * len(raw)
        width = (adv_em * self.size + self.tc * max(len(raw) - 1, 0)) * (self.tz / 100.0)
        width *= scale_x
        self.page.runs.append(Run(x, y + self.rise * scale_y, x + width, size, text,
                                  str(id(font)) if font else ""))
        self._advance((adv_em * self.size + self.tc + self.tw) * (self.tz / 100.0) / max(self.size, 0.01))
