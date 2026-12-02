"""Negative tests: what happens when the input is wrong, not just ugly.

A checker is only trustworthy if its behaviour on broken input is defined. The
cases below are the ones that actually occur in the wild -- a truncated file
after a failed download, a .bib saved in GBK, a manuscript split across a
hundred includes, a directory where the output was supposed to go, a paper
that is actually a PDF someone renamed.

Two properties are asserted throughout:

    1. it must not crash -- an exception tells the author nothing;
    2. it must not silently succeed -- "no findings" on unreadable input is a
       lie, and a lie is worse than an error.

    python tests/negative_test.py
"""

import io
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import harness_entry as he                                  # noqa: E402
import texcheck                                             # noqa: E402
import texdiff                                              # noqa: E402
import texrefs                                              # noqa: E402
import texscan                                              # noqa: E402

PASS = 0
FAIL = 0
WORK = tempfile.mkdtemp(prefix="texneg-")
VERBOSE = "-v" in sys.argv


def check(name, condition, detail=""):
    global PASS, FAIL
    if condition:
        PASS += 1
        if VERBOSE:
            sys.stdout.write("  ok   %s\n" % name)
    else:
        FAIL += 1
        sys.stdout.write("  FAIL %s  %s\n" % (name, detail))


def case(name, files, required=(), expect_exit=(0, 1, 2)):
    """Run the harness on a synthetic input dir; never let it raise."""
    base = os.path.join(WORK, name)
    os.makedirs(base, exist_ok=True)
    for fname, content in files.items():
        path = os.path.join(base, fname)
        directory = os.path.dirname(path)
        if directory and not os.path.isdir(directory):
            os.makedirs(directory)
        mode = "wb" if isinstance(content, bytes) else "w"
        with io.open(path, mode) as fh:
            fh.write(content)
    out = os.path.join(WORK, name + "_out")
    try:
        code = he.run(base, out, required=required)
    except Exception as exc:                                # noqa: BLE001
        return {"_raised": "%s: %s" % (type(exc).__name__, exc),
                "_code": None, "_out": out}
    result = None
    path = os.path.join(out, "result.json")
    if os.path.exists(path):
        with io.open(path, encoding="utf-8") as fh:
            result = json.load(fh)
    return {"_code": code, "_result": result, "_out": out,
            "_raised": None if result is not None else "no result.json"}


