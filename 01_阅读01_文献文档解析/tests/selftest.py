"""Self-test: build controlled PDFs, parse them, assert what must be true.

The fixtures are written from scratch here instead of being shipped, so the
tests stay text-only and the PDFs are regenerated identically on every run.
They cover what real papers make hard to check in isolation:

  two_column.pdf   two columns with a gutter, a running head, page numbers and
                   a full-width heading crossing the gutter;
  scanned.pdf      one page with no text layer at all;
  notes.md         a plain-text input, to prove the non-PDF path.

Run:  python tests/selftest.py            (all cases)
      python tests/selftest.py --keep     (keep the generated files)
"""

import hashlib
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


# --------------------------------------------------------------- PDF writer

def _esc(text):
    return text.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")


def write_pdf(path, pages):
    """pages: list of list of (x, y, size, text) in PDF points, y upwards."""
    objs = []
    objs.append("<< /Type /Catalog /Pages 2 0 R >>")
    n_pages = len(pages)
    kids = " ".join("%d 0 R" % (3 + i * 2) for i in range(n_pages))
    objs.append("<< /Type /Pages /Count %d /Kids [%s] >>" % (n_pages, kids))
    font_num = 3 + n_pages * 2
    for i, items in enumerate(pages):
        body = ["BT"]
        for x, y, size, text in items:
            body.append("/F1 %.2f Tf 1 0 0 1 %.2f %.2f Tm (%s) Tj"
                        % (size, x, y, _esc(text)))
        body.append("ET")
        stream = "\n".join(body)
        objs.append("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
                    "/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>"
                    % (font_num, 4 + i * 2))
        objs.append("<< /Length %d >>\nstream\n%s\nendstream"
                    % (len(stream.encode("latin-1")), stream))
    objs.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
                "/Encoding /WinAnsiEncoding >>")

    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(("%d 0 obj\n%s\nendobj\n" % (i, obj)).encode("latin-1"))
    xref = out.tell()
    out.write(("xref\n0 %d\n" % (len(objs) + 1)).encode("latin-1"))
    out.write(b"0000000000 65535 f \n")
    for off in offsets:
        out.write(("%010d 00000 n \n" % off).encode("latin-1"))
    out.write(("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
               % (len(objs) + 1, xref)).encode("latin-1"))
    with open(path, "wb") as fh:
        fh.write(out.getvalue())
    return path


def two_column_pages(n=4):
    pages = []
    for p in range(n):
        items = []
        # running head + folio: repeated on every page, must not reach the body
        items.append((60, 800, 8, "Journal of Fixture Studies vol. 12 no. 3"))
        items.append((500, 800, 8, "2026"))
        items.append((290, 40, 9, "%d" % (p + 1)))
        # full-width heading crossing the gutter
        items.append((60, 760, 14, "Section %d: layout probe" % (p + 1)))
        y = 730
        for k in range(4):
            items.append((60, y, 10, "LEFT%d-%d alpha beta gamma delta." % (p + 1, k + 1)))
            if k == 0:
                # superscript citation: smaller and raised, must not become its
                # own paragraph and must not be dropped
                items.append((232, y + 3, 6, "[7]"))
            y -= 14
        y = 730
        for k in range(4):
            items.append((320, y, 10, "RIGHT%d-%d epsilon zeta eta theta." % (p + 1, k + 1)))
            y -= 14
        pages.append(items)
    return pages


def scanned_pages():
    return [[(60, 700, 10, "")]]


# ------------------------------------------------------------------ helpers

def run(script, *args, **kw):
    cmd = [sys.executable, os.path.join(SCRIPTS, script)] + list(args)
    proc = subprocess.run(cmd, capture_output=True, text=True, **kw)
    return proc.returncode, proc.stdout, proc.stderr


def load(out_dir):
    with io.open(os.path.join(out_dir, "result.json"), encoding="utf-8") as fh:
        result = json.load(fh)
    with io.open(os.path.join(out_dir, "full_text.md"), encoding="utf-8") as fh:
        text = fh.read()
    return result, text


# -------------------------------------------------------------------- cases

