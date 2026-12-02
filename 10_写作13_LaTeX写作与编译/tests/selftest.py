"""Self-test: does every check fire on a witness, and stay quiet otherwise?

Two failure modes matter equally and are tested in the same harness:

    a check that never fires   -- the skill is decorative;
    a check that fires on good input -- the skill is unusable.

So each capability gets a positive case and the whole clean document is
asserted to produce zero errors and zero warnings. The live-compile path is
driven by `fixtures/fake_engine.py`, because a compile path that has never
been executed is not a feature, it is a hope.

    python tests/selftest.py            # 0 on success
    python tests/selftest.py -v         # with detail for each check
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
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import harness_entry as he                                  # noqa: E402
import texbuild                                             # noqa: E402
import texcheck                                             # noqa: E402
import texdiff                                              # noqa: E402
import texrefs                                              # noqa: E402
import texrep                                               # noqa: E402
import texscan                                              # noqa: E402

FIXTURES = os.path.join(HERE, "fixtures")
PASS = 0
FAIL = 0
VERBOSE = "-v" in sys.argv
WORK = tempfile.mkdtemp(prefix="texselftest-")


def check(name, condition, detail=""):
    global PASS, FAIL
    if condition:
        PASS += 1
        if VERBOSE:
            sys.stdout.write("  ok   %s\n" % name)
    else:
        FAIL += 1
        sys.stdout.write("  FAIL %s  %s\n" % (name, detail))


def write(name, text):
    path = os.path.join(WORK, name)
    directory = os.path.dirname(path)
    if directory and not os.path.isdir(directory):
        os.makedirs(directory)
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return path


def scan_of(text, name="t.tex"):
    return texscan.scan_file(write(name, text))


def codes(findings):
    return {f["code"] for f in findings}


def find(findings, code):
    return [f for f in findings if f["code"] == code]


DOC = r"""\documentclass{article}
\usepackage{amsmath,amssymb,booktabs,graphicx}
\usepackage{geometry}
\usepackage{hyperref}
\title{T}\author{A}
\begin{document}
\maketitle
\section{Intro}\label{sec:intro}
Plain text, 50\% done, with a\_b escaped and \& ampersand.
\begin{equation}\label{eq:x}
  a_{1} = \frac{1}{2}\left(x + y\right)
\end{equation}
\begin{table}[htbp]\centering
\caption{R}\label{tab:r}
\begin{tabular}{lcr}
\toprule
M & AP & T \\
\midrule
A & 1.0 & 2 \\
\bottomrule
\end{tabular}
\end{table}
See \ref{eq:x} and \ref{tab:r} in Section~\ref{sec:intro}.
\end{document}
"""


def test_scanner():
    scan = scan_of(r"""\documentclass{article}
