#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Synthetic acceptance tests for the decision-driven v2 workflow."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
from citation_core import CitationError, build_audit, convert_records, duplicate_candidates, make_record, merge_exact_records, revise_numeric
from metadata import fetch_metadata, parse_crossref_message
from workflow import apply_citation_edits, apply_metadata_corrections, complete, discover_inputs, load_library_set, prepare, registry_map, support_reviews_for_final


def record(record_id: str, number: int | None = None, **overrides):
    value = {
        "id": record_id, "entry_type": "article", "title": f"Study {record_id.upper()}",
        "authors": ["Example, Alice"], "year": "2024", "venue": "Synthetic Journal",
        "doi": f"10.0000/{record_id}", "original_number": number,
    }
    value.update(overrides)
    return value


def registry_for(records):
    sources = []
    for item in records:
        source_id = f"source-{item['id']}"
        metadata = {key: value for key, value in item.items() if key not in {"original_number", "source_record_ids", "raw", "preserve_raw", "title_is_raw", "source_file"}}
        metadata.update({"id": f"metadata-{item['id']}", "source_id": source_id, "retrieved_at": "2024-01-01T00:00:00Z"})
        sources.append({"source_id": source_id, "retrieved_at": "2024-01-01T00:00:00Z", "independent": True, "text": f"Evidence {item['id']}", "metadata": metadata})
    return {"sources": sources}


