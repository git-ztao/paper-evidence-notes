"""Offline regression and package checks for latex-build-checker.

The fake engine tests exercise process arguments, convergence, logs and PDF
validation. They are driver tests, not evidence that a real TeX distribution
compiled a document. Run the examples with --engine on a TeX-equipped host for
that separate integration check.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import harness_entry
import project
import texbuild
import texcheck
import texdiff
import texrefs
import texscan

MINIMAL = r"""\documentclass{article}
\title{Driver test}
\author{A. Author}
\begin{document}
\maketitle
A minimal manuscript.
\end{document}
"""
VALID_PDF = (b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
             b"2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n"
             b"3 0 obj<</Type/Page/Parent 2 0 R>>endobj\n"
             b"startxref\n0\n%%EOF\n")


def package_audit(root):
    """Harbor limits: UTF-8 text, 50 files, 500KB each, 2MB total, no links."""
    root = Path(root)
    files = [p for p in root.rglob("*") if p.is_file()]
    issues = []
    total = 0
    for path in files:
        if project.linked(path):
            issues.append("symbolic link: " + path.relative_to(root).as_posix())
            continue
        size = path.stat().st_size
        total += size
        if size > 500 * 1024:
            issues.append("file over 500KB: " + path.relative_to(root).as_posix())
        try:
            path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            issues.append("not UTF-8: " + path.relative_to(root).as_posix())
    if len(files) > 50:
        issues.append("more than 50 files")
    if total > 2 * 1024 * 1024:
        issues.append("package over 2MB")
    skill = root / "SKILL.md"
    if not skill.is_file():
        issues.append("SKILL.md missing")
    else:
        text = skill.read_text(encoding="utf-8")
        parts = text.split("---", 2)
        if len(parts) < 3 or parts[0].strip():
            issues.append("invalid YAML frontmatter delimiters")
        else:
            keys = []
            for line in parts[1].splitlines():
                if line and not line[0].isspace() and ":" in line:
                    keys.append(line.split(":", 1)[0].strip())
            if set(keys) != {"name", "description"}:
                issues.append("frontmatter must contain only name and description")
    github = root / "GITHUB_URL.txt"
    if not github.is_file() or not github.read_text(encoding="utf-8").splitlines()[0].startswith(
            "https://github.com/"):
        issues.append("GITHUB_URL.txt first line is not a GitHub HTTPS URL")
    return {"files": len(files), "bytes": total, "issues": issues}


class SkillTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="latex-skill-test-")
        self.base = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def project(self, text=MINIMAL, name="main.tex"):
        source = self.base / "input"
        source.mkdir()
        (source / name).write_text(text, encoding="utf-8")
        return source

    def fake_engine(self, valid=True):
        script = self.base / "fake_tex.py"
        payload = repr(VALID_PDF if valid else b"%PDF-1.4\ntruncated")
        script.write_text(
            "import pathlib,sys\n"
            "args=sys.argv[1:]\n"
            "out=pathlib.Path(next(a.split('=',1)[1] for a in args if a.startswith('-output-directory=')))\n"
            "source=pathlib.Path(args[-1])\n"
            "base=source.stem\n"
            "(out/(base+'.aux')).write_text('stable\\n',encoding='utf-8')\n"
            "(out/(base+'.log')).write_text('This is pdfTeX driver fixture\\n',encoding='utf-8')\n"
            "(out/(base+'.pdf')).write_bytes(" + payload + ")\n",
            encoding="utf-8")
        return {"name": "pdflatex", "path": sys.executable,
                "prefix": [str(script)], "version": "controlled-driver-fixture"}

    def preview_success(self, *args):
        folder = Path(args[1]) if len(args) > 1 else self.base
        preview = folder / "controlled-preview.png"
        preview.write_bytes(b"controlled-preview")
        return str(preview), {"rendered": True, "human_reviewed": False,
                              "attempted": True, "reason": None}

    def test_bib_entries_do_not_leak_fields(self):
        content = ("@article{a, title={First {Nested} Title}, author={A}, journal={J}, year={2024}}\n"
                   "@book(b, title={Second}, publisher={P}, year={2025})\n")
        entries, issues = texrefs.parse_bib(content)
        self.assertEqual(issues, [])
        self.assertEqual(entries[0]["fields"]["title"], "First {Nested} Title")
        self.assertEqual(entries[1]["fields"]["title"], "Second")
        self.assertNotIn("publisher", entries[0]["fields"])

    def test_unclosed_bib_entry_is_reported(self):
        _entries, issues = texrefs.parse_bib("@article{a, title={Unclosed}")
        self.assertIn("BIB_UNCLOSED_ENTRY", {row["code"] for row in issues})

    def test_empty_declared_bib_makes_citation_undefined(self):
        source = self.project(MINIMAL.replace("A minimal manuscript.",
            "Cite~\\cite{missing}.\\bibliographystyle{plain}\\bibliography{refs}"))
        (source / "refs.bib").write_text("", encoding="utf-8")
        out = self.base / "out"
        self.assertEqual(harness_entry.run(str(source), str(out), static_only=True), 0)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertIn("UNDEFINED_CITE", {row["code"] for row in result["findings"]})

    def test_missing_nested_asset_has_relative_evidence_path(self):
        source = self.project("\\documentclass{article}\n\\begin{document}\n"
                              "\\input{chapters/ch1}\n\\end{document}\n")
        (source / "chapters").mkdir()
        (source / "chapters" / "ch1.tex").write_text(
            "\\includegraphics{fig_missing.pdf}\n", encoding="utf-8")
        out = self.base / "out"
        harness_entry.run(str(source), str(out), static_only=True)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        asset = next(row for row in result["findings"] if row["code"] == "ASSET_NOT_FOUND")
        self.assertEqual(asset["file"], "chapters/ch1.tex")
        self.assertIn("chapters/ch1.tex", result["inputs"]["included"])

    def test_starred_graphics_is_checked(self):
        source = self.project("\\documentclass{article}\n\\usepackage{graphicx}\n"
                              "\\begin{document}\n\\includegraphics*{missing.pdf}\n\\end{document}\n")
        out = self.base / "out"
        harness_entry.run(str(source), str(out), static_only=True)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertIn("ASSET_NOT_FOUND", {row["code"] for row in result["findings"]})

    def test_commented_documentclass_is_not_a_main_candidate(self):
        source = self.project("% \\documentclass{bad}\n" + MINIMAL)
        _main, mains = harness_entry.pick_main([str(source / "main.tex")])
        self.assertEqual(len(mains), 1)
        scan = texscan.scan_file(str(source / "main.tex"))
        self.assertEqual(sum(c["name"] == "documentclass" for c in scan["commands"]), 1)

    def test_magic_comment_selects_engine(self):
        source = self.project("% !TEX program = lualatex\n" + MINIMAL)
        scan = texscan.scan_file(str(source / "main.tex"))
        self.assertEqual(harness_entry.engine_from_source(scan), "lualatex")

    def test_biblatex_backend_plan(self):
        for backend, expected in (("biber", "biber"), ("bibtex", "bibtex"), ("bibtex8", "bibtex8")):
            text = ("\\documentclass{article}\n\\usepackage[backend=%s]{biblatex}\n"
                    "\\addbibresource{refs.bib}\n\\begin{document}\\cite{x}\n"
                    "\\printbibliography\n\\end{document}\n" % backend)
            scan = texscan.scan_source(texscan.Source(str(self.base / (backend + ".tex")), text))
            plan = texbuild.plan_rounds(scan, {"labels": [], "cites": [{"key": "x"}]})
            self.assertEqual(plan["steps"][1]["tool"], expected)

    def test_pdf_header_alone_is_rejected(self):
        path = self.base / "bad.pdf"
        path.write_bytes(b"%PDF-1.7\ntruncated")
        self.assertFalse(texbuild.validate_pdf(path)["valid"])
        good = self.base / "good.pdf"
        good.write_bytes(VALID_PDF)
        self.assertTrue(texbuild.validate_pdf(good)["valid"])

    def test_live_driver_converges_and_retains_each_pass(self):
        source = self.project()
        out = self.base / "build"
        with mock.patch.object(texbuild, "render_pdf_preview",
                               side_effect=lambda *_args: self.preview_success(*_args)):
            result = texbuild.run_live(str(source / "main.tex"), self.fake_engine(), str(out))
        self.assertTrue(result["converged"], result["error"])
        self.assertEqual(len(result["runs"]), 2)
        self.assertTrue(Path(result["pdf_path"]).is_file())
        self.assertGreaterEqual(len(result["pass_logs"]), 4)
        command = result["runs"][0]["argv"]
        self.assertIn("-no-shell-escape", command)
        self.assertNotIn("-halt-on-error", command)

    def test_live_driver_rejects_truncated_pdf(self):
        source = self.project()
        result = texbuild.run_live(str(source / "main.tex"), self.fake_engine(valid=False),
                                   str(self.base / "build"))
        self.assertFalse(result["converged"])
        self.assertIsNone(result["pdf_path"])
        self.assertIn("PDF validation failed", result["error"])

    def test_full_harness_live_status_and_artifacts(self):
        source = self.project()
        out = self.base / "out"
        with mock.patch.object(harness_entry.texbuild, "detect_engines",
                               return_value=[self.fake_engine()]), \
             mock.patch.object(harness_entry.texbuild, "render_pdf_preview",
                               side_effect=lambda *_args: self.preview_success(*_args)):
            code = harness_entry.run(str(source), str(out), engine_name="pdflatex")
        self.assertEqual(code, 0)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "success")
        self.assertTrue(result["repro"]["verified"])
        for artifact in result["artifacts"]:
            self.assertTrue((out / artifact).is_file(), artifact)

    def test_log_parser_keeps_multiple_errors(self):
        parsed = texbuild.parse_log("./main.tex:10: Undefined control sequence.\n"
                                    "! Missing $ inserted.\nl.22 x_1\n"
                                    "./style.sty:31: Option clash for package xcolor\n",
                                    "main.tex")
        self.assertGreaterEqual(len(parsed["errors"]), 3)
        self.assertEqual({row["line"] for row in parsed["errors"]}, {10, 22, 31})

    def test_empty_input_and_ambiguous_main_fail_honestly(self):
        empty = self.base / "empty"
        empty.mkdir()
        out = self.base / "empty-out"
        self.assertEqual(harness_entry.run(str(empty), str(out), static_only=True), 2)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "error")
        source = self.project()
        (source / "other.tex").write_text(MINIMAL, encoding="utf-8")
        self.assertEqual(harness_entry.run(str(source), str(self.base / "ambiguous"), static_only=True), 2)

    def test_repeat_run_uses_new_project_slot(self):
        source = self.project()
        out = self.base / "out"
        harness_entry.run(str(source), str(out), static_only=True)
        harness_entry.run(str(source), str(out), static_only=True)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["project"]["root"], "project-002")
        self.assertTrue((out / "repaired" / "main.tex").is_file())
        self.assertTrue((out / "project-002" / "main.tex").is_file())

    def test_case_contract_status_and_custom_value(self):
        source = self.project()
        case = {"case_id": "fixed-case", "output_contract": {
            "type": "object", "required": ["case_id", "status", "custom"],
            "properties": {"case_id": {"type": "string"},
                           "status": {"enum": ["completed", "partially_completed", "failed"]},
                           "custom": {"type": "string"}}}}
        (source / "case.json").write_text(json.dumps(case), encoding="utf-8")
        out = self.base / "out"
        harness_entry.run(str(source), str(out), static_only=True,
                          overrides={"custom": "observed-value"})
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["case_id"], "fixed-case")
        self.assertEqual(result["status"], "partially_completed")
        self.assertEqual(result["custom"], "observed-value")
        self.assertIn("sources", result)
        self.assertIn("uncertainty", result)
        self.assertIn("change_log", result)

    def test_entry_exception_still_writes_result(self):
        source = self.project()
        out = self.base / "out"
        with mock.patch.object(harness_entry, "run", side_effect=RuntimeError("injected")):
            code = harness_entry.main(["--input", str(source), "--out", str(out), "--static-only"])
        self.assertEqual(code, 2)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "error")
        self.assertEqual(result["findings"][0]["code"], "HARNESS_EXCEPTION")

    def test_starred_float_is_numbered_and_displaymath_is_not(self):
        text = ("\\documentclass{article}\n\\begin{document}\n"
                "\\begin{figure*}\\caption{Wide}\\label{fig:wide}\\end{figure*}\n"
                "\\begin{displaymath}a=b\\end{displaymath}\n\\end{document}\n")
        scan = texscan.scan_source(texscan.Source(str(self.base / "float.tex"), text))
        _findings, data = texrefs.resolve(scan, bib_texts={})
        self.assertEqual(data["counters"]["figure"], 1)
        self.assertEqual(data["counters"]["equation"], 0)
        self.assertEqual(data["labels"][0]["number"], "1")

    def test_tabularx_uses_second_argument_as_colspec(self):
        text = ("\\documentclass{article}\n\\usepackage{tabularx}\n\\begin{document}\n"
                "\\begin{tabularx}{\\textwidth}{XX}a & b & c\\\\\\end{tabularx}\n"
                "\\end{document}\n")
        scan = texscan.scan_source(texscan.Source(str(self.base / "table.tex"), text))
        findings, _stats = texcheck.run(scan)
        self.assertIn("TABULAR_COL_MISMATCH", {row["code"] for row in findings})

    def test_equation_environment_change_is_diffed(self):
        old = texscan.scan_source(texscan.Source(str(self.base / "old.tex"),
            "\\begin{equation}a=1\\end{equation}\n"))
        new = texscan.scan_source(texscan.Source(str(self.base / "new.tex"),
            "\\begin{equation}a=2\\end{equation}\n"))
        _findings, summary = texdiff.compare(old, new)
        self.assertEqual(summary["math_changes"], 1)

    def test_repeated_log_messages_are_not_collapsed(self):
        parsed = texbuild.parse_log("! Undefined control sequence.\n"
                                    "! Undefined control sequence.\n", "main.tex")
        self.assertEqual(len(parsed["errors"]), 2)
        self.assertTrue(all(row["file"] is None for row in parsed["errors"]))

    def test_nocite_requires_bibtex_round(self):
        text = ("\\documentclass{article}\n\\begin{document}\\nocite{*}\n"
                "\\bibliography{refs}\n\\end{document}\n")
        scan = texscan.scan_source(texscan.Source(str(self.base / "nocite.tex"), text))
        plan = texbuild.plan_rounds(scan, {"labels": [], "cites": [{"key": "*"}]})
        self.assertEqual(plan["steps"][1]["tool"], "bibtex")

    def test_split_labels_receive_document_wide_numbers(self):
        out = self.base / "split-out"
        harness_entry.run(str(ROOT / "examples" / "split"), str(out), static_only=True)
        labels = json.loads((out / "label_map.json").read_text(encoding="utf-8"))["labels"]
        numbers = {row["key"]: row["number"] for row in labels}
        self.assertEqual(numbers["sec:one"], "1")
        self.assertEqual(numbers["sec:two"], "2")
        self.assertEqual(numbers["eq:one"], "1")
        self.assertEqual(numbers["tab:two"], "1")
        self.assertTrue(all(not row.get("external") for row in labels))

    def test_input_paths_with_spaces(self):
        source = self.base / "project with spaces"
        source.mkdir()
        (source / "main file.tex").write_text(MINIMAL, encoding="utf-8")
        out = self.base / "out with spaces"
        self.assertEqual(harness_entry.run(str(source), str(out), static_only=True), 0)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["inputs"]["main"], "main file.tex")

    def test_includegraphics_is_not_an_include_command(self):
        source = self.project("\\documentclass{article}\n\\usepackage{graphicx}\n"
                              "\\begin{document}\n\\includegraphics{figure.pdf}\n\\end{document}\n")
        (source / "figure.pdf").write_bytes(VALID_PDF)
        out = self.base / "out"
        harness_entry.run(str(source), str(out), static_only=True)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertNotIn("INPUT_NOT_FOUND", {row["code"] for row in result["findings"]})
        self.assertNotIn("ASSET_NOT_FOUND", {row["code"] for row in result["findings"]})

    def test_includeonly_limits_include_but_not_input(self):
        source = self.project("\\documentclass{article}\n\\includeonly{a}\n\\begin{document}\n"
                              "\\include{a}\n\\include{b}\n\\input{c}\n\\end{document}\n")
        for name in ("a", "b", "c"):
            (source / (name + ".tex")).write_text("\\section{%s}\\label{sec:%s}\n" % (name, name),
                                                   encoding="utf-8")
        out = self.base / "out"
        harness_entry.run(str(source), str(out), static_only=True)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        keys = {row["key"] for row in json.loads((out / "label_map.json").read_text(encoding="utf-8"))["labels"]}
        self.assertEqual(keys, {"sec:a", "sec:c"})
        self.assertNotIn("INPUT_NOT_FOUND", {row["code"] for row in result["findings"]})

    def test_chapter_counters_reset_and_full_hardcoded_number_is_checked(self):
        text = ("\\documentclass{book}\n\\begin{document}\n"
                "\\chapter{One}\\begin{figure}\\caption{F1}\\label{fig:one}\\end{figure}\n"
                "\\chapter{Two}\\begin{figure}\\caption{F2}\\label{fig:two}\\end{figure}\n"
                "图 2-99\n\\end{document}\n")
        source = self.project(text)
        out = self.base / "out"
        harness_entry.run(str(source), str(out), static_only=True)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        numbers = {row["key"]: row["number"] for row in json.loads((out / "label_map.json").read_text(encoding="utf-8"))["labels"]}
        self.assertEqual(numbers, {"fig:one": "1.1", "fig:two": "2.1"})
        stale = [row for row in result["findings"] if row["code"] == "HARDCODED_REF_STALE"]
        self.assertEqual(len(stale), 1)

    def test_repeated_include_reports_duplicate_label(self):
        source = self.project("\\documentclass{article}\n\\begin{document}\n"
                              "\\input{child}\n\\input{child}\n\\end{document}\n")
        (source / "child.tex").write_text("\\section{Child}\\label{sec:child}\n", encoding="utf-8")
        out = self.base / "out"
        harness_entry.run(str(source), str(out), static_only=True)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertIn("DUPLICATE_LABEL", {row["code"] for row in result["findings"]})

    def test_requirepackage_biblatex_backend(self):
        text = ("\\documentclass{article}\n\\RequirePackage[backend=bibtex8]{biblatex}\n"
                "\\addbibresource{refs.bib}\n\\begin{document}\\cite{x}\n"
                "\\printbibliography\n\\end{document}\n")
        scan = texscan.scan_source(texscan.Source(str(self.base / "required.tex"), text))
        plan = texbuild.plan_rounds(scan, {"labels": [], "cites": [{"key": "x"}]})
        self.assertEqual(plan["steps"][1]["tool"], "bibtex8")

    def test_zero_page_pdf_is_rejected_without_pdfinfo(self):
        path = self.base / "zero.pdf"
        path.write_bytes(VALID_PDF.replace(b"/Count 1", b"/Count 0"))
        with mock.patch.object(texbuild.shutil, "which", return_value=None):
            self.assertFalse(texbuild.validate_pdf(path)["valid"])

    def test_file_line_errors_cover_case_and_biblatex_extensions(self):
        parsed = texbuild.parse_log("./MAIN.TEX:10: Undefined control sequence.\n"
                                    "./chapter.ltx:12: Missing $ inserted.\n"
                                    "./style.bbx:14: Illegal unit of measure.\n", "main.tex")
        self.assertEqual([row["line"] for row in parsed["errors"]], [10, 12, 14])

    def test_same_basename_children_keep_distinct_paths(self):
        source = self.project("\\documentclass{article}\n\\begin{document}\n"
                              "\\input{a/section}\n\\input{b/section}\n\\end{document}\n")
        for folder in ("a", "b"):
            (source / folder).mkdir()
            (source / folder / "section.tex").write_text(
                "\\section{%s}\\label{sec:%s}\n" % (folder, folder), encoding="utf-8")
        out = self.base / "out"
        harness_entry.run(str(source), str(out), static_only=True)
        labels = json.loads((out / "label_map.json").read_text(encoding="utf-8"))["labels"]
        files = {row["key"]: row["file"] for row in labels}
        self.assertEqual(files, {"sec:a": "a/section.tex", "sec:b": "b/section.tex"})

    def test_crefrange_resolves_both_endpoints(self):
        text = ("\\documentclass{article}\n\\begin{document}\n"
                "\\section{A}\\label{sec:a}\n\\section{B}\\label{sec:b}\n"
                "\\crefrange{sec:missing}{sec:b}\n\\end{document}\n")
        source = self.project(text)
        out = self.base / "out"
        harness_entry.run(str(source), str(out), static_only=True)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        undefined = {row.get("key") for row in result["findings"] if row["code"] == "UNDEFINED_REF"}
        self.assertEqual(undefined, {"sec:missing"})
        unused = next(row for row in result["findings"] if row["code"] == "UNUSED_LABEL")
        self.assertNotIn("sec:b", unused["keys"])

    def test_output_inside_baseline_is_rejected(self):
        original = self.project()
        work = self.base / "work"
        work.mkdir()
        (work / "main.tex").write_text(MINIMAL, encoding="utf-8")
        out = original / "audit-out"
        code = harness_entry.run(str(work), str(out), static_only=True, baseline_dir=str(original))
        self.assertEqual(code, 2)
        self.assertFalse((out / "repaired").exists())
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "error")

    def test_dynamic_include_is_explicit_uncertainty(self):
        source = self.project("\\documentclass{article}\n\\newcommand{\\childname}{child}\n"
                              "\\begin{document}\n\\input{\\childname}\n\\end{document}\n")
        out = self.base / "out"
        harness_entry.run(str(source), str(out), static_only=True)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertIn("INPUT_UNRESOLVED", {row["code"] for row in result["findings"]})
        self.assertIn("unresolved_inputs", {row["kind"] for row in result["uncertainty"]})

    def test_dotted_pdf_preview_path(self):
        pdf = self.base / "paper.v1.pdf"
        pdf.write_bytes(VALID_PDF)
        def fake_run(argv, **kwargs):
            Path(str(argv[-1]) + ".png").write_bytes(b"png")
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        with mock.patch.object(texbuild.shutil, "which", return_value="pdftoppm"), \
             mock.patch.object(texbuild.subprocess, "run", side_effect=fake_run):
            preview, visual = texbuild.render_pdf_preview(pdf, self.base)
        self.assertTrue(visual["rendered"])
        self.assertTrue(preview.endswith("paper.v1-preview.png"))

    def test_renderer_rejection_blocks_success_and_pdf_artifact(self):
        source = self.project()
        out = self.base / "out"
        rejected = (None, {"rendered": False, "human_reviewed": False,
                           "attempted": True, "reason": "invalid xref"})
        with mock.patch.object(harness_entry.texbuild, "detect_engines",
                               return_value=[self.fake_engine()]), \
             mock.patch.object(harness_entry.texbuild, "render_pdf_preview", return_value=rejected):
            harness_entry.run(str(source), str(out), engine_name="pdflatex")
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "partial")
        self.assertFalse(result["repro"]["verified"])
        self.assertIsNone(result["build"]["pdf"])
        self.assertIn("INVALID_PDF", {row["code"] for row in result["findings"]})

    def test_strict_contract_projection_and_audit_sidecar(self):
        source = self.project()
        source.joinpath("case.json").write_text(json.dumps({
            "case_id": "strict", "output_contract": {
                "type": "object", "additionalProperties": False,
                "required": ["case_id", "status"],
                "properties": {"case_id": {"type": "string"},
                               "status": {"enum": ["success", "partial", "error"]}}}
        }), encoding="utf-8")
        out = self.base / "strict-out"
        harness_entry.run(str(source), str(out), static_only=True)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(set(result), {"case_id", "status"})
        self.assertEqual(result["status"], "partial")
        self.assertTrue(project.good(result, json.loads((source / "case.json").read_text(encoding="utf-8"))["output_contract"]))
        audit = json.loads((out / "run-record.json").read_text(encoding="utf-8"))
        self.assertIn("sources", audit)
        self.assertIn("uncertainty", audit)
        self.assertIn("change_log", audit)

    def test_contract_downgrade_sidecar_uses_final_status(self):
        result = {"case_id": "strict", "status": "success", "status_reason": ["clean"],
                  "sources": [], "uncertainty": [], "change_log": [], "artifacts": ["result.json"],
                  "project": {}, "build": {}}
        case = {"output_contract": {"type": "object", "additionalProperties": False,
                "required": ["case_id", "status", "status_reason", "custom"],
                "properties": {"case_id": {"type": "string"},
                               "status": {"enum": ["success", "partial", "error"]},
                               "status_reason": {"type": "array", "items": {"type": "string"}},
                               "custom": {"type": "string"}}}}
        out = self.base / "strict-sidecar"
        harness_entry._write_final_result(str(out), result, case, {})
        projected = json.loads((out / "result.json").read_text(encoding="utf-8"))
        audit = json.loads((out / "run-record.json").read_text(encoding="utf-8"))
        self.assertEqual(projected["status"], "partial")
        self.assertEqual(audit["status"], "partial")
        self.assertEqual(audit["status_reason"], projected["status_reason"])
        self.assertIn("output_contract", {row["kind"] for row in audit["uncertainty"]})

    def test_contract_downgrade_updates_reason(self):
        result = {"case_id": "x", "status": "success", "status_reason": ["clean"],
                  "sources": [], "uncertainty": [], "change_log": [], "project": {}, "build": {}}
        case = {"output_contract": {"type": "object", "required": ["custom"],
                "properties": {"custom": {"type": "string"}}}}
        project.bind_contract(result, case, {})
        self.assertEqual(result["status"], "partial")
        self.assertTrue(any("custom" in reason for reason in result["status_reason"]))

    def test_appendix_and_explicit_counter_numbers(self):
        appendix = ("\\documentclass{book}\n\\begin{document}\n"
                    "\\chapter{Main}\\label{chap:main}\n\\appendix\n"
                    "\\chapter{Appendix}\\label{chap:app}\n"
                    "\\begin{figure}\\caption{A}\\label{fig:app}\\end{figure}\n"
                    "\\begin{equation}a=b\\label{eq:app}\\end{equation}\n\\end{document}\n")
        source = self.project(appendix)
        out = self.base / "appendix-out"
        harness_entry.run(str(source), str(out), static_only=True)
        labels = json.loads((out / "label_map.json").read_text(encoding="utf-8"))["labels"]
        numbers = {row["key"]: row["number"] for row in labels}
        self.assertEqual(numbers, {"chap:main": "1", "chap:app": "A",
                                   "fig:app": "A.1", "eq:app": "A.1"})
        scan = texscan.scan_source(texscan.Source(str(self.base / "counter.tex"),
            "\\section{One}\\label{sec:one}\\setcounter{section}{4}\\section{Five}\\label{sec:five}"))
        _findings, data = texrefs.resolve(scan, bib_texts={})
        self.assertEqual(data["labels"][-1]["number"], "5")

    def test_english_chapter_references_accept_existing_numbers(self):
        text = ("\\documentclass{book}\n\\begin{document}\\chapter{One}\n"
                "\\begin{figure}\\caption{A}\\label{fig:a}\\end{figure}\n"
                "Figure 1.1 and Figure 2.99\n\\end{document}\n")
        source = self.project(text)
        out = self.base / "english-out"
        harness_entry.run(str(source), str(out), static_only=True)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        stale = [row for row in result["findings"] if row["code"] == "HARDCODED_REF_STALE"]
        self.assertEqual(len(stale), 1)
        self.assertIn("2.99", stale[0]["message"])

    def test_inactive_conditional_include_is_ignored(self):
        source = self.project("\\documentclass{article}\n\\begin{document}\n"
                              "\\iffalse\n\\input{missing}\n\\fi\n"
                              "\\newcommand{\\unused}{\\input{also_missing}}\n"
                              "\\section{Real}\\label{sec:real}\n\\end{document}\n")
        out = self.base / "conditional-out"
        harness_entry.run(str(source), str(out), static_only=True)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertNotIn("INPUT_NOT_FOUND", {row["code"] for row in result["findings"]})

    def test_pass_options_biblatex_backend(self):
        text = ("\\documentclass{article}\n\\PassOptionsToPackage{backend=bibtex8}{biblatex}\n"
                "\\usepackage{biblatex}\n\\addbibresource{refs.bib}\n"
                "\\begin{document}\\cite{x}\\printbibliography\\end{document}\n")
        scan = texscan.scan_source(texscan.Source(str(self.base / "pass.tex"), text))
        plan = texbuild.plan_rounds(scan, {"labels": [], "cites": [{"key": "x"}]})
        self.assertEqual(plan["steps"][1]["tool"], "bibtex8")

    def test_tectonic_construction_continues_after_errors(self):
        script = self.base / "fake_tectonic.py"
        script.write_text(
            "import pathlib,sys\nargs=sys.argv[1:]\nout=pathlib.Path(args[args.index('--outdir')+1])\n"
            "base=pathlib.Path(args[-1]).stem\n"
            "(out/(base+'.log')).write_text('controlled\\n',encoding='utf-8')\n"
            "(out/(base+'.pdf')).write_bytes(" + repr(VALID_PDF) + ")\n", encoding="utf-8")
        engine = {"name": "tectonic", "path": sys.executable, "prefix": [str(script)],
                  "version": "controlled"}
        source = self.project()
        with mock.patch.object(texbuild, "render_pdf_preview",
                               side_effect=lambda *_args: self.preview_success(*_args)):
            result = texbuild.run_live(str(source / "main.tex"), engine, str(self.base / "tectonic"))
        argv = result["runs"][0]["argv"]
        self.assertIn("-Z", argv)
        self.assertIn("continue-on-errors", argv)

    def test_error_exit_declares_result_artifact_and_gbk_decodes(self):
        empty = self.base / "empty"
        empty.mkdir()
        out = self.base / "empty-result"
        harness_entry.run(str(empty), str(out), static_only=True)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["artifacts"], ["result.json"])
        self.assertEqual(texbuild.decode_evidence("中国大陆日志".encode("gb18030")), "中国大陆日志")

    def test_baseline_records_only_real_work_copy_changes(self):
        original = self.project()
        work = self.base / "work"
        work.mkdir()
        (work / "main.tex").write_text(MINIMAL.replace("A minimal manuscript.",
                                                       "A repaired manuscript."), encoding="utf-8")
        out = self.base / "baseline-out"
        harness_entry.run(str(work), str(out), static_only=True, baseline_dir=str(original))
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        modified = [row for row in result["change_log"] if row["action"] == "modified"]
        self.assertEqual([row["path"] for row in modified], ["main.tex"])
        self.assertIn("repaired manuscript", (out / "changes.diff").read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "partial")

    def test_repair_delivers_clean_copy_without_touching_input(self):
        src = ROOT / "examples" / "fixable"
        before = {p.name: project.digest(p) for p in src.rglob("*") if p.is_file()}
        out = self.base / "repair-out"
        code = harness_entry.run(str(src), str(out), static_only=True)
        self.assertEqual(code, 0)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["verification"]["level"], 3)
        self.assertGreater(result["checks"]["errors"], 0, "fixture must start dirty")
        self.assertGreater(result["repair"]["applied"], 0)
        self.assertEqual(result["repair"]["applied"] + result["repair"]["skipped"],
                         result["repair"]["planned"])
        verification = result["repair"]["verification"]
        self.assertTrue(verification["clean"])
        self.assertEqual(verification["errors"], 0)
        repaired = (out / "repaired" / "paper_fixable.tex").read_text(encoding="utf-8")
        self.assertIn("\\maketitle", repaired)
        self.assertIn("\\usepackage{booktabs}", repaired)
        self.assertIn("COCO\\_val", repaired)
        self.assertNotIn("COCO_val", repaired)
        self.assertLess(repaired.index("\\usepackage{geometry}"),
                        repaired.index("\\usepackage{booktabs}"))
        self.assertEqual(before,
                         {p.name: project.digest(p) for p in src.rglob("*") if p.is_file()})
        diff = (out / "changes.diff").read_text(encoding="utf-8")
        self.assertIn("+\\maketitle", diff)
        for artifact in result["artifacts"]:
            self.assertTrue((out / artifact).is_file(), artifact)
        plan = json.loads((out / "repair_plan.json").read_text(encoding="utf-8"))
        applied = [row for row in plan["repairs"] if row["applied"]]
        self.assertTrue(applied)
        for row in applied:
            self.assertEqual(row["confidence"], "safe")
            self.assertTrue(row["rationale"])
            self.assertTrue(row["id"].startswith("R"))

    def test_manual_findings_are_reported_but_never_rewritten(self):
        src = ROOT / "examples" / "bad"
        out = self.base / "bad-out"
        harness_entry.run(str(src), str(out), static_only=True)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "partial")
        plan = json.loads((out / "repair_plan.json").read_text(encoding="utf-8"))
        manual = [row for row in plan["repairs"] if row["confidence"] == "manual"]
        self.assertTrue(manual, "the dirty fixture has author-intent problems")
        self.assertFalse(any(row["applied"] for row in manual))
        self.assertTrue(all(row["skip_reason"] for row in manual))
        kept = (out / "repaired" / "paper_bad.tex").read_text(encoding="utf-8")
        self.assertIn("53.1 & 11.4 & extra", kept)

    def test_no_repair_keeps_the_run_diagnostic_only(self):
        src = ROOT / "examples" / "fixable"
        out = self.base / "norepair"
        harness_entry.run(str(src), str(out), static_only=True, repair_enabled=False)
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertIsNone(result["repair"])
        self.assertFalse((out / "repaired").exists())
        self.assertNotIn("changes.diff", result["artifacts"])
        self.assertEqual(result["verification"]["level"], 1)
        self.assertEqual(result["status"], "partial")

    def test_review_repair_adds_bibliography_only_when_asked(self):
        source = self.project("\\documentclass{article}\n\\begin{document}\n"
                              "We follow \\cite{lin2017} closely.\n\\end{document}\n")
        (source / "refs.bib").write_text(
            "@article{lin2017, title={Focal loss}, year={2017}}\n", encoding="utf-8")
        strict = self.base / "strict-cite"
        harness_entry.run(str(source), str(strict), static_only=True)
        first = json.loads((strict / "result.json").read_text(encoding="utf-8"))
        self.assertIn("CITE_WITHOUT_BIBLIOGRAPHY",
                      {row["code"] for row in first["findings"]})
        self.assertNotIn("\\bibliography",
                         (strict / "repaired" / "main.tex").read_text(encoding="utf-8"))
        loose = self.base / "loose-cite"
        harness_entry.run(str(source), str(loose), static_only=True, include_review=True)
        second = json.loads((loose / "result.json").read_text(encoding="utf-8"))
        self.assertIn("\\bibliography{refs}",
                      (loose / "repaired" / "main.tex").read_text(encoding="utf-8"))
        self.assertEqual(second["repair"]["verification"]["errors"], 0)

    def test_repair_recheck_reuses_the_available_engine(self):
        src = ROOT / "examples" / "fixable"
        out = self.base / "live-repair"
        with mock.patch.object(harness_entry.texbuild, "detect_engines",
                               return_value=[self.fake_engine()]), \
             mock.patch.object(harness_entry.texbuild, "render_pdf_preview",
                               side_effect=lambda *_a: self.preview_success(*_a)):
            harness_entry.run(str(src), str(out), engine_name="pdflatex")
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["repair"]["verification"]["mode"], "live")
        self.assertEqual(result["repair"]["verification"]["engine"], "pdflatex")
        self.assertEqual(result["verification"]["level"], 4)
        self.assertEqual(result["status"], "success")

    def test_static_success_needs_explicit_optin(self):
        src = ROOT / "examples" / "ok"
        default = self.base / "ok-default"
        harness_entry.run(str(src), str(default), static_only=True)
        first = json.loads((default / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(first["verification"]["level"], 2)
        self.assertEqual(first["status"], "partial")
        self.assertTrue(any("未产出 PDF" in reason for reason in first["status_reason"]))
        optin = self.base / "ok-optin"
        harness_entry.run(str(src), str(optin), static_only=True,
                          allow_static_success=True)
        second = json.loads((optin / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(second["verification"]["level"], 2)
        self.assertEqual(second["status"], "success")

    def test_examples_generate_all_declared_artifacts(self):
        expected = {"ok": 0, "bad": 8, "revision": 0, "split": 3, "fixable": 4}
        for name, errors in expected.items():
            out = self.base / ("example-" + name)
            code = harness_entry.run(str(ROOT / "examples" / name), str(out), static_only=True)
            self.assertEqual(code, 0, name)
            result = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["checks"]["errors"], errors, name)
            for artifact in result["artifacts"]:
                self.assertTrue((out / artifact).is_file(), artifact)


def main(argv=None):
    parser = argparse.ArgumentParser(description="offline skill regression tests")
    parser.add_argument("--report", help="optional JSON report path")
    args = parser.parse_args(argv)
    audit = package_audit(ROOT)
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(SkillTests)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    payload = {"package": audit, "tests_run": result.testsRun,
               "failures": len(result.failures), "errors": len(result.errors),
               "skipped": len(result.skipped),
               "real_tex_compilation": "not performed by selftest; use a real engine separately",
               "success": result.wasSuccessful() and not audit["issues"]}
    if args.report:
        report = Path(args.report).resolve()
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False))
    return 0 if payload["success"] else 1


if __name__ == "__main__":
    sys.exit(main())