% hidden & $ \begin{itemize}
\begin{document}
text 50\% and \verb|a_b| here, plus foo_bar bare
$a_b$ and \[x^2\]
\begin{tabular}{lc} a & b \\ \end{tabular}
\begin{verbatim}
& $ % not real
\end{verbatim}
\end{document}
""", "scan.tex")
    specials = {(s["char"], s["line"]): s for s in scan["specials"]}
    check("S1 math underscore is marked math",
          any(s["char"] == "_" and s["math"] for s in scan["specials"]))
    check("S2 text underscore is not math",
          any(s["char"] == "_" and not s["math"] for s in scan["specials"]))
    check("S3 tabular ampersand is marked align",
          any(s["char"] == "&" and s["align"] for s in scan["specials"]))
    check("S4 comment body is not scanned",
          not any(s["line"] == 2 for s in scan["specials"]))
    check("S5 verbatim body is not scanned",
          not any(s["line"] == 9 for s in scan["specials"]))
    check("S6 escaped percent is not a comment",
          len(scan["comments"]) == 1, str(len(scan["comments"])))
    check("S7 \\verb body is not scanned as prose",
          any(v["env"] == "verb" for v in scan["verbatim"]))
    check("S8 math regions found", len(scan["math"]) == 2,
          str(len(scan["math"])))
    check("S9 no scan-level errors on valid input",
          not scan["scan_errors"], str(scan["scan_errors"]))


def test_structure():
    cases = [
        ("UNBALANCED_BRACE",
         "\\documentclass{article}\\begin{document}ok {unclosed\\end{document}"),
        ("EXTRA_BRACE",
         "\\documentclass{article}\\begin{document}ok } extra\\end{document}"),
        ("ENV_MISMATCH",
         "\\documentclass{article}\\begin{document}"
         "\\begin{itemize}\\item a\\end{enumerate}\\end{document}"),
        ("UNCLOSED_MATH",
         "\\documentclass{article}\\begin{document}$a+b\\end{document}"),
        ("STRAY_MATH_CLOSE",
         "\\documentclass{article}\\begin{document}a \\) b\\end{document}"),
        ("MISPLACED_ALIGN",
         "\\documentclass{article}\\begin{document}a & b\\end{document}"),
        ("UNDERSCORE_IN_TEXT",
         "\\documentclass{article}\\begin{document}foo_bar\\end{document}"),
        ("CARET_IN_TEXT",
         "\\documentclass{article}\\begin{document}30^ gain\\end{document}"),
        ("LEFT_RIGHT_UNBALANCED",
         "\\documentclass{article}\\usepackage{amsmath}\\begin{document}"
         "$\\left(x+y\\end{document}"),
        ("MISSING_DOCUMENTCLASS",
         "\\begin{document}hello\\end{document}"),
        ("MISSING_BEGIN_DOCUMENT",
         "\\documentclass{article}\n\\section{No body}"),
        ("TITLE_NOT_PRINTED",
         "\\documentclass{article}\\title{T}\\begin{document}x\\end{document}"),
        ("CITE_WITHOUT_BIBLIOGRAPHY",
         "\\documentclass{article}\\begin{document}\\cite{a}\\end{document}"),
        ("TEXT_CMD_OUTSIDE_MATH",
         "\\documentclass{article}\\usepackage{amsmath}\\begin{document}"
         "\\text{oops}\\end{document}"),
        ("UNCLOSED_VERBATIM",
         "\\documentclass{article}\\begin{document}"
         "\\begin{verbatim}x\\end{document}"),
    ]
    for expected, text in cases:
        scan = scan_of(text, "s_%s.tex" % expected.lower())
        findings, _stats = texcheck.run(scan)
        check("C %s fires" % expected, expected in codes(findings),
              str(sorted(codes(findings))))

    scan = scan_of("\\documentclass{article}\n\\begin{document}\n"
                   "\\begin{tabular}{lc}\na & b & c \\\\\n\\end{tabular}\n"
                   "\\end{document}\n", "colspec.tex")
    findings, _ = texcheck.run(scan)
    check("C TABULAR_COL_MISMATCH fires",
          "TABULAR_COL_MISMATCH" in codes(findings))

    scan = scan_of("\\documentclass{article}\n"
                   "\\begin{document}\n"
                   "\\usepackage{amsmath}\n"
                   "x\n\\end{document}\n", "latepkg.tex")
    findings, _ = texcheck.run(scan)
    check("C PACKAGE_AFTER_BEGIN_DOCUMENT fires",
          "PACKAGE_AFTER_BEGIN_DOCUMENT" in codes(findings),
          str(sorted(codes(findings))))

    scan = scan_of("\\documentclass{article}\n"
                   "\\usepackage[a4paper]{geometry}\n"
                   "\\usepackage[letterpaper]{geometry}\n"
                   "\\begin{document}x\\end{document}\n", "clash.tex")
    findings, _ = texcheck.run(scan)
    check("C OPTION_CLASH fires", "OPTION_CLASH" in codes(findings))

    scan = scan_of("\\documentclass{article}\n\\usepackage{hyperref}\n"
                   "\\usepackage{geometry}\n\\begin{document}x\\end{document}\n",
                   "hyper.tex")
    findings, _ = texcheck.run(scan)
    check("C HYPERREF_ORDER fires", "HYPERREF_ORDER" in codes(findings))

    scan = scan_of("\\documentclass{article}\n\\begin{document}\n"
                   "\\begin{tabular}{lc}\\toprule a&b\\\\\\bottomrule"
                   "\\end{tabular}\\end{document}\n", "bt.tex")
    findings, _ = texcheck.run(scan)
    check("C MISSING_PACKAGE fires once for booktabs",
          len(find(findings, "MISSING_PACKAGE")) == 1,
          str(len(find(findings, "MISSING_PACKAGE"))))

    scan = scan_of("\\documentclass{article}\n\\begin{document}\n"
                   "\\texbf{wrong}\\end{document}\n", "typo.tex")
    findings, _ = texcheck.run(scan)
    hits = find(findings, "UNDEFINED_COMMAND")
    check("C UNDEFINED_COMMAND fires on near-miss typo", bool(hits))
    check("C typo candidate suggests \\textbf",
          bool(hits) and "textbf" in hits[0]["fix"], hits[0]["fix"] if hits else "")

    scan = scan_of(DOC, "clean_doc.tex")
    findings, _ = texcheck.run(scan)
    check("C clean document has no errors",
          not [f for f in findings if f["severity"] == texcheck.ERROR],
          str([f["code"] for f in findings
               if f["severity"] == texcheck.ERROR]))
    check("C clean document has no warnings",
          not [f for f in findings if f["severity"] == texcheck.WARN],
          str([f["code"] for f in findings
               if f["severity"] == texcheck.WARN]))


def test_refs():
    text = r"""\documentclass{article}