class WorkflowAcceptanceTests(unittest.TestCase):
    def make_case(self, root: Path, manuscript: str, records, chapters=None):
        inp, work, out = root / "input", root / "work", root / "output"
        inp.mkdir()
        case = {"case_id": "SYNTHETIC-V2-TEST", "output_contract": {"main_result": {"type": "string", "minLength": 1}, "required": ["main_result"]}}
        (inp / "case.json").write_text(json.dumps(case), encoding="utf-8")
        (inp / "task.md").write_text("Synthetic acceptance test only.", encoding="utf-8")
        manuscript_paths = []
        if chapters:
            for index, text in enumerate(chapters, 1):
                path = inp / f"chapter-{index}.md"
                path.write_text(text, encoding="utf-8")
                manuscript_paths.append(path)
        else:
            path = inp / "manuscript.md"
            path.write_text(manuscript, encoding="utf-8")
            manuscript_paths.append(path)
        library_path = None
        if records is not None:
            library_path = inp / "library.json"
            library_path.write_text(json.dumps({"records": records}), encoding="utf-8")
        evidence_path = inp / "evidence.json"
        evidence_path.write_text(json.dumps(registry_for(records or [])), encoding="utf-8")
        args = argparse.Namespace(
            input=str(inp), work=str(work), output=str(out), manuscript=[str(path) for path in manuscript_paths],
            library=[str(library_path)] if library_path else None, snapshot=None, evidence=str(evidence_path), online=False,
            timeout=1.0, style="numeric", target_format=None,
        )
        prepared = prepare(args)
        self.assertEqual(prepared["status"], "ready_for_decisions")
        decisions = json.loads((work / "decisions.template.json").read_text(encoding="utf-8"))
        initial = json.loads((work / "citation_audit.initial.json").read_text(encoding="utf-8"))
        occurrence_by_id = {item["occurrence_id"]: item for item in initial["citation_occurrences"]}
        for review in decisions["reviews"]:
            occurrence = occurrence_by_id[review["occurrence_id"]]
            source_record = occurrence["record_ids"][0]
            review.update({"support_status": "supported", "source_id": f"source-{source_record}", "evidence_quote": f"Evidence {source_record}", "evidence_location": "synthetic source sentence 1", "rationale": "Direct synthetic support."})
        for decision in decisions["duplicate_decisions"]:
            candidate = next(item for item in initial["duplicate_candidates"] if item["candidate_id"] == decision["candidate_id"])
            if candidate["auto_merge_eligible"]:
                decision.update({"decision": "approve_merge", "rationale": "Exact synthetic identity match."})
        return inp, work, out, decisions, initial

    def finish(self, work: Path, out: Path, decisions):
        path = work / "decisions.completed.json"
        path.write_text(json.dumps(decisions), encoding="utf-8")
        return complete(argparse.Namespace(work=str(work), output=str(out), decisions=str(path)))

    def test_two_step_full_workflow_success_and_artifacts(self):
        with tempfile.TemporaryDirectory(prefix="citation-v2-full-") as tmp:
            manuscript = "Method A works[1]. Method B works[2]. Duplicate B[3].\n"
            records = [record("a", 1), record("b1", 2), record("b2", 3, title="Study B1", doi="10.0000/b1")]
            _, work, out, decisions, _ = self.make_case(Path(tmp), manuscript, records)
            outcome = self.finish(work, out, decisions)
            self.assertTrue(outcome["validation_passed"], outcome)
            self.assertEqual(outcome["status"], "success")
            self.assertEqual(outcome["records_after"], 2)
            for name in ("manuscript_revised.md", "references_reconciled.bib", "references_csl.json", "evidence_registry.json", "change_diff.md", "result.json", "validation_report.json"):
                self.assertTrue((out / name).is_file(), name)

    def test_insert_move_and_first_appearance_renumber(self):
        with tempfile.TemporaryDirectory(prefix="citation-v2-placement-") as tmp:
            manuscript = "General statement[1]. Alpha improves accuracy. Beta requires calibration. Gamma uses alpha[2].\n"
            records = [record("a", 2), record("b", 1)]
            _, work, out, decisions, _ = self.make_case(Path(tmp), manuscript, records)
            decisions["citation_edits"] = [
                {"edit_id": "move-b", "action": "move", "source_anchor": "General statement[1].", "target_anchor": "Beta requires calibration.", "rationale": "Move the marker to the claim it actually supports.", "support": {"support_status": "supported", "source_id": "source-b", "evidence_quote": "Evidence b", "evidence_location": "sentence 1", "rationale": "Direct synthetic support."}},
                {"edit_id": "insert-a", "action": "insert", "target_anchor": "Alpha improves accuracy.", "record_ids": ["a"], "rationale": "This claim needs its own source.", "support": {"support_status": "supported", "source_id": "source-a", "evidence_quote": "Evidence a", "evidence_location": "sentence 1", "rationale": "Direct synthetic support."}},
            ]
            outcome = self.finish(work, out, decisions)
            self.assertTrue(outcome["validation_passed"], outcome)
            revised = (out / "manuscript_revised.md").read_text(encoding="utf-8")
            self.assertIn("General statement.", revised)
            self.assertIn("Alpha improves accuracy[1].", revised)
            self.assertIn("Beta requires calibration[2].", revised)
            self.assertIn("Gamma uses alpha[1].", revised)
            audit = json.loads((out / "citation_audit.json").read_text(encoding="utf-8"))
            self.assertEqual(len(audit["unresolved_support_occurrences"]), 0)

    def test_ambiguous_citation_anchor_fails(self):
        records = [record("a", 1)]
        with self.assertRaisesRegex(CitationError, "exactly once"):
            apply_citation_edits("Repeated claim. Repeated claim.", records, [{"action": "insert", "target_anchor": "Repeated claim.", "record_ids": ["a"], "rationale": "Ambiguous synthetic test."}], "numeric")

    def test_unregistered_or_inexact_support_quote_prevents_success(self):
        with tempfile.TemporaryDirectory(prefix="citation-v2-quote-") as tmp:
            _, work, out, decisions, _ = self.make_case(Path(tmp), "Claim A[1].\n", [record("a", 1)])
            decisions["reviews"][0]["evidence_quote"] = "A sentence absent from the registered source"
            outcome = self.finish(work, out, decisions)
            self.assertFalse(outcome["validation_passed"])
            self.assertEqual(json.loads((out / "result.json").read_text(encoding="utf-8"))["status"], "partial")
            report = json.loads((out / "validation_report.json").read_text(encoding="utf-8"))
            failed = {item["name"] for item in report["checks"] if not item["pass"]}
            self.assertIn("support[cite-0001].quote_in_source", failed)

    def test_unreviewed_support_remains_partial(self):
        with tempfile.TemporaryDirectory(prefix="citation-v2-partial-") as tmp:
            _, work, out, decisions, _ = self.make_case(Path(tmp), "Claim A[1].\n", [record("a", 1)])
            decisions["reviews"] = []
            outcome = self.finish(work, out, decisions)
            self.assertEqual(outcome["status"], "partial")
            self.assertFalse(outcome["validation_passed"])
            self.assertIn("Unverified claim-support occurrences", outcome["uncertainty"][0])

    def test_approved_preprint_merge_and_rejected_exact_pair(self):
        preprint = record("pre", arxiv="2401.00001", doi="")
        published = record("pub", arxiv="", doi="10.1000/published", title=preprint["title"], year="2025")
        candidates = duplicate_candidates([preprint, published])
        pair = frozenset(("pre", "pub"))
        merged, _, log = merge_exact_records([preprint, published], candidates, approved_pairs={pair})
        self.assertEqual(len(merged), 1)
        self.assertTrue(log[0]["evidence_approved_candidate_ids"])
        left = record("left", doi="10.1000/left")
        right = record("right", doi="10.1000/right", title=left["title"])
        candidates = duplicate_candidates([left, right])
        merged, _, _ = merge_exact_records([left, right], candidates, rejected_pairs={frozenset(("left", "right"))})
        self.assertEqual(len(merged), 2)

    def test_metadata_correction_must_match_registered_record(self):
        original = record("a", 1, year="2024")
        registry = registry_for([record("a", 1, year="2025")])
        sources = registry_map(registry)
        correction = {"record_id": "a", "source_id": "source-a", "fields": {"year": "2025"}, "evidence_quote": "Evidence a", "evidence_location": "metadata", "rationale": "Independent synthetic year correction."}
        log = apply_metadata_corrections([dict(original)], [correction], {}, sources)
        self.assertEqual(log[0]["after"]["year"], "2025")
        correction["fields"] = {"year": "2026"}
        with self.assertRaisesRegex(CitationError, "not supported"):
            apply_metadata_corrections([dict(original)], [correction], {}, sources)

    def test_csl_json_preserves_standard_fields(self):
        value = json.loads(convert_records([record("a", 1, volume="7", issue="2", pages="10-20")], "csljson"))
        self.assertEqual(value[0]["type"], "article-journal")
        self.assertEqual(value[0]["container-title"], "Synthetic Journal")
        self.assertEqual(value[0]["volume"], "7")
        self.assertEqual(value[0]["issued"]["date-parts"], [[2024]])
        self.assertEqual(value[0]["author"][0]["family"], "Example")

    def test_multichapter_global_numbering_and_editable_chapters(self):
        with tempfile.TemporaryDirectory(prefix="citation-v2-chapters-") as tmp:
            records = [record("a", 2), record("b", 1)]
            chapters = ["First chapter cites B[1].\n", "Second chapter cites A[2].\n\n## References\n[1] Example, Alice. Study B[J]. 2024.\n[2] Example, Alice. Study A[J]. 2024.\n"]
            _, work, out, decisions, _ = self.make_case(Path(tmp), "", records, chapters=chapters)
            outcome = self.finish(work, out, decisions)
            self.assertTrue(outcome["validation_passed"], outcome)
            self.assertIn("cites B[1]", (out / "chapters" / "01-chapter-1.md").read_text(encoding="utf-8"))
            self.assertIn("cites A[2]", (out / "chapters" / "02-chapter-2.md").read_text(encoding="utf-8"))
            delivered = json.loads((out / "result.json").read_text(encoding="utf-8"))["artifacts"]
            self.assertIn("chapters/01-chapter-1.md", delivered)
            self.assertIn("chapters/02-chapter-2.md", delivered)

    def test_offline_metadata_is_explicitly_unverified(self):
        with tempfile.TemporaryDirectory(prefix="citation-v2-offline-") as tmp:
            root = Path(tmp)
            library = root / "library.json"
            library.write_text(json.dumps({"records": [record("a", 1)]}), encoding="utf-8")
            summary, code = fetch_metadata(library, root / "work", allow_network=False)
            self.assertEqual(code, 2)
            self.assertEqual(summary["retrieved_records"], 0)
            snapshot = json.loads((root / "work" / "metadata_snapshot.json").read_text(encoding="utf-8"))
            self.assertEqual(snapshot["verification"][0]["status"], "unverified")

    def test_numbered_reference_headings_also_fail_closed(self):
        records = [record("a", 1), record("b", 2)]
        text = "Chapter one[1].\n\n1. References\n[1] Example, Alice. Study A[J]. 2024.\n\nChapter two[2].\n\n2. References\n[2] Example, Bob. Study B[J]. 2024.\n"
        with self.assertRaisesRegex(CitationError, "Multiple reference sections"):
            revise_numeric(text, records)

    def test_embedded_tex_bibliography_cannot_report_false_success(self):
        with tempfile.TemporaryDirectory(prefix="citation-v2-tex-gate-") as tmp:
            manuscript = "Claim \\cite{a}.\n\n\\begin{thebibliography}{9}\n\\bibitem{a} Example, Alice. Study A. 2024.\n\\end{thebibliography}\n"
            _, work, out, decisions, _ = self.make_case(Path(tmp), manuscript, [record("a", None, key="a")])
            with self.assertRaisesRegex(CitationError, "Embedded thebibliography"):
                self.finish(work, out, decisions)
            self.assertEqual(json.loads((out / "result.json").read_text(encoding="utf-8"))["status"], "blocked")

    def test_same_sentence_reviews_follow_record_identity(self):
        records = [record("a", 1), record("b", 2)]
        audit = build_audit("A works[1] and B works[2].", records)
        decisions = {"reviews": [
            {"occurrence_id": "cite-0001", "support_status": "supported", "source_id": "source-a", "evidence_quote": "Evidence a", "evidence_location": "1", "rationale": "review a"},
            {"occurrence_id": "cite-0002", "support_status": "supported", "source_id": "source-b", "evidence_quote": "Evidence b", "evidence_location": "1", "rationale": "review b"},
        ]}
        reviews = support_reviews_for_final(audit, audit, decisions, [], {"a": "a", "b": "b"})
        self.assertEqual([item["source_id"] for item in reviews], ["source-a", "source-b"])

    def test_metadata_correction_updates_manuscript_bibliography(self):
        with tempfile.TemporaryDirectory(prefix="citation-v2-metadata-render-") as tmp:
            manuscript = "Claim A[1].\n\n## References\n[1] Example, Alice. Study A[J]. Synthetic Journal, 2024.\n"
            _, work, out, decisions, _ = self.make_case(Path(tmp), manuscript, [record("a", 1, year="2024")])
            registry_path = work / "evidence_registry.json"
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
            registry["sources"][0]["metadata"]["year"] = "2025"
            registry_path.write_text(json.dumps(registry), encoding="utf-8")
            decisions["metadata_corrections"] = [{"record_id": "a", "source_id": "source-a", "fields": {"year": "2025"}, "evidence_quote": "Evidence a", "evidence_location": "metadata", "rationale": "Correct the synthetic publication year."}]
            outcome = self.finish(work, out, decisions)
            self.assertTrue(outcome["validation_passed"], outcome)
            revised = (out / "manuscript_revised.md").read_text(encoding="utf-8")
            self.assertIn("2025", revised)
            self.assertNotIn("Synthetic Journal, 2024", revised)

    def test_multiple_reference_sections_fail_without_content_loss(self):
        records = [record("a", 1), record("b", 2)]
        text = "Chapter one[1].\n\n## References\n[1] Example, Alice. Study A[J]. 2024.\n\nChapter two[2].\n\n## References\n[2] Example, Alice. Study B[J]. 2024.\n"
        with self.assertRaisesRegex(CitationError, "Multiple reference sections"):
            revise_numeric(text, records)

    def test_auto_discovery_includes_chapters_and_excludes_snapshots(self):
        with tempfile.TemporaryDirectory(prefix="citation-v2-discovery-") as tmp:
            root = Path(tmp)
            (root / "manuscript.md").write_text("Main[1].", encoding="utf-8")
            (root / "chapter-1.md").write_text("First[1].", encoding="utf-8")
            (root / "chapter-2.md").write_text("Second[2].", encoding="utf-8")
            (root / "library.json").write_text(json.dumps({"records": [record("a", 1)]}), encoding="utf-8")
            (root / "metadata_snapshot.json").write_text(json.dumps({"records": [record("a")]}), encoding="utf-8")
            manuscripts, libraries = discover_inputs(root, None, None)
            self.assertEqual([path.name for path in manuscripts], ["manuscript.md", "chapter-1.md", "chapter-2.md"])
            self.assertEqual([path.name for path in libraries], ["library.json"])

    def test_rejected_pair_cannot_rejoin_transitively(self):
        records = [record("a", title="Same", doi="10.0000/same"), record("b", title="Same", doi="10.0000/same"), record("c", title="Same", doi="10.0000/same")]
        candidates = duplicate_candidates(records)
        merged, id_map, _ = merge_exact_records(records, candidates, rejected_pairs={frozenset(("a", "b"))})
        self.assertEqual(len(merged), 2)
        self.assertNotEqual(id_map["a"], id_map["b"])

    def test_csl_json_book_roles_and_nonnumeric_date(self):
        book = record("book", entry_type="book", year="in press", isbn="978123", edition="2", address="London", editors=["Editor, Erin"], translators=["Translator, Tom"])
        value = json.loads(convert_records([book], "csljson"))[0]
        self.assertEqual(value["issued"], {"raw": "in press"})
        self.assertEqual(value["ISBN"], "978123")
        self.assertEqual(value["edition"], "2")
        self.assertEqual(value["publisher-place"], "London")
        self.assertEqual(value["editor"][0]["family"], "Editor")
        self.assertEqual(value["translator"][0]["family"], "Translator")

    def test_idless_multiple_json_libraries_get_scoped_ids(self):
        with tempfile.TemporaryDirectory(prefix="citation-v2-libraries-") as tmp:
            root = Path(tmp)
            paths = []
            for index, title in enumerate(("First", "Second"), 1):
                path = root / f"library-{index}.json"
                path.write_text(json.dumps({"records": [{"title": title, "authors": ["Example, Alice"], "year": "2024"}]}), encoding="utf-8")
                paths.append(path)
            records = load_library_set(paths)
            self.assertEqual(len({item["id"] for item in records}), 2)
            self.assertTrue(all(item["id"].startswith("lib") for item in records))

    def test_remove_citation_repairs_spacing(self):
        revised, _ = apply_citation_edits("Claim [1]. Other claim.", [record("a", 1)], [{"action": "remove", "source_anchor": "Claim [1].", "rationale": "Unsupported synthetic claim."}], "numeric")
        self.assertTrue(revised.startswith("Claim. Other claim."), revised)

    def test_late_rerun_failure_invalidates_previous_success(self):
        with tempfile.TemporaryDirectory(prefix="citation-v2-stale-") as tmp:
            _, work, out, decisions, _ = self.make_case(Path(tmp), "Claim A[1].\n", [record("a", 1)])
            self.assertTrue(self.finish(work, out, decisions)["validation_passed"])
            context_path = work / "run_context.json"
            context = json.loads(context_path.read_text(encoding="utf-8"))
            context["target_format"] = "invalid-late-export"
            context_path.write_text(json.dumps(context), encoding="utf-8")
            with self.assertRaises(KeyError):
                self.finish(work, out, decisions)
            self.assertEqual(json.loads((out / "result.json").read_text(encoding="utf-8"))["status"], "blocked")

    def test_pending_exact_duplicate_is_not_merged_or_called_success(self):
        with tempfile.TemporaryDirectory(prefix="citation-v2-pending-") as tmp:
            manuscript = "Method A works[1]. Method B works[2]. Duplicate B[3].\n"
            records = [record("a", 1), record("b1", 2), record("b2", 3, title="Study B1", doi="10.0000/b1")]
            _, work, out, decisions, _ = self.make_case(Path(tmp), manuscript, records)
            decisions["duplicate_decisions"][0]["decision"] = "pending"
            outcome = self.finish(work, out, decisions)
            self.assertEqual(outcome["status"], "partial")
            self.assertEqual(outcome["records_after"], 3)
            self.assertTrue(any("awaiting evidence decision" in item for item in outcome["uncertainty"]))

    def test_ambiguous_author_year_cannot_report_success(self):
        with tempfile.TemporaryDirectory(prefix="citation-v2-ambiguous-year-") as tmp:
            records = [record("a", None, authors=["Smith, Ann"], title="First"), record("b", None, authors=["Smith, Bob"], title="Second", doi="10.0000/b")]
            _, work, out, decisions, _ = self.make_case(Path(tmp), "Prior result (Smith, 2024).\n", records)
            outcome = self.finish(work, out, decisions)
            self.assertEqual(outcome["status"], "partial")
            self.assertFalse(outcome["validation_passed"])
            report = json.loads((out / "validation_report.json").read_text(encoding="utf-8"))
            failed = {item["name"] for item in report["checks"] if not item["pass"]}
            self.assertIn("citation_identity_unique", failed)

    def test_crossref_parser_preserves_ordered_authors(self):
        message = {"DOI": "10.0000/a", "type": "journal-article", "title": ["Study A"], "author": [{"family": "First", "given": "A"}, {"family": "Second", "given": "B"}], "issued": {"date-parts": [[2024]]}, "container-title": ["Synthetic Journal"]}
        parsed = parse_crossref_message(message, "10.0000/a", "https://api.crossref.invalid/works/a", "2024-01-01T00:00:00Z")
        self.assertEqual(parsed["authors"], ["First, A", "Second, B"])
        self.assertEqual(parsed["source_id"], "crossref:10.0000/a")


if __name__ == "__main__":
    unittest.main(verbosity=2)
