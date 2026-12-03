#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Synthetic regression tests; never uses official cases or prepared answers."""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

from citation_core import (  # noqa: E402
    CitationError, apply_support_reviews, build_audit, compare_metadata, convert_records,
    duplicate_candidates, merge_exact_records, parse_bibtex, parse_json_records,
    parse_numbered_references, parse_ris, revise_numeric, split_reference_section,
)
from pipeline import discover, finalize, jdump, selftest as pipeline_selftest, validate  # noqa: E402
from preflight import preflight  # noqa: E402


def record(record_id: str, **values):
    base = {"id": record_id, "key": record_id, "entry_type": "article", "title": "A Study", "authors": ["Doe, Jane"], "year": "2024", "venue": "Journal", "doi": "", "arxiv": ""}
    base.update(values)
    return base


def independent(record_id: str, **values):
    base = record(record_id, source_id="independent-test-source", url="https://example.invalid/source", retrieved_at="synthetic-retrieval")
    base.update(values)
    return base


class CitationCoreTests(unittest.TestCase):
    def test_bibtex_nested_braces_and_ris_continuation(self):
        bib = r"@article{x, author={Doe, Jane and Li, Wei}, title={A {Nested} Title}, journal={J}, year={2024}, doi={10.1234/X}}"
        parsed = parse_bibtex(bib, "synthetic")
        self.assertEqual(parsed[0]["title"], "A {Nested} Title")
        self.assertEqual(parsed[0]["doi"], "10.1234/x")
        ris = "TY  - JOUR\nAU  - Doe, Jane\nTI  - A long\n  synthetic title\nPY  - 2024\nER  -\n"
        self.assertEqual(parse_ris(ris, "synthetic")[0]["title"], "A long synthetic title")

    def test_unbalanced_bibtex_and_unterminated_ris_fail(self):
        with self.assertRaises(CitationError):
            parse_bibtex("@article{x, title={broken}", "synthetic")
        with self.assertRaises(CitationError):
            parse_ris("TY  - JOUR\nTI  - Missing terminator\n", "synthetic")

    def test_numeric_ranges_and_reference_section_exclusion(self):
        text = "Evidence [1,3-4] and <sup>2</sup>.\n```text\n[99]\n```\n\n## References\n[1] A\n[2] B\n[3] C\n[4] D\n"
        audit = build_audit(text, parse_numbered_references(split_reference_section(text)[2]))
        self.assertEqual(audit["summary"]["citation_occurrences"], 2)
        self.assertEqual(audit["numbering"]["cited_numbers"], [1, 2, 3, 4])
        self.assertFalse(any(issue.get("number") == 99 for issue in audit["issues"]))

    def test_exact_merge_renumber_and_idempotency(self):
        text = "Second [2]. First [1]. Second again [3].\n\n## References\n[1] One. First[J]. 2024.\n[2] Two. Second[J]. 2024.\n[3] Two. Second[J]. 2024.\n"
        records = parse_numbered_references(split_reference_section(text)[2])
        revised, merged, changes, _ = revise_numeric(text, records)
        self.assertEqual(len(merged), 2)
        self.assertIn("Second [1]. First [2]. Second again [1].", revised)
        self.assertTrue(any(item["action"] == "merge_exact_duplicates" for item in changes))
        revised_twice, merged_twice, _, _ = revise_numeric(revised, merged)
        self.assertEqual(revised_twice, revised)
        self.assertEqual(len(merged_twice), 2)

    def test_reference_heading_and_full_gbt_entry_are_preserved(self):
        text = "Claim [1].\n\n## References\n[1] Doe, Jane. A Study[J]. Nature, 2024, 10(2): 1-5.\n"
        body, heading, reference_text = split_reference_section(text)
        self.assertEqual(heading, "## References\n")
        records = parse_numbered_references(reference_text)
        self.assertEqual(records[0]["venue"], "Nature")
        self.assertEqual(records[0]["volume"], "10")
        self.assertEqual(records[0]["issue"], "2")
        self.assertEqual(records[0]["pages"], "1-5")
        revised, _, _, _ = revise_numeric(text, records)
        self.assertIn("## References\n", revised)
        self.assertIn("[1] Doe, Jane. A Study[J]. Nature, 2024, 10(2): 1-5.", revised)

    def test_no_renumber_preserves_unique_original_numbers(self):
        text = "Duplicate [2]. Unique [3].\n\n## References\n[1] Doe. Same[J]. 2024.\n[2] Doe. Same[J]. 2024.\n[3] Li. Unique[J]. 2024.\n"
        records = parse_numbered_references(split_reference_section(text)[2])
        revised, merged, _, _ = revise_numeric(text, records, renumber=False)
        self.assertIn("Duplicate [1]. Unique [3].", revised)
        self.assertEqual(sorted(item["original_number"] for item in merged), [1, 3])

    def test_exact_merge_preserves_complementary_raw_metadata(self):
        text = "Claim [1,2].\n\n## References\n[1] Doe. Same[J]. 2024. https://example.com/fulltext\n[2] Doe. Same[J]. 2024. DOI: 10.1234/same\n"
        records = parse_numbered_references(split_reference_section(text)[2])
        revised, merged, changes, _ = revise_numeric(text, records)
        self.assertEqual(len(merged), 1)
        self.assertIn("https://example.com/fulltext", revised)
        self.assertIn("10.1234/same", revised)
        self.assertTrue(merged[0]["absorbed_raw_entries"])
        self.assertTrue(changes[0]["absorbed_raw_entries"])

    def test_preprint_published_and_fuzzy_matches_require_review(self):
        left = record("pre", title="A Method for Reliable Citations", arxiv="2401.12345")
        right = record("pub", title="A Method for Reliable Citations", doi="10.1234/published")
        candidate = duplicate_candidates([left, right])[0]
        self.assertFalse(candidate["auto_merge_eligible"])
        fuzzy = duplicate_candidates([record("a", title="A Method for Reliable Citations"), record("b", title="A Method for Reliable Citation")])[0]
        self.assertFalse(fuzzy["auto_merge_eligible"])
        merged, _, _ = merge_exact_records([left, right], [candidate])
        self.assertEqual(len(merged), 2)

    def test_equal_title_different_identifiers_and_types_do_not_merge(self):
        conference = record("conf", title="Same Work", entry_type="inproceedings", doi="10.1234/conf")
        journal = record("jour", title="Same Work", entry_type="article", doi="10.1234/jour")
        candidate = duplicate_candidates([conference, journal])[0]
        self.assertFalse(candidate["auto_merge_eligible"])
        self.assertTrue(candidate["doi_conflict"])
        self.assertTrue(candidate["entry_type_conflict"])
        versioned = duplicate_candidates([record("v1", arxiv="2401.12345v1"), record("v2", arxiv="2401.12345v2")])[0]
        self.assertFalse(versioned["auto_merge_eligible"])

    def test_transitive_bridge_cannot_merge_conflicting_identities(self):
        a = record("a", title="Alpha Work", year="2020", doi="10.1234/a")
        b = record("b", title="", authors=[], year="", doi="10.1234/a", arxiv="2401.00001")
        c = record("c", title="Completely Different", authors=["Smith, Sam"], year="2025", arxiv="2401.00001")
        candidates = duplicate_candidates([a, b, c])
        merged, id_map, changes = merge_exact_records([a, b, c], candidates)
        self.assertEqual(len(merged), 2)
        self.assertNotEqual(id_map["a"], id_map["c"])
        self.assertTrue(any(item["action"] == "reject_transitive_merge" for item in changes))

    def test_duplicate_record_ids_fail_even_with_merge_disabled(self):
        with self.assertRaises(CitationError):
            merge_exact_records([record("x"), record("x", title="Other")], [], merge_exact=False)

    def test_author_date_variants_and_cross_reference_audit(self):
        text = "Prior work (Doe et al., 2024). Doe (2024) also states this. See \\ref{missing}."
        audit = build_audit(text, [record("a")])
        self.assertEqual(len(audit["citation_occurrences"]), 2)
        self.assertEqual(audit["citation_occurrences"][0]["record_ids"], ["a"])
        self.assertIn("missing", audit["cross_references"]["undefined_labels"])
        self.assertFalse(audit["passed"])

    def test_two_author_narrative_citation_is_not_truncated(self):
        joint = record("joint", authors=["Doe, Jane", "Smith, Sam"])
        other = record("smith-other", authors=["Smith, Sam"])
        audit = build_audit("Doe and Smith (2024) report the joint result.", [joint, other])
        self.assertEqual(audit["citation_occurrences"][0]["marker"], "Doe and Smith (2024)")
        self.assertEqual(audit["citation_occurrences"][0]["record_ids"], ["joint"])
        ampersand = build_audit("Doe & Smith (2024) report the joint result.", [joint, other])
        self.assertEqual(ampersand["citation_occurrences"][0]["record_ids"], ["joint"])

    def test_claim_context_preserves_decimals_initials_and_soft_wrap(self):
        text = "The measured value is 1.5 [1].\n"
        records = [dict(record("a", original_number=1))]
        audit = build_audit(text, records)
        self.assertEqual(audit["citation_occurrences"][0]["claim_text"], "The measured value is 1.5 [1].")
        wrapped = build_audit("A treatment improves survival\nin adults [1].\n", records)
        self.assertEqual(wrapped["citation_occurrences"][0]["claim_text"], "A treatment improves survival\nin adults [1].")

    def test_metadata_diff_preserves_author_order(self):
        local = [record("a", authors=["Doe, Jane", "Li, Wei"], doi="10.1234/a")]
        external = [independent("x", authors=["Li, Wei", "Doe, Jane"], doi="10.1234/a")]
        report = compare_metadata(local, external)
        self.assertEqual(report[0]["status"], "mismatch")
        self.assertIn("authors", [delta["field"] for delta in report[0]["field_deltas"]])

    def test_sparse_snapshot_is_not_a_false_mismatch(self):
        local = [record("a", venue="Nature", volume="10", issue="2", pages="1-5", doi="10.1234/a")]
        external = [independent("x", venue="", volume="", issue="", pages="", doi="10.1234/a")]
        report = compare_metadata(local, external)[0]
        self.assertEqual(report["status"], "match")
        self.assertIn("volume", report["uncompared_fields"])

    def test_snapshot_conflict_and_missing_provenance_fail_closed(self):
        local = [record("a", doi="10.1234/a")]
        conflicting = [independent("x", doi="10.1234/a", year="2024"), independent("y", doi="10.1234/a", year="2023")]
        self.assertEqual(compare_metadata(local, conflicting)[0]["status"], "conflict")
        copied = [dict(local[0])]
        self.assertEqual(compare_metadata(local, copied)[0]["status"], "unverified")

    def test_claim_support_gate_requires_all_provenance(self):
        text = "A claim [1].\n\n## References\n[1] Doe. A Study[J]. 2024.\n"
        audit = build_audit(text, parse_numbered_references(split_reference_section(text)[2]))
        occurrence_id = audit["citation_occurrences"][0]["occurrence_id"]
        with self.assertRaises(CitationError):
            apply_support_reviews(audit, [{"occurrence_id": occurrence_id, "support_status": "supported"}])
        with self.assertRaises(CitationError):
            apply_support_reviews(audit, [{"occurrence_id": occurrence_id, "support_status": "supported", "evidence_quote": "q", "evidence_location": "p1", "rationale": "r"}])
        reviewed = apply_support_reviews(audit, [{"occurrence_id": occurrence_id, "support_status": "supported", "evidence_quote": "synthetic evidence", "evidence_location": "p. 1", "source_id": "paper", "rationale": "direct support"}])
        self.assertTrue(reviewed["support_review_complete"])

    def test_bibtex_ris_json_and_styles_roundtrip(self):
        records = [record("a", volume="2", issue="3", pages="10-20", isbn="978-0-1", note="Retain this note", doi="10.1234/a", editors=["Editor, Erin"], series_editors=["Series, Sue"], translators=["Translator, Tom"])]
        bib = convert_records(records, "bibtex")
        ris = convert_records(records, "ris")
        reparsed_bib = parse_bibtex(bib)[0]
        reparsed_ris = parse_ris(ris)[0]
        self.assertEqual(reparsed_bib["pages"], "10-20")
        self.assertEqual(reparsed_bib["issue"], "3")
        self.assertEqual(reparsed_bib["isbn"], "978-0-1")
        self.assertEqual(reparsed_bib["editors"], ["Editor, Erin"])
        self.assertEqual(reparsed_bib["series_editors"], ["Series, Sue"])
        self.assertEqual(reparsed_bib["translators"], ["Translator, Tom"])
        self.assertEqual(reparsed_ris["pages"], "10-20")
        self.assertEqual(reparsed_ris["note"], "Retain this note")
        self.assertEqual(reparsed_ris["authors"], ["Doe, Jane"])
        self.assertEqual(reparsed_ris["editors"], ["Editor, Erin"])
        self.assertIn("[J]", convert_records(records, "gbt7714"))
        self.assertIn("https://doi.org/10.1234/a", convert_records(records, "apa7"))
        self.assertEqual(parse_json_records(convert_records(records, "json"))[0]["id"], "a")

    def test_bibtex_key_and_unmatched_brace_are_not_silently_corrupted(self):
        original = parse_bibtex("@article{smith/2024,title={A},year={2024}}")
        rendered = convert_records(original, "bibtex")
        self.assertIn("@article{smith/2024,", rendered)
        self.assertEqual(parse_bibtex(rendered)[0]["key"], "smith/2024")
        unsafe = [record("x", title="A } broken title")]
        reparsed = parse_bibtex(convert_records(unsafe, "bibtex"))[0]
        self.assertEqual(reparsed["title"], r"A \} broken title")

    def test_json_shape_and_elements_fail_instead_of_dropping_data(self):
        with self.assertRaises(CitationError):
            parse_json_records('{"not_records":[{"title":"lost"}]}')
        with self.assertRaises(CitationError):
            parse_json_records('{"records":[{"title":"ok"},"bad",null]}')