\usepackage{amsmath}
\begin{document}
\section{One}\label{sec:a}
\subsection{Sub}\label{sec:b}
\begin{equation}\label{eq:one} a=b \end{equation}
\begin{figure}[htbp]\caption{F}\label{fig:one}\end{figure}
\begin{table}[htbp]\caption{T}\label{tab:one}\end{table}
\section*{Starred}
\section{Two}\label{sec:c}
See \ref{sec:a} \ref{sec:b} \ref{eq:one} \ref{fig:one} \ref{tab:one}
\ref{sec:c} \ref{does:not:exist}.
\end{document}
"""
    scan = scan_of(text, "refs.tex")
    findings, data = texrefs.resolve(scan)
    labels = {l["key"]: l for l in data["labels"]}
    check("R1 section numbering", labels["sec:a"]["number"] == "1",
          labels["sec:a"]["number"])
    check("R2 subsection numbering", labels["sec:b"]["number"] == "1.1",
          labels["sec:b"]["number"])
    check("R3 starred section does not step the counter",
          labels["sec:c"]["number"] == "2", labels["sec:c"]["number"])
    check("R4 equation numbering", labels["eq:one"]["number"] == "1",
          labels["eq:one"]["number"])
    check("R5 figure numbering", labels["fig:one"]["number"] == "1",
          labels["fig:one"]["number"])
    check("R6 table numbering", labels["tab:one"]["number"] == "1",
          labels["tab:one"]["number"])
    check("R7 undefined ref detected",
          "UNDEFINED_REF" in codes(findings))

    dup = scan_of("\\documentclass{article}\n\\begin{document}\n"
                  "\\section{A}\\label{x}\n\\section{B}\\label{x}\n"
                  "\\end{document}\n", "dup.tex")
    d_findings, _d = texrefs.resolve(dup)
    check("R8 duplicate label detected", "DUPLICATE_LABEL" in codes(d_findings))

    hard = scan_of(r"""\documentclass{article}
\begin{document}
见图 1 与图 5，以及表 2。
\begin{figure}[htbp]\caption{A}\label{f:a}\end{figure}
\end{document}
""", "hard.tex")
    h_findings, h_data = texrefs.resolve(hard)
    stale = find(h_findings, "HARDCODED_REF_STALE")
    check("R9 hand-typed figure number beyond range is caught",
          any("图" in f["message"] and "5" in f["message"] for f in stale),
          str([f["message"] for f in stale]))
    check("R10 hand-typed number within range is not flagged",
          not any("图 1" in f["message"] for f in stale),
          str([f["message"] for f in stale]))
    check("R11 hardcoded refs recorded", len(h_data["hardcoded"]) >= 2,
          str(len(h_data["hardcoded"])))

    app = scan_of(r"""\documentclass{article}