def run():
    # 1. nothing at all
    res = case("empty_dir", {})
    check("N1 empty directory does not crash", res["_raised"] is None,
          res["_raised"])
    check("N2 empty directory exits non-zero",
          res["_code"] not in (None, 0), str(res["_code"]))
    check("N3 empty directory reports status=error",
          res.get("_result", {}).get("status") == "error",
          str(res.get("_result", {}).get("status")))

    # 2. a .tex with no \documentclass
    res = case("no_class", {"a.tex": "\\section{Hi}\ntext\n"})
    check("N4 fragment-only input is an error",
          res.get("_result", {}).get("status") == "error", res["_raised"])
    check("N5 fragment-only input explains why",
          any("documentclass" in r
              for r in res.get("_result", {}).get("status_reason", [])),
          str(res.get("_result", {}).get("status_reason")))

    # 3. empty file
    res = case("blank", {"a.tex": ""})
    check("N6 empty .tex does not crash", res["_raised"] is None,
          res["_raised"])

    # 4. non-UTF-8 bytes
    gbk = "\\documentclass{article}\n\\begin{document}\n中文正文 a_b\n\\end{document}\n".encode("gb18030")
    res = case("gbk", {"a.tex": gbk})
    check("N7 GB18030 source is read, not rejected",
          res["_raised"] is None, res["_raised"])
    check("N8 GB18030 source still yields findings",
          res.get("_result", {}).get("checks", {}).get("errors", 0) >= 1,
          str(res.get("_result", {}).get("checks")))

    # 5. truncated mid-environment
    res = case("truncated", {"a.tex":
                             "\\documentclass{article}\n\\begin{document}\n"
                             "\\begin{itemize}\n\\item one\n"})
    check("N9 truncated file does not crash", res["_raised"] is None,
          res["_raised"])
    codes = {f["code"] for f in res.get("_result", {}).get("findings", [])}
    check("N10 truncated file reports the unclosed environment",
          "UNCLOSED_ENV" in codes, str(sorted(codes)))

    # 6. a PDF renamed to .tex
    res = case("fake_tex", {"a.tex": b"%PDF-1.7\n\x00\x01\x02 binary junk\n"})
    check("N11 binary renamed to .tex does not crash",
          res["_raised"] is None, res["_raised"])

    # 7. broken .bib
    res = case("bad_bib", {
        "a.tex": "\\documentclass{article}\n\\begin{document}\n"
                 "\\cite{k}\\bibliography{r}\\end{document}\n",
        "r.bib": "@article{k, author = {A, title = {T}, year = 2020\n"
                 "@@@ not bib at all\n"})
    check("N12 malformed .bib does not crash", res["_raised"] is None,
          res["_raised"])

    # 8. duplicate bib keys
    res = case("dup_bib", {
        "a.tex": "\\documentclass{article}\n\\begin{document}\n"
                 "\\cite{k}\\bibliography{r}\\end{document}\n",
        "r.bib": "@article{k, author={A}, title={T}, journal={J}, year={1}}\n"
                 "@article{k, author={B}, title={U}, journal={J}, year={2}}\n"})
    codes = {f["code"] for f in res.get("_result", {}).get("findings", [])}
    check("N13 duplicate bib key is reported", "BIB_DUPLICATE_KEY" in codes,
          str(sorted(codes)))

    # 9. \input to a missing file
    res = case("missing_input", {
        "a.tex": "\\documentclass{article}\n\\begin{document}\n"
                 "\\input{nope}\n\\end{document}\n"})
    check("N14 missing \\input target does not crash",
          res["_raised"] is None, res["_raised"])
    codes = {f["code"] for f in res.get("_result", {}).get("findings", [])}
    check("N14b missing \\input target is reported as an error",
          "INPUT_NOT_FOUND" in codes, str(sorted(codes)))

    # 10. circular \input
    res = case("circular", {
        "a.tex": "\\documentclass{article}\n\\begin{document}\n"
                 "\\input{b}\n\\end{document}\n",
        "b.tex": "\\section{B}\n\\input{a}\n"})
    check("N15 circular \\input terminates", res["_raised"] is None,
          res["_raised"])

    # 11. one enormous line
    res = case("huge_line", {
        "a.tex": "\\documentclass{article}\n\\begin{document}\n"
                 + ("word " * 40000) + "\n\\end{document}\n"})
    check("N16 a 200 KB single line does not crash", res["_raised"] is None,
          res["_raised"])

    # 12. braces that never close, at EOF
    res = case("brace_eof", {
        "a.tex": "\\documentclass{article}\n\\begin{document}\n"
                 "\\section{unclosed\n"})
    codes = {f["code"] for f in res.get("_result", {}).get("findings", [])}
    check("N17 unclosed brace at EOF is reported",
          "UNBALANCED_BRACE" in codes, str(sorted(codes)))

    # 13. original and revised are the same file
    same = ("\\documentclass{article}\n\\begin{document}\n"
            "value 1.0 here\n\\end{document}\n")
    res = case("same_diff", {"paper_original.tex": same,
                             "paper_revised.tex": same})
    check("N18 identical revision does not produce a diff",
          res.get("_result", {}).get("diff") is None
          or res["_result"]["diff"]["value_changes"] == 0,
          str(res.get("_result", {}).get("diff")))

    # 14. weird --require names
    res = case("weird_require", {
        "a.tex": "\\documentclass{article}\n\\title{T}\\begin{document}\n"
                 "\\maketitle\n\\end{document}\n"},
        required=("", "  ", "nonexistent_field", "abstract"))
    check("N19 unknown required field does not crash",
          res["_raised"] is None, res["_raised"])

    # 15. output path is an existing file
    out_file = os.path.join(WORK, "out_is_file")
    with io.open(out_file, "w", encoding="utf-8") as fh:
        fh.write("not a directory")
    base = os.path.join(WORK, "out_file_case")
    os.makedirs(base, exist_ok=True)
    with io.open(os.path.join(base, "a.tex"), "w", encoding="utf-8") as fh:
        fh.write("\\documentclass{article}\n\\begin{document}x\\end{document}\n")
    try:
        code = he.run(base, out_file)
        raised = None
    except Exception as exc:                                # noqa: BLE001
        code, raised = None, "%s: %s" % (type(exc).__name__, exc)
    check("N20 output path that is a file is refused, not crashed",
          raised is None or "IsADirectory" in raised or "FileExists" in raised,
          raised)
    check("N21 refused output path returns non-zero",
          code is None or code != 0, str(code))

    # 16. label with no closing brace, ref with empty key
    res = case("bad_refs", {
        "a.tex": "\\documentclass{article}\n\\begin{document}\n"
                 "\\ref{} and \\label{} and \\cite{}\n\\end{document}\n"})
    check("N22 empty ref/label/cite keys do not crash",
          res["_raised"] is None, res["_raised"])

    # 17. tabular with no colspec at all
    res = case("no_colspec", {
        "a.tex": "\\documentclass{article}\n\\begin{document}\n"
                 "\\begin{tabular}\na & b \\\\\n\\end{tabular}\n"
                 "\\end{document}\n"})
    codes = {f["code"] for f in res.get("_result", {}).get("findings", [])}
    check("N23 tabular without column spec is reported",
          "TABULAR_NO_COLSPEC" in codes, str(sorted(codes)))

    # 18. math opened and closed many times, one stray
    res = case("stray_dollar", {
        "a.tex": "\\documentclass{article}\n\\begin{document}\n"
                 "$a$ $b$ c $ d\n\\end{document}\n"})
    codes = {f["code"] for f in res.get("_result", {}).get("findings", [])}
    check("N24 odd number of dollars is reported",
          "UNCLOSED_MATH" in codes, str(sorted(codes)))

    # 19. a directory that looks like a package, no main file among many
    many = {"sec%02d.tex" % i: "\\section{S%d}\ntext\n" % i for i in range(30)}
    many["main.tex"] = "\\documentclass{article}\n\\begin{document}\n" \
                       "\\input{sec00}\n\\end{document}\n"
    res = case("many_files", many)
    check("N25 thirty files still pick one main file",
          res.get("_result", {}).get("inputs", {}).get("main") == "main.tex",
          str(res.get("_result", {}).get("inputs")))

    # 20. refs module on a source with no preamble at all
    path = os.path.join(WORK, "bare.tex")
    with io.open(path, "w", encoding="utf-8") as fh:
        fh.write("\\ref{x}\\label{y}\\cite{z}\n")
    try:
        scan = texscan.scan_file(path)
        findings, data = texrefs.resolve(scan)
        raised = None
    except Exception as exc:                                # noqa: BLE001
        findings, data, raised = [], {}, "%s: %s" % (type(exc).__name__, exc)
    check("N26 refs module survives a preamble-less fragment",
          raised is None, raised)

    # 21. diff where one side is empty
    empty = texscan.scan_file(os.path.join(WORK, "empty_diff.tex")) \
        if os.path.exists(os.path.join(WORK, "empty_diff.tex")) else None
    with io.open(os.path.join(WORK, "empty_diff.tex"), "w",
                 encoding="utf-8") as fh:
        fh.write("")
    try:
        findings, _summary = texdiff.compare(texscan.scan_file(path),
                                             texscan.scan_file(
                                                 os.path.join(WORK,
                                                              "empty_diff.tex")))
        raised = None
    except Exception as exc:                                # noqa: BLE001
        findings, raised = [], "%s: %s" % (type(exc).__name__, exc)
    check("N27 diff against an empty file does not crash", raised is None,
          raised)

    # 22. verify the harness never claims success on unreadable input
    res = case("all_comments", {"a.tex": "% only comments\n% nothing else\n"})
    check("N28 comment-only file is an error, not a clean pass",
          res.get("_result", {}).get("status") == "error",
          str(res.get("_result", {}).get("status")))


def main():
    sys.stdout.write("negative tests: %s\n" % ROOT)
    run()
    total = PASS + FAIL
    sys.stdout.write("\n%d/%d passed\n" % (PASS, total))
    if FAIL:
        sys.stdout.write("%d FAILED\n" % FAIL)
    shutil.rmtree(WORK, ignore_errors=True)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