class CommandAndPackageTests(unittest.TestCase):
    def test_embedded_numbered_bibliography_audit_and_apply(self):
        with tempfile.TemporaryDirectory(prefix="citation-embedded-numbered-") as tmp:
            root = Path(tmp)
            manuscript = root / "paper.md"
            manuscript.write_text("Claim [1].\n\n## References\n[1] Doe. One[J]. 2024.\n", encoding="utf-8")
            audit_path = root / "audit.json"
            audited = subprocess.run([sys.executable, str(SCRIPTS / "specialist.py"), "audit", "--manuscript", str(manuscript), "--output", str(audit_path)], capture_output=True, text=True)
            self.assertEqual(audited.returncode, 0, audited.stderr + audited.stdout)
            applied = subprocess.run([sys.executable, str(SCRIPTS / "specialist.py"), "apply", "--manuscript", str(manuscript), "--output-dir", str(root / "out")], capture_output=True, text=True)
            self.assertEqual(applied.returncode, 0, applied.stderr + applied.stdout)
            self.assertIn("[1] Doe. One[J]. 2024.", (root / "out" / "manuscript_revised.md").read_text(encoding="utf-8"))

    def test_reversed_numeric_range_is_rejected_without_rewrite(self):
        with tempfile.TemporaryDirectory(prefix="citation-reversed-range-") as tmp:
            root = Path(tmp)
            manuscript = root / "paper.md"
            library = root / "library.json"
            manuscript.write_text("Valid [1]. Invalid [3-1].\n", encoding="utf-8")
            records = [dict(record(f"n:{number}", original_number=number)) for number in (1, 2, 3)]
            library.write_text(json.dumps({"records": records}), encoding="utf-8")
            result = subprocess.run([sys.executable, str(SCRIPTS / "specialist.py"), "apply", "--manuscript", str(manuscript), "--library", str(library), "--output-dir", str(root / "out")], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse((root / "out" / "manuscript_revised.md").exists())
            self.assertIn("Reversed numeric citation range", result.stderr)

    def test_specialist_cli_success_and_failure_status(self):
        with tempfile.TemporaryDirectory(prefix="citation-cli-test-") as tmp:
            root = Path(tmp)
            manuscript = root / "paper.md"
            library = root / "library.json"
            manuscript.write_text("Claim [2]. Other [1].\n", encoding="utf-8")
            records = [dict(record("a", original_number=1, title="One")), dict(record("b", original_number=2, title="Two"))]
            library.write_text(json.dumps({"records": records}), encoding="utf-8")
            audit_path = root / "audit.json"
            audit = subprocess.run([sys.executable, str(SCRIPTS / "specialist.py"), "audit", "--manuscript", str(manuscript), "--library", str(library), "--output", str(audit_path)], capture_output=True, text=True)
            self.assertEqual(audit.returncode, 2, audit.stderr)
            applied = subprocess.run([sys.executable, str(SCRIPTS / "specialist.py"), "apply", "--manuscript", str(manuscript), "--library", str(library), "--output-dir", str(root / "out")], capture_output=True, text=True)
            self.assertEqual(applied.returncode, 0, applied.stderr + applied.stdout)
            self.assertIn("Claim [1]. Other [2].", (root / "out" / "manuscript_revised.md").read_text(encoding="utf-8"))

    def test_bibtex_apply_synchronizes_keys_and_reparses_emitted_library(self):
        with tempfile.TemporaryDirectory(prefix="citation-bibtex-test-") as tmp:
            root = Path(tmp)
            manuscript = root / "paper.tex"
            library = root / "library.bib"
            manuscript.write_text("Claim \\cite{primary2024,alias2024}. Other \\autocite{other2024}.\n", encoding="utf-8")
            library.write_text("@article{primary2024,title={Same},author={Doe, Jane},year={2024},doi={10.1234/same}}\n@article{alias2024,title={Same},author={Doe, Jane},year={2024},doi={10.1234/same}}\n@article{other2024,title={Other},author={Li, Wei},year={2023}}\n", encoding="utf-8")
            applied = subprocess.run([sys.executable, str(SCRIPTS / "specialist.py"), "apply", "--manuscript", str(manuscript), "--library", str(library), "--output-dir", str(root / "out")], capture_output=True, text=True)
            self.assertEqual(applied.returncode, 0, applied.stderr + applied.stdout)
            revised = (root / "out" / "manuscript_revised.tex").read_text(encoding="utf-8")
            self.assertIn("\\cite{primary2024}", revised)
            self.assertNotIn("alias2024", revised)
            emitted = parse_bibtex((root / "out" / "references_reconciled.bib").read_text(encoding="utf-8"))
            self.assertEqual({item["key"] for item in emitted}, {"primary2024", "other2024"})

    def test_embedded_tex_bibliography_apply_is_rejected_even_with_external_library(self):
        with tempfile.TemporaryDirectory(prefix="citation-tex-guard-test-") as tmp:
            root = Path(tmp)
            manuscript = root / "paper.tex"
            library = root / "library.json"
            manuscript.write_text("Claim [1].\n\\begin{thebibliography}{9}\n\\bibitem{x} Old.\n\\end{thebibliography}\n", encoding="utf-8")
            library.write_text(json.dumps({"records": [dict(record("a", original_number=1))]}), encoding="utf-8")
            result = subprocess.run([sys.executable, str(SCRIPTS / "specialist.py"), "apply", "--manuscript", str(manuscript), "--library", str(library), "--output-dir", str(root / "out")], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse((root / "out" / "manuscript_revised.tex").exists())

    def test_missing_reference_apply_fails_without_revised_manuscript(self):
        with tempfile.TemporaryDirectory(prefix="citation-failure-test-") as tmp:
            root = Path(tmp)
            manuscript = root / "paper.md"
            library = root / "library.json"
            manuscript.write_text("Missing [9].\n", encoding="utf-8")
            library.write_text(json.dumps({"records": [dict(record("a", original_number=1))]}), encoding="utf-8")
            result = subprocess.run([sys.executable, str(SCRIPTS / "specialist.py"), "apply", "--manuscript", str(manuscript), "--library", str(library), "--output-dir", str(root / "out")], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertFalse((root / "out" / "manuscript_revised.md").exists())

    def test_pipeline_synthetic_end_to_end(self):
        result = pipeline_selftest()
        self.assertEqual(result["selftest"], "passed")

    def test_documented_example_full_pipeline_success(self):
        with tempfile.TemporaryDirectory(prefix="citation-full-integration-") as tmp:
            root = Path(tmp)
            inp, work, out = root / "input", root / "work", root / "output"
            inp.mkdir()
            case = {"case_id": "SYNTHETIC-INTEGRATION", "output_contract": {"main_result": {"type": "string"}, "required": ["main_result"]}}
            (inp / "case.json").write_text(json.dumps(case), encoding="utf-8")
            (inp / "task.md").write_text("Synthetic full integration only", encoding="utf-8")
            for name in ("manuscript.md", "library.json"):
                (inp / name).write_text((ROOT / "examples" / name).read_text(encoding="utf-8"), encoding="utf-8")
            discover(inp, work, out)
            applied = subprocess.run([sys.executable, str(SCRIPTS / "specialist.py"), "apply", "--manuscript", str(inp / "manuscript.md"), "--library", str(inp / "library.json"), "--snapshot", str(ROOT / "examples" / "metadata_snapshot.json"), "--reviews", str(ROOT / "examples" / "reviews.json"), "--output-dir", str(out)], capture_output=True, text=True)
            self.assertEqual(applied.returncode, 0, applied.stderr + applied.stdout)
            blocks = json.loads((work / "source_blocks.json").read_text(encoding="utf-8"))
            anchor = next(block for block in blocks if block["source_id"] == "manuscript.md" and "方法 A" in block["text"])
            artifacts = {
                "manuscript_revised.md": (out / "manuscript_revised.md").read_text(encoding="utf-8"),
                "references_reconciled.json": json.loads((out / "references_reconciled.json").read_text(encoding="utf-8")),
                "citation_audit.json": json.loads((out / "citation_audit.json").read_text(encoding="utf-8")),
                "duplicate_candidates.json": json.loads((out / "duplicate_candidates.json").read_text(encoding="utf-8")),
                "evidence_registry.json": json.loads((ROOT / "examples" / "evidence_registry.json").read_text(encoding="utf-8")),
                "change_diff.md": "# Change diff\n\nSynthetic example integration change.\n",
            }
            draft = {
                "case_id": case["case_id"], "status": "success", "output_contract": case["output_contract"], "main_result": "Synthetic integration complete",
                "sources": [{"source_id": anchor["source_id"], "paragraph_id": anchor["paragraph_id"], "location": "manuscript.md"}], "uncertainty": [],
                "change_records": [{"action": "inspect, apply, and independently revalidate synthetic example", "result": "success"}],
                "items": [{"claim": "The synthetic manuscript contains three citation statements.", "source_id": anchor["source_id"], "paragraph_id": anchor["paragraph_id"], "location": "manuscript.md", "quote": anchor["text"], "status": "reported"}],
                "artifacts": artifacts,
            }
            draft_path = work / "draft.json"
            jdump(draft_path, draft)
            outcome = finalize(draft_path, work, out)
            self.assertTrue(outcome["passed"], outcome)
            result = json.loads((out / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["status"], "success")
            self.assertEqual(len(result["validation"]["checks"]), result["validation"]["check_count"])

    def make_pipeline_draft(self, root: Path):
        inp, work, out = root / "input", root / "work", root / "output"
        inp.mkdir()
        case = {"case_id": "SYNTHETIC-NEGATIVE", "output_contract": {"main_result": {"type": "string"}}}
        (inp / "case.json").write_text(json.dumps(case), encoding="utf-8")
        (inp / "task.md").write_text("Synthetic only", encoding="utf-8")
        (inp / "sample.md").write_text("Synthetic evidence sentence.\n", encoding="utf-8")
        discover(inp, work, out)
        final_record = record("a", original_number=1)
        revised_text = "Synthetic claim [1].\n\n## References\n[1] Doe, Jane. A Study[J]. 2024.\n"
        audit = build_audit(revised_text, [final_record])
        audit["citation_occurrences"][0].update({"support_status": "supported", "evidence_quote": "q", "evidence_location": "p1", "source_id": "s", "rationale": "r"})
        audit["metadata_verification"] = [{"record_id": "a", "status": "match", "source_id": "s", "retrieved_at": "t", "field_deltas": [], "uncompared_fields": []}]
        draft = {
            "case_id": "SYNTHETIC-NEGATIVE", "status": "success", "output_contract": case["output_contract"], "main_result": "result",
            "sources": [{"source_id": "sample.md", "paragraph_id": "page0001-p0001", "location": "1"}], "uncertainty": [],
            "change_records": [{"action": "synthetic test", "result": "success"}],
            "items": [{"claim": "c", "source_id": "sample.md", "paragraph_id": "page0001-p0001", "location": "1", "quote": "Synthetic evidence sentence.", "status": "reported"}],
            "artifacts": {"manuscript_revised.md": revised_text, "references_reconciled.json": {"records": [final_record]}, "citation_audit.json": audit, "duplicate_candidates.json": [], "evidence_registry.json": {"sources": [{"source_id": "s", "retrieved_at": "2024-01-01T00:00:00Z", "independent": True, "raw": "q", "metadata": dict(final_record)}]}, "change_diff.md": "# Change diff\n\nSynthetic test change.\n"},
        }
        return work, out, draft

    def test_pipeline_rejects_empty_outputs_contract_replacement_and_false_evidence(self):
        with tempfile.TemporaryDirectory(prefix="citation-pipeline-negative-") as tmp:
            work, out, draft = self.make_pipeline_draft(Path(tmp))
            draft.pop("main_result")
            draft["output_contract"] = {"replaced": True}
            draft["sources"] = []
            draft["artifacts"]["manuscript_revised.md"] = ""
            draft["artifacts"]["citation_audit.json"]["citation_occurrences"] = [{"occurrence_id": "cite-0001"}]
            draft["artifacts"]["citation_audit.json"]["metadata_verification"] = [{"record_id": "a", "status": "match"}, {"record_id": "a", "status": "match"}]
            draft_path = work / "draft.json"
            jdump(draft_path, draft)
            report = validate(draft_path, work, out)
            self.assertFalse(report["passed"])
            failed = {check["name"] for check in report["checks"] if not check["pass"]}
            self.assertIn("output_contract_field:main_result", failed)
            self.assertIn("output_contract_unchanged", failed)
            self.assertIn("manuscript_nonempty", failed)
            self.assertIn("citation[0].evidence_quote", failed)
            self.assertIn("metadata_unique_ids", failed)

    def test_pipeline_recomputes_structural_errors_instead_of_trusting_passed(self):
        with tempfile.TemporaryDirectory(prefix="citation-pipeline-structural-") as tmp:
            work, out, draft = self.make_pipeline_draft(Path(tmp))
            draft["artifacts"]["citation_audit.json"]["issues"] = [{"severity": "error", "code": "missing_list_number"}]
            draft_path = work / "draft.json"
            jdump(draft_path, draft)
            report = validate(draft_path, work, out)
            self.assertFalse(report["passed"])
            self.assertIn("domain_audit_passed", {check["name"] for check in report["checks"] if not check["pass"]})

    def test_pipeline_rejects_audit_that_does_not_match_delivered_files(self):
        with tempfile.TemporaryDirectory(prefix="citation-pipeline-recompute-") as tmp:
            work, out, draft = self.make_pipeline_draft(Path(tmp))
            draft["artifacts"]["manuscript_revised.md"] = "Missing [999] has no reference.\n"
            draft["artifacts"]["references_reconciled.json"]["records"] = []
            draft["artifacts"]["duplicate_candidates.json"] = ["not candidates"]
            draft_path = work / "draft.json"
            jdump(draft_path, draft)
            report = validate(draft_path, work, out)
            self.assertFalse(report["passed"])
            failed = {check["name"] for check in report["checks"] if not check["pass"]}
            self.assertIn("audit_records_match_artifact", failed)
            self.assertIn("delivered_audit_recomputed", failed)
            self.assertIn("duplicate_candidates_valid", failed)

    def test_pipeline_ignores_tampered_case_and_evidence_snapshots(self):
        with tempfile.TemporaryDirectory(prefix="citation-pipeline-original-input-") as tmp:
            work, out, draft = self.make_pipeline_draft(Path(tmp))
            jdump(work / "case_snapshot.json", {"case_id": "attacker", "output_contract": {}})
            blocks = json.loads((work / "source_blocks.json").read_text(encoding="utf-8"))
            blocks[0]["text"] = "Fabricated evidence not present in input."
            jdump(work / "source_blocks.json", blocks)
            draft["items"][0]["quote"] = "Fabricated evidence not present in input."
            draft.pop("main_result")
            draft_path = work / "draft.json"
            jdump(draft_path, draft)
            report = validate(draft_path, work, out)
            self.assertFalse(report["passed"])
            failed = {check["name"] for check in report["checks"] if not check["pass"]}
            self.assertIn("output_contract_field:main_result", failed)
            self.assertIn("item[0].quote_in_original_input", failed)

    def test_pipeline_binds_quote_to_original_paragraph_not_only_file(self):
        with tempfile.TemporaryDirectory(prefix="citation-pipeline-paragraph-anchor-") as tmp:
            root = Path(tmp)
            work, out, draft = self.make_pipeline_draft(root)
            (root / "input" / "sample.md").write_text("First original paragraph.\n\nSecond original paragraph.\n", encoding="utf-8")
            discover(root / "input", work, out)
            draft["items"][0]["quote"] = "Second original paragraph."
            draft_path = work / "draft.json"
            jdump(draft_path, draft)
            report = validate(draft_path, work, out)
            self.assertFalse(report["passed"])
            checks = {check["name"]: check["pass"] for check in report["checks"]}
            self.assertFalse(checks["item[0].quote_at_anchor"])
            self.assertTrue(checks["item[0].quote_in_original_input"])

    def test_pipeline_enforces_contract_value_types_and_nonempty_strings(self):
        for bad_value in (None, "", ["not", "a", "string"]):
            with self.subTest(value=bad_value), tempfile.TemporaryDirectory(prefix="citation-pipeline-schema-") as tmp:
                work, out, draft = self.make_pipeline_draft(Path(tmp))
                draft["main_result"] = bad_value
                draft_path = work / "draft.json"
                jdump(draft_path, draft)
                report = validate(draft_path, work, out)
                self.assertFalse(report["passed"])
                self.assertIn("output_contract_type:main_result", {check["name"] for check in report["checks"] if not check["pass"]})

    def test_finalize_rejects_hardlinked_artifact(self):
        with tempfile.TemporaryDirectory(prefix="citation-pipeline-hardlink-") as tmp:
            root = Path(tmp)
            work, out, draft = self.make_pipeline_draft(root)
            outside = root / "outside.txt"
            outside.write_text("original", encoding="utf-8")
            linked = out / "linked.txt"
            try:
                linked.hardlink_to(outside)
            except OSError as exc:
                self.skipTest(f"Hardlinks unavailable: {exc}")
            draft["artifacts"]["linked.txt"] = "replacement"
            draft_path = work / "draft.json"
            jdump(draft_path, draft)
            with self.assertRaises(ValueError):
                finalize(draft_path, work, out)
            self.assertEqual(outside.read_text(encoding="utf-8"), "original")

    def test_finalize_rejects_hardlinked_result_json(self):
        with tempfile.TemporaryDirectory(prefix="citation-pipeline-result-hardlink-") as tmp:
            root = Path(tmp)
            work, out, draft = self.make_pipeline_draft(root)
            outside = root / "outside-result.txt"
            outside.write_text("ORIGINAL-OUTSIDE-DATA", encoding="utf-8")
            result_path = out / "result.json"
            result_path.unlink()
            try:
                result_path.hardlink_to(outside)
            except OSError as exc:
                self.skipTest(f"Hardlinks unavailable: {exc}")
            draft_path = work / "draft.json"
            jdump(draft_path, draft)
            with self.assertRaises(ValueError):
                finalize(draft_path, work, out)
            self.assertEqual(outside.read_text(encoding="utf-8"), "ORIGINAL-OUTSIDE-DATA")

    def test_preflight_rejects_ris_and_runtime_directories(self):
        with tempfile.TemporaryDirectory(prefix="citation-preflight-test-") as tmp:
            root = Path(tmp)
            root.joinpath("SKILL.md").write_text("---\nname: synthetic-skill\ndescription: Synthetic citation validation skill for regression testing only.\n---\n", encoding="utf-8")
            root.joinpath("outputs").mkdir()
            root.joinpath("outputs", "library.ris").write_text("TY  - JOUR\nER  -\n", encoding="utf-8")
            report = preflight(root)
            self.assertFalse(report["passed"])
            self.assertTrue(any("Unsupported Skill resource" in error for error in report["errors"]))
            self.assertTrue(any("Runtime/cache directory" in error for error in report["errors"]))

    def test_preflight_rejects_empty_runtime_and_cache_directories(self):
        for name in ("results", "Outputs", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".cache"):
            with self.subTest(name=name), tempfile.TemporaryDirectory(prefix="citation-preflight-empty-dir-") as tmp:
                root = Path(tmp)
                root.joinpath("SKILL.md").write_text("---\nname: synthetic-skill\ndescription: Synthetic citation validation skill for regression testing only.\n---\n", encoding="utf-8")
                root.joinpath(name).mkdir()
                self.assertFalse(preflight(root)["passed"])

    def test_current_package_passes_local_preflight(self):
        report = preflight(ROOT)
        self.assertTrue(report["passed"], report["errors"])
        self.assertLessEqual(report["file_count"], 50)
        self.assertLessEqual(report["total_bytes"], 2 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main(verbosity=2)