\begin{document}
\appendix
\section{Extra}\label{ap:x}
\end{document}
""", "app.tex")
    _a_findings, a_data = texrefs.resolve(app)
    ap = {l["key"]: l for l in a_data["labels"]}
    check("R12 appendix section numbered with a letter",
          ap["ap:x"]["number"] == "A", ap["ap:x"]["number"])

    bib = ("@article{k1, author={A}, title={T}, journal={J}, year={2020}}\n"
           "@inproceedings{k2, author={B}, title={T}, booktitle={C}}\n")
    cit = scan_of(r"""\documentclass{article}
\begin{document}
\cite{k1,k2,nope}
\bibliographystyle{plain}\bibliography{refs}
\end{document}
""", "cit.tex")
    c_findings, c_data = texrefs.resolve(cit, bib_texts={"refs.bib": bib})
    check("R13 undefined citation detected",
          "UNDEFINED_CITE" in codes(c_findings))
    check("R14 missing bib field detected",
          "BIB_MISSING_FIELD" in codes(c_findings))
    check("R15 bib parsed both entries", c_data["stats"]["bib_entries"] == 2,
          str(c_data["stats"]["bib_entries"]))

    eq = scan_of(r"""\documentclass{article}
\begin{document}
\begin{figure}[htbp]\caption{F}\label{f:x}\end{figure}
See \eqref{f:x}.
\end{document}
""", "eqkind.tex")
    e_findings, _e = texrefs.resolve(eq)
    check("R16 \\eqref pointing at a figure is flagged",
          "REF_KIND_MISMATCH" in codes(e_findings))

    align = scan_of(r"""\documentclass{article}
\usepackage{amsmath}
\begin{document}
\begin{align}
a &= b \label{e1}\\
c &= d \label{e2}\\
e &= f \notag \\
g &= h \label{e3}
\end{align}
\begin{equation}\label{e4} x=y \end{equation}
\end{document}
""", "align.tex")
    _al_findings, al_data = texrefs.resolve(align)
    al = {l["key"]: l["number"] for l in al_data["labels"]}
    check("R17 align numbers per row", al.get("e1") == "1", str(al))
    check("R18 second align row is 2", al.get("e2") == "2", str(al))
    check("R19 \\notag row does not take a number", al.get("e3") == "3",
          str(al))
    check("R20 counter continues after align", al.get("e4") == "4", str(al))

    early = scan_of(r"""\documentclass{article}
\begin{document}
\begin{figure}[htbp]
\label{bad}
\caption{F}\label{good}
\end{figure}
\end{document}
""", "early.tex")
    ea_findings, _ea = texrefs.resolve(early)
    check("R21 \\label before \\caption is flagged",
          "LABEL_BEFORE_CAPTION" in codes(ea_findings))

    narrow = scan_of(r"""\documentclass[a4paper]{article}
\usepackage[margin=2.5cm]{geometry}
\begin{document}
\begin{tabular}{p{5cm}p{5cm}p{5cm}p{5cm}}
a & b & c & d \\
\end{tabular}
\end{document}
""", "wide.tex")
    w_findings, _w = texcheck.run(narrow)
    check("R22 over-wide fixed-width table is flagged",
          "TABULAR_TOO_WIDE" in codes(w_findings))

    fits = scan_of(r"""\documentclass[a4paper]{article}
\usepackage[margin=2.5cm]{geometry}
\begin{document}
\begin{tabular}{p{3cm}p{3cm}}
a & b \\
\end{tabular}
\end{document}
""", "fits.tex")
    f_findings, _f = texcheck.run(fits)
    check("R23 a table that fits is not flagged",
          "TABULAR_TOO_WIDE" not in codes(f_findings))

    unknown = scan_of(r"""\documentclass{article}