def case_two_column(work):
    pdf = write_pdf(os.path.join(work, "two_column.pdf"), two_column_pages(4))
    out = os.path.join(work, "out_col")
    code, _o, err = run("extract.py", "--input", pdf, "--out", out, "--quiet")
    checks = []
    if code != 0:
        checks.append(("extract exit", False, err.strip()[:120]))
        return checks
    result, text = load(out)
    checks.append(("status success", result["status"] in ("success", "partial"),
                   result["status"]))
    checks.append(("layout two-column",
                   result["document"]["columns"]["layout"] == "two-column",
                   result["document"]["columns"]))
    # every left sentence must precede every right sentence on the same page
    for page in range(1, 5):
        left = text.find("LEFT%d-4" % page)
        right = text.find("RIGHT%d-1" % page)
        checks.append(("page %d column order" % page,
                       left != -1 and right != -1 and left < right,
                       "left=%d right=%d" % (left, right)))
    checks.append(("running head removed",
                   "Journal of Fixture Studies" not in text,
                   "found"))
    checks.append(("folio removed",
                   "\n5\n" not in text and "\n1\n1" not in text, "ok"))
    checks.append(("superscript kept inline",
                   "delta.[7]" in text.replace(" ", ""), "delta.[7]"))
    checks.append(("columns not spliced",
                   "delta.RIGHT" not in text.replace(" ", ""),
                   "spliced"))
    checks.append(("heading kept", text.count("Section ") >= 4,
                   text.count("Section ")))
    ratio = result["document"].get("text_ratio")
    checks.append(("source coverage >= 0.98", (ratio or 0) >= 0.98, ratio))
    checks.append(("no lost words",
                   text.count("alpha") >= 16 and "epsilon" in text,
                   text.count("alpha")))
    code, out2, _e = run("verify.py", "--input", pdf, "--out", out)
    checks.append(("verify passes", code == 0, out2.strip().splitlines()[:1]))
    return checks


def case_scanned(work):
    pdf = write_pdf(os.path.join(work, "scanned.pdf"), scanned_pages())
    out = os.path.join(work, "out_scan")
    code, _o, _e = run("extract.py", "--input", pdf, "--out", out, "--quiet")
    result, text = load(out)
    checks = [("no-text status is partial", result["status"] == "partial",
               result["status"]),
              ("unreadable page declared", 1 in result["unreadable_pages"],
               result["unreadable_pages"]),
              ("reason mentions text layer" if any("文本层" in r for r in
                                                   result["status_reason"]) else
               "reason explains why", any("文本层" in r for r in
                                          result["status_reason"]),
               result["status_reason"])]
    return checks


def case_markdown(work):
    md = os.path.join(work, "notes.md")
    with io.open(md, "w", encoding="utf-8") as fh:
        fh.write("# 阅读笔记\n\n第一段内容，含数字 42 与公式 a=b+c。\n\n"
                 "第二段内容，用于检查分段是否保留。\n")
    out = os.path.join(work, "out_md")
    code, _o, err = run("extract.py", "--input", md, "--out", out, "--quiet")
    if code != 0:
        return [("markdown parses", False, err.strip()[:120])]
    result, text = load(out)
    return [("markdown parses", True, result["status"]),
            ("both paragraphs kept",
             "第一段内容" in text and "第二段内容" in text, "")]
    return checks


def case_reproducible(work):
    pdf = os.path.join(work, "two_column.pdf")
    if not os.path.exists(pdf):
        write_pdf(pdf, two_column_pages(2))
    a = os.path.join(work, "rep_a")
    b = os.path.join(work, "rep_b")
    run("extract.py", "--input", pdf, "--out", a, "--quiet")
    run("extract.py", "--input", pdf, "--out", b, "--quiet")
    ha = hashlib.sha256(open(os.path.join(a, "full_text.md"), "rb").read()).hexdigest()
    hb = hashlib.sha256(open(os.path.join(b, "full_text.md"), "rb").read()).hexdigest()
    ja = json.load(io.open(os.path.join(a, "result.json"), encoding="utf-8"))
    jb = json.load(io.open(os.path.join(b, "result.json"), encoding="utf-8"))
    return [("full_text byte identical", ha == hb, ha[:12]),
            ("result.json identical", ja == jb, "")]
    return checks


def main():
    keep = "--keep" in sys.argv
    work = tempfile.mkdtemp(prefix="kp1-selftest-")
    cases = [("two-column reading order", case_two_column),
             ("scanned page handling", case_scanned),
             ("markdown input", case_markdown),
             ("rerun reproducibility", case_reproducible)]
    total = failed = 0
    for name, fn in cases:
        print("=" * 4, name)
        try:
            checks = fn(work)
        except Exception as exc:                        # noqa: BLE001
            print("  [FAIL] raised %s: %s" % (type(exc).__name__, exc))
            failed += 1
            total += 1
            continue
        for label, ok, detail in checks:
            total += 1
            if not ok:
                failed += 1
            print("  [%s] %-28s %s" % ("ok  " if ok else "FAIL", label, detail))
    print("-" * 60)
    print("selftest: %d/%d passed" % (total - failed, total))
    if keep:
        print("kept:", work)
    else:
        shutil.rmtree(work, ignore_errors=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
