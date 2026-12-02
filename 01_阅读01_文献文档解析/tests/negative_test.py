"""Negative tests: broken input must produce a clear status, never a crash.

A parser that dies on a corrupt file is a parser nobody can hand a paper to.
Each case here is something a real case folder can contain: a truncated PDF, a
file that is named .pdf but is not one, a legacy .doc, an unknown extension, a
missing output directory -- plus deliberate tampering, where the evidence chain
must *fail* rather than quietly pass.

Run:  python tests/negative_test.py
"""

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
sys.path.insert(0, SCRIPTS)

GOOD_PDF = None


def run(script, *args):
    proc = subprocess.run([sys.executable, os.path.join(SCRIPTS, script)]
                          + list(args), capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def expect(payload_dir, key, want=None):
    path = os.path.join(payload_dir, "result.json")
    if not os.path.exists(path):
        return None
    with io.open(path, encoding="utf-8") as fh:
        result = json.load(fh)
    if want is None:
        return result.get(key)
    return result.get(key) == want


def write_pdf(path, lines):
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"]
    body = ["BT"] + ["/F1 10 Tf 1 0 0 1 60 %.1f Tm (%s) Tj" % (700 - i * 16, t)
                     for i, t in enumerate(lines)] + ["ET"]
    stream = "\n".join(body)
    objs.append("<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(("%d 0 obj\n%s\nendobj\n" % (i, obj)).encode("latin-1"))
    xref = out.tell()
    out.write(("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)).encode())
    for off in offsets:
        out.write(("%010d 00000 n \n" % off).encode())
    out.write(("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
               % (len(objs) + 1, xref)).encode())
    with open(path, "wb") as fh:
        fh.write(out.getvalue())
    return path


def main():
    work = tempfile.mkdtemp(prefix="kp1-neg-")
    checks = []

    def add(label, ok, detail=""):
        checks.append((label, ok, detail))

    # 1 missing input
    code, _o, err = run("extract.py", "--input", os.path.join(work, "nope.pdf"),
                        "--out", os.path.join(work, "o1"))
    add("missing input exits 2", code == 2, "code=%d" % code)
    add("missing input explains", "not found" in err.lower(), err.strip()[:60])

    # 2 truncated pdf
    good = write_pdf(os.path.join(work, "good.pdf"),
                     ["A short paper about layout.", "Second line of body text."])
    raw = open(good, "rb").read()
    trunc = os.path.join(work, "trunc.pdf")
    open(trunc, "wb").write(raw[:len(raw) // 3])
    out = os.path.join(work, "o_trunc")
    code, _o, err = run("extract.py", "--input", trunc, "--out", out)
    add("truncated pdf survives", "Traceback" not in err, err.strip()[:80])
    status = expect(out, "status")
    add("truncated pdf status honest", status in ("error", "partial", "success"),
        "status=%s" % status)

    # 3 not a pdf at all
    fake = os.path.join(work, "fake.pdf")
    open(fake, "wb").write(b"this is not a pdf, just text")
    out = os.path.join(work, "o_fake")
    code, _o, err = run("extract.py", "--input", fake, "--out", out)
    add("fake pdf no traceback", "Traceback" not in err, err.strip()[:80])
    status = expect(out, "status")
    add("fake pdf writes status", status in ("error", "partial"),
        "status=%s" % status)
    add("fake pdf names the reason",
        bool(expect(out, "status_reason")), str(expect(out, "status_reason"))[:70])

    # 4 legacy doc
    doc = os.path.join(work, "old.doc")
    open(doc, "wb").write(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1legacy")
    out = os.path.join(work, "o_doc")
    code, _o, err = run("extract.py", "--input", doc, "--out", out)
    add("legacy doc handled", "Traceback" not in err, err.strip()[:80])
    add("legacy doc explains next step",
        "docx" in json.dumps(expect(out, "status_reason") or [],
                             ensure_ascii=False),
        str(expect(out, "status_reason"))[:80])

    # 5 unknown extension
    weird = os.path.join(work, "data.xyz")
    open(weird, "wb").write(b"???")
    out = os.path.join(work, "o_xyz")
    code, _o, err = run("extract.py", "--input", weird, "--out", out)
    add("unknown extension handled", "Traceback" not in err, err.strip()[:60])
    add("unknown extension exits non-zero", code != 0, "code=%d" % code)

    # 6 output directory is created
    out = os.path.join(work, "deep", "nested", "dir")
    run("extract.py", "--input", good, "--out", out, "--quiet")
    add("nested output dir created",
        os.path.exists(os.path.join(out, "result.json")), out)

    # 7 tampering must be caught
    with io.open(os.path.join(out, "full_text.md"), encoding="utf-8") as fh:
        text = fh.read()
    tampered = text.replace("short paper", "short p aper")
    with io.open(os.path.join(out, "full_text.md"), "w",
                 encoding="utf-8", newline="\n") as fh:
        fh.write(tampered)
    code, stdout, _e = run("verify.py", "--input", good, "--out", out)
    add("edited full_text fails verify", code == 1,
        stdout.strip().splitlines()[0] if stdout.strip() else "")

    # 8 tampering with the quoted text in result.json must also fail
    run("extract.py", "--input", good, "--out", out, "--quiet")
    with io.open(os.path.join(out, "result.json"), encoding="utf-8") as fh:
        result = json.load(fh)
    for sec in result.get("sections", []):
        for para in sec.get("paragraphs", []):
            para["text"] = para["text"].replace("layout", "lay-out")
    with io.open(os.path.join(out, "result.json"), "w", encoding="utf-8",
                 newline="\n") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
    code, _o, _e = run("verify.py", "--input", good, "--out", out)
    add("edited quote fails verify", code == 1, "code=%d" % code)

    # 9 verify without artifacts
    code, _o, err = run("verify.py", "--input", good, "--out",
                        os.path.join(work, "empty"))
    add("verify missing artifacts exits 2", code == 2, "code=%d" % code)

    # 10 page limit
    out = os.path.join(work, "o_limit")
    code, _o, _e = run("extract.py", "--input", good, "--out", out,
                       "--max-pages", "1", "--quiet")
    add("max-pages honoured", code == 0, "code=%d" % code)

    total = len(checks)
    failed = sum(1 for _l, ok, _d in checks if not ok)
    for label, ok, detail in checks:
        print("  [%s] %-32s %s" % ("ok  " if ok else "FAIL", label, detail))
    print("-" * 62)
    print("negative: %d/%d passed" % (total - failed, total))
    shutil.rmtree(work, ignore_errors=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