\begin{document}
\begin{tabular}{p{9cm}p{9cm}}
a & b \\
\end{tabular}
\end{document}
""", "unkwidth.tex")
    u_findings, _u = texcheck.run(unknown)
    check("R24 unknown \\textwidth means silence, not a guess",
          "TABULAR_TOO_WIDE" not in codes(u_findings))


def test_build():
    scan = scan_of("\\documentclass{article}\\begin{document}x\\end{document}\n",
                   "b0.tex")
    refs = {"labels": [], "cites": []}
    plan = texbuild.plan_rounds(scan, refs)
    check("B1 no refs -> one run", plan["planned_runs"] == 1,
          str(plan["planned_runs"]))

    scan2 = scan_of("\\documentclass{article}\\begin{document}"
                    "\\section{A}\\label{a}\\ref{a}\\end{document}\n", "b1.tex")
    plan2 = texbuild.plan_rounds(scan2, {"labels": [{"key": "a"}], "cites": []})
    check("B2 refs -> two runs", plan2["planned_runs"] == 2,
          str(plan2["planned_runs"]))

    scan3 = scan_of("\\documentclass{article}\\begin{document}"
                    "\\cite{k}\\bibliography{r}\\end{document}\n", "b2.tex")
    plan3 = texbuild.plan_rounds(scan3, {"labels": [], "cites": [{"key": "k"}]})
    tools = [s["tool"] for s in plan3["steps"]]
    check("B3 bibtex -> four steps", plan3["planned_runs"] == 4, str(tools))
    check("B4 bibtex step sits between latex runs", tools ==
          ["latex", "bibtex", "latex", "latex"], str(tools))

    log = r"""(./paper.tex
./paper.tex:12: Undefined control sequence.
l.12 \foo
! Missing $ inserted.
l.20 a_b
! Misplaced alignment tab character &.
LaTeX Warning: Reference `fig:x' on input line 30 undefined.
Overfull \hbox (12.3pt too wide) in paragraph at lines 40--42
)
"""
    parsed = texbuild.parse_log(log, "paper.tex")
    check("B5 all three errors parsed, not just the first",
          len(parsed["errors"]) == 3, str([e["message"] for e in
                                           parsed["errors"]]))
    check("B6 file:line error carries its line number",
          any(e["line"] == 12 for e in parsed["errors"]),
          str([e["line"] for e in parsed["errors"]]))
    check("B7 bang-style error carries its l.<n> line",
          any(e["line"] == 20 for e in parsed["errors"]),
          str([e["line"] for e in parsed["errors"]]))
    check("B8 warning line number parsed",
          any(w["line"] == 30 for w in parsed["warnings"]),
          str([w["line"] for w in parsed["warnings"]]))
    check("B9 overfull box parsed",
          parsed["overfull"] and parsed["overfull"][0]["pt"] == 12.3,
          str(parsed["overfull"]))
    cause, fix = texbuild.explain("Undefined control sequence")
    check("B10 known symptom maps to a real cause",
          "命令未定义" in cause and fix, cause)
    cause2, _ = texbuild.explain("something nobody has ever seen")
    check("B11 unknown symptom says so instead of guessing",
          "未在已知症状表" in cause2, cause2)

    # Drive the live path with the stand-in engine.
    live_dir = os.path.join(WORK, "live")
    os.makedirs(live_dir)
    tex = os.path.join(live_dir, "paper.tex")
    with io.open(tex, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(DOC)
    engine = {"name": "fake", "version": "3.14",
              "path": sys.executable,
              "prefix": [os.path.join(FIXTURES, "fake_engine.py")]}
    result = texbuild.run_live(tex, engine, os.path.join(live_dir, "out"),
                               max_runs=5)
    check("B12 live mode reports mode=live", result["mode"] == "live")
    check("B13 live mode converges", result["converged"] is True,
          str(result["converged"]))
    check("B14 convergence needs more than one run",
          len(result["runs"]) >= 2, str(len(result["runs"])))
    check("B15 live parse finds every error in the log",
          len(result["parsed"]["errors"]) == 3,
          str(len(result["parsed"]["errors"])))
    check("B16 command disables shell escape",
          "-no-shell-escape" in result["runs"][0]["cmd"],
          result["runs"][0]["cmd"])
    check("B17 command does not halt on first error",
          "-halt-on-error" not in result["runs"][0]["cmd"],
          result["runs"][0]["cmd"])


def test_diff():
    old = scan_of(r"""\documentclass{article}
\begin{document}
\section{Results}\label{s}
We reach 53.1 AP at 11.4 ms, a 3.7 point gain.
As Table~\ref{tab:a} shows.
\end{document}
""", "old.tex")
    new = scan_of(r"""\documentclass{article}
\begin{document}
\section{Experimental Results}\label{s}
We reach 53.4 AP at 11.4 ms, a 3.7 point gain. % 修正：取三次运行中位数
As Table~\ref{tab:b} shows.
\end{document}
""", "new.tex")
    findings, summary = texdiff.compare(old, new)
    changes = find(findings, "VALUE_CHANGED")
    check("D1 value change detected", len(changes) == 1,
          str([(c["old"], c["new"]) for c in changes]))
    check("D2 changed value pairs 53.1 -> 53.4",
          changes and changes[0]["old"] == "53.1" and changes[0]["new"] == "53.4",
          str([(c["old"], c["new"]) for c in changes]))
    check("D3 annotated change is a note, not a warning",
          changes and changes[0]["severity"] == texcheck.NOTE,
          changes[0]["severity"] if changes else "")
    check("D4 neighbouring numbers are not reported as deleted",
          not find(findings, "VALUE_REMOVED"),
          str([f["message"] for f in find(findings, "VALUE_REMOVED")]))
    check("D5 retargeted reference detected",
          bool(find(findings, "REF_RETARGETED")))
    check("D6 renamed section detected",
          bool(find(findings, "SECTION_RENAMED")))
    check("D7 unannotated counter is zero here", summary["unannotated"] == 0,
          str(summary["unannotated"]))

    silent = texdiff.compare(old, scan_of(
        r"""\documentclass{article}
\begin{document}
\section{Results}\label{s}
We reach 53.4 AP at 11.4 ms, a 3.7 point gain.
As Table~\ref{tab:a} shows.
\end{document}
""", "silent.tex"))[0]
    silent_change = find(silent, "VALUE_CHANGED")
    check("D8 unexplained value change stays a warning",
          silent_change and silent_change[0]["severity"] == texcheck.WARN,
          silent_change[0]["severity"] if silent_change else "")


def test_manifest_and_harness():
    case = os.path.join(WORK, "case_ok")
    os.makedirs(case)
    for name in ("paper_ok.tex", "refs.bib"):
        shutil.copy(os.path.join(FIXTURES, name), os.path.join(case, name))
    out = os.path.join(WORK, "case_ok_out")
    code = he.run(case, out, required=("abstract", "keywords"))
    result = json.load(io.open(os.path.join(out, "result.json"),
                               encoding="utf-8"))
    manifest = json.load(io.open(os.path.join(out, "reproduce.json"),
                                 encoding="utf-8"))

    check("M1 harness exits 0", code == 0, str(code))
    for key in ("case_id", "status", "status_reason", "inputs", "build",
                "checks", "refs", "diff", "findings", "artifacts", "repro",
                "uncertainty"):
        check("M2 result.json has %s" % key, key in result)
    check("M3 clean paper has no errors", result["checks"]["errors"] == 0,
          str([f["code"] for f in result["findings"]
               if f["severity"] == "error"]))
    check("M4 no engine is stated, not hidden",
          any(f["code"] == "NO_TEX_ENGINE" for f in result["findings"]))
    check("M5 manifest refuses to claim verified without a log",
          manifest["verified"] is False)
    check("M6 manifest lists what is missing",
          len(manifest["missing"]) >= 4, str(len(manifest["missing"])))
    check("M7 manifest records every input hash",
          all(item["sha256"] for item in manifest["sources"]))
    check("M8 planned rounds are recorded",
          manifest["toolchain"]["planned_runs"] == 4,
          str(manifest["toolchain"]["planned_runs"]))
    check("M9 reproduce.md is produced",
          os.path.exists(os.path.join(out, "reproduce.md")))
    check("M10 label map is produced",
          os.path.exists(os.path.join(out, "label_map.json")))
    check("M11 status is partial when nothing could be compiled",
          result["status"] == "partial", result["status"])
    check("M12 bad-news reason names the missing engine",
          any("静态推演" in r for r in result["status_reason"]),
          str(result["status_reason"]))

    # determinism: the same input must produce the same findings
    out2 = os.path.join(WORK, "case_ok_out2")
    he.run(case, out2, required=("abstract", "keywords"))
    first = json.load(io.open(os.path.join(out, "diagnostics.json"),
                              encoding="utf-8"))
    second = json.load(io.open(os.path.join(out2, "diagnostics.json"),
                               encoding="utf-8"))
    check("M13 findings are reproducible run to run",
          first == second)

    bad = os.path.join(WORK, "case_bad")
    os.makedirs(bad)
    for name in ("paper_bad.tex", "refs.bib"):
        shutil.copy(os.path.join(FIXTURES, name), os.path.join(bad, name))
    bad_out = os.path.join(WORK, "case_bad_out")
    he.run(bad, bad_out)
    bad_result = json.load(io.open(os.path.join(bad_out, "result.json"),
                                   encoding="utf-8"))
    bad_codes = {f["code"] for f in bad_result["findings"]}
    for expected in ("UNDERSCORE_IN_TEXT", "TABULAR_COL_MISMATCH",
                     "MISSING_PACKAGE", "UNDEFINED_REF", "DUPLICATE_LABEL",
                     "CITE_WITHOUT_BIBLIOGRAPHY"):
        check("M14 bad paper reports %s" % expected, expected in bad_codes,
              str(sorted(bad_codes)))


def test_split_source():
    case = os.path.join(WORK, "case_split")
    os.makedirs(case)
    for name in ("main.tex", "chapter1.tex", "chapter2.tex"):
        shutil.copy(os.path.join(FIXTURES, "split", name),
                    os.path.join(case, name))
    out = os.path.join(WORK, "case_split_out")
    he.run(case, out)
    result = json.load(io.open(os.path.join(out, "result.json"),
                               encoding="utf-8"))
    got = codes(result["findings"])
    check("P1 included files are discovered",
          set(result["inputs"]["included"]) == {"chapter1.tex",
                                                "chapter2.tex"},
          str(result["inputs"]["included"]))
    check("P2 fragment is not accused of missing \\documentclass",
          "MISSING_DOCUMENTCLASS" not in got, str(sorted(got)))
    check("P3 fragment is not accused of missing \\begin{document}",
          "MISSING_BEGIN_DOCUMENT" not in got, str(sorted(got)))
    check("P4 fragment inherits the document's packages",
          "MISSING_PACKAGE" not in got, str(sorted(got)))
    check("P5 cross-file label resolves (no undefined ref for sec:two)",
          not any(f["code"] == "UNDEFINED_REF" and "sec:two" in f["message"]
                  for f in result["findings"]))
    check("P6 a genuinely missing ref in a fragment is still caught",
          any(f["code"] == "UNDEFINED_REF" and "sec:missing" in f["message"]
              for f in result["findings"]))
    check("P7 a real error inside a fragment is caught",
          "UNDERSCORE_IN_TEXT" in got, str(sorted(got)))
    check("P8 split source is declared as an uncertainty",
          any(u["kind"] == "split_source" for u in result["uncertainty"]))


def test_package_audit():
    audit = os.path.join(ROOT, "scripts", "audit.py")
    if not os.path.exists(audit):
        check("A1 audit script present", False)
        return
    proc = subprocess.run([sys.executable, audit, "--package", ROOT],
                          capture_output=True, text=True)
    check("A1 package audit passes", proc.returncode == 0,
          (proc.stdout or "")[-400:] + (proc.stderr or "")[-200:])


def main():
    sys.stdout.write("self-test: %s\n" % ROOT)
    test_scanner()
    test_structure()
    test_refs()
    test_build()
    test_diff()
    test_manifest_and_harness()
    test_split_source()
    test_package_audit()
    total = PASS + FAIL
    sys.stdout.write("\n%d/%d passed\n" % (PASS, total))
    if FAIL:
        sys.stdout.write("%d FAILED\n" % FAIL)
    shutil.rmtree(WORK, ignore_errors=True)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
