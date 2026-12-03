#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reference/citation specialist CLI.

Commands:
  audit    Parse manuscript/library, check consistency, and emit review queues.
  convert  Convert BibTeX, RIS, JSON, or numbered references without network use.
  apply    Merge only exact safe duplicates and synchronize numeric/BibTeX citations.
  selftest Run synthetic unit-level smoke checks; no official case data are used.
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from citation_core import (
    CitationError, apply_support_reviews, build_audit, compare_metadata, convert_records,
    duplicate_candidates, load_library, merge_exact_records, parse_bibitems, parse_bibtex, parse_json_records, parse_ris,
    read_utf8, replace_cite_keys, revise_numeric, split_reference_section,
)


def dump(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_records(paths: list[str] | None, manuscript: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if paths:
        for value in paths:
            records.extend(load_library(Path(value)))
    else:
        _, _, reference_text = split_reference_section(manuscript)
        if not reference_text.strip():
            raise CitationError("No --library supplied and the manuscript has no detectable reference section")
        if "\\bibitem" in reference_text:
            records = parse_bibitems(reference_text, "embedded-thebibliography")
        else:
            stripped = reference_text.lstrip()
            looks_like_json = stripped.startswith("{") or re.match(r"^\[\s*\{", stripped)
            records = parse_json_records(reference_text) if looks_like_json else None
            if records is None:
                from citation_core import parse_numbered_references
                records = parse_numbered_references(reference_text, "embedded-reference-section")
    return records


def load_reviews(path: str | None) -> list[dict[str, Any]]:
    if not path:
        return []
    data = json.loads(read_utf8(Path(path)))
    if isinstance(data, dict):
        data = data.get("reviews", [])
    if not isinstance(data, list):
        raise CitationError("Review file must contain a list or an object with a reviews list")
    return data


def load_snapshot(path: str | None) -> list[dict[str, Any]]:
    if not path:
        return []
    return parse_json_records(read_utf8(Path(path)), path)


def command_audit(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    manuscript = read_utf8(Path(args.manuscript))
    records = load_records(args.library, manuscript)
    audit = build_audit(manuscript, records, args.manuscript)
    snapshot = load_snapshot(args.snapshot)
    if snapshot:
        audit["metadata_verification"] = compare_metadata(records, snapshot)
        audit["metadata_snapshot_note"] = "Comparisons use only the supplied independent snapshot; absence is unverified, not fabricated."
    reviews = load_reviews(args.reviews)
    if reviews:
        audit = apply_support_reviews(audit, reviews)
    else:
        audit["support_review_complete"] = False
    unresolved = [item["occurrence_id"] for item in audit["citation_occurrences"] if item.get("support_status") not in {"supported", "partially_supported", "unsupported"}]
    audit["unresolved_support_occurrences"] = unresolved
    if args.require_resolved and unresolved:
        audit["passed"] = False
        audit["issues"].append({"code": "unresolved_claim_support", "severity": "error", "message": "Claim-support reviews remain unverified.", "occurrence_ids": unresolved})
        audit["summary"]["errors"] += 1
    dump(Path(args.output), audit)
    return {"output": args.output, "passed": audit["passed"], "summary": audit["summary"], "unresolved_support": len(unresolved)}, 0 if audit["passed"] else 2


def command_convert(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    records = load_library(Path(args.input))
    output = convert_records(records, args.to)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(output, encoding="utf-8")
    return {"input": args.input, "output": args.output, "records": len(records), "format": args.to}, 0


def command_apply(args: argparse.Namespace) -> tuple[dict[str, Any], int]:
    manuscript_path = Path(args.manuscript)
    manuscript = read_utf8(manuscript_path)
    records = load_records(args.library, manuscript)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    if "\\begin{thebibliography}" in manuscript:
        initial = build_audit(manuscript, records, str(manuscript_path))
        dump(output_dir / "citation_audit.json", initial)
        dump(output_dir / "duplicate_candidates.json", initial["duplicate_candidates"])
        return {"passed": False, "reason": "Embedded thebibliography is audit-only; extract it to BibTeX or edit with a TeX-aware workflow before apply."}, 2
    initial_audit = build_audit(manuscript, records, str(manuscript_path))
    structural_errors = [item for item in initial_audit["issues"] if item["severity"] == "error" and item["code"] not in {"citation_order", "noncontinuous_list"}]
    if structural_errors:
        dump(output_dir / "citation_audit.json", initial_audit)
        dump(output_dir / "duplicate_candidates.json", initial_audit["duplicate_candidates"])
        return {"passed": False, "reason": "Unsafe structural input; no manuscript or bibliography rewrite was attempted.", "errors": structural_errors}, 2

    numeric = any(record.get("original_number") is not None for record in records)
    if numeric:
        revised, reconciled, changes, details = revise_numeric(manuscript, records, merge_exact=not args.no_merge, renumber=not args.no_renumber)
        key_map: dict[str, str] = {}
    else:
        candidates = duplicate_candidates(records)
        reconciled, id_map, changes = merge_exact_records(records, candidates, not args.no_merge)
        key_map = {record["key"]: id_map.get(record["id"], record["id"]) for record in records if record.get("key")}
        revised = replace_cite_keys(manuscript, key_map)
        details = {"duplicate_candidates": candidates, "id_map": id_map}

    manuscript_name = "manuscript_revised" + (manuscript_path.suffix.lower() if manuscript_path.suffix.lower() in {".md", ".txt", ".tex"} else ".md")
    (output_dir / manuscript_name).write_text(revised, encoding="utf-8")
    if manuscript_name != "manuscript_revised.md":
        (output_dir / "manuscript_revised.md").write_text(revised, encoding="utf-8")
    dump(output_dir / "references_reconciled.json", {"records": reconciled, "change_records": changes, "source_record_count": len(records)})
    dump(output_dir / "duplicate_candidates.json", details["duplicate_candidates"])
    final_audit = build_audit(revised, reconciled, str(manuscript_path))
    final_audit["change_records"] = changes
    final_audit["merge_id_map"] = details["id_map"]
    if args.reviews:
        # Review IDs can change after renumbering; reuse only an explicitly supplied final-audit review map.
        final_audit = apply_support_reviews(final_audit, load_reviews(args.reviews))
    if args.snapshot:
        final_audit["metadata_verification"] = compare_metadata(reconciled, load_snapshot(args.snapshot))
    dump(output_dir / "citation_audit.json", final_audit)
    bibtex_output = convert_records(reconciled, "bibtex")
    emitted_records = parse_bibtex(bibtex_output, str(output_dir / "references_reconciled.bib"))
    expected_keys = {record.get("key") or record.get("id") for record in reconciled}
    emitted_keys = {record.get("key") or record.get("id") for record in emitted_records}
    if emitted_keys != expected_keys:
        raise CitationError(f"Emitted BibTeX keys diverge from reconciled records: {sorted(expected_keys ^ emitted_keys)}")
    (output_dir / "references_reconciled.bib").write_text(bibtex_output, encoding="utf-8")
    (output_dir / "references_formatted.txt").write_text(convert_records(reconciled, args.style), encoding="utf-8")
    if args.target_format:
        suffix = {"ris": ".ris", "bibtex": ".bib", "json": ".json", "csljson": ".csl.json", "gbt7714": ".txt", "apa7": ".txt"}[args.target_format]
        (output_dir / ("references_export" + suffix)).write_text(convert_records(reconciled, args.target_format), encoding="utf-8")
    summary = {
        "passed": final_audit["passed"], "manuscript": manuscript_name, "records_before": len(records),
        "records_after": len(reconciled), "errors": final_audit["summary"]["errors"],
        "note": "Exact safe merges and deterministic renumbering only; fuzzy/version candidates remain review-only.",
    }
    return summary, 0 if final_audit["passed"] else 2


def selftest() -> dict[str, Any]:
    bib = r"""@article{a, author={Doe, Jane and Li, Wei}, title={A {Nested} Title}, year={2024}, journal={J}, doi={10.1234/X}}
@article{b, author={Doe, Jane and Li, Wei}, title={A Nested Title}, year={2024}, journal={Journal}, doi={10.1234/x}}
"""
    records = parse_bibtex(bib, "synthetic")
    assert len(records) == 2
    candidates = duplicate_candidates(records)
    assert len(candidates) == 1 and candidates[0]["auto_merge_eligible"]
    ris = "TY  - JOUR\nAU  - Doe, Jane\nTI  - Synthetic\nPY  - 2024\nDO  - 10.1234/synthetic\nER  -\n"
    assert parse_ris(ris, "synthetic")[0]["title"] == "Synthetic"
    numbered = "Methods [2,3] and [1].\n\n## References\n[1] One. First[J]. 2024.\n[2] Two. Second[J]. 2024.\n[3] Two. Second[J]. 2024.\n"
    from citation_core import parse_numbered_references
    refs = parse_numbered_references(split_reference_section(numbered)[2], "synthetic")
    revised, merged, _, _ = revise_numeric(numbered, refs)
    assert "Methods [1] and [2]" in revised and len(merged) == 2
    with tempfile.TemporaryDirectory(prefix="citation-specialist-selftest-") as tmp:
        out = Path(tmp) / "audit.json"
        audit = build_audit(numbered, refs, "synthetic")
        dump(out, audit)
        assert out.is_file()
    return {"selftest": "passed", "synthetic_only": True, "checks": ["bibtex", "ris", "deduplication", "renumbering", "audit"]}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command")
    audit = sub.add_parser("audit", help="audit real manuscript and library files")
    audit.add_argument("--manuscript", required=True)
    audit.add_argument("--library", action="append", help="BibTeX/RIS/JSON/numbered list; repeat for multiple libraries")
    audit.add_argument("--snapshot", help="independently retrieved metadata JSON; never generated from the same library")
    audit.add_argument("--reviews", help="claim-support review JSON keyed by occurrence_id")
    audit.add_argument("--require-resolved", action="store_true", help="fail if any claim-support verdict remains unverified")
    audit.add_argument("--output", required=True)
    convert = sub.add_parser("convert", help="convert a real bibliography file")
    convert.add_argument("--input", required=True)
    convert.add_argument("--to", required=True, choices=["json", "bibtex", "ris", "csljson", "gbt7714", "apa7"])
    convert.add_argument("--output", required=True)
    apply = sub.add_parser("apply", help="apply exact safe merges and synchronized citation updates")
    apply.add_argument("--manuscript", required=True)
    apply.add_argument("--library", action="append")
    apply.add_argument("--output-dir", required=True)
    apply.add_argument("--style", choices=["gbt7714", "apa7"], default="gbt7714")
    apply.add_argument("--target-format", choices=["json", "bibtex", "ris", "csljson", "gbt7714", "apa7"])
    apply.add_argument("--snapshot")
    apply.add_argument("--reviews")
    apply.add_argument("--no-merge", action="store_true")
    apply.add_argument("--no-renumber", action="store_true")
    sub.add_parser("selftest", help="run synthetic smoke checks")
    # Backward-compatible audit form from the original Skill.
    parser.add_argument("--selftest", action="store_true", help=argparse.SUPPRESS)
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if not args.command and not args.selftest:
        parser.error("a command is required")
    try:
        if args.selftest or args.command == "selftest":
            result, code = selftest(), 0
        elif args.command == "audit":
            result, code = command_audit(args)
        elif args.command == "convert":
            result, code = command_convert(args)
        else:
            result, code = command_apply(args)
    except (CitationError, OSError, json.JSONDecodeError) as exc:
        print(json.dumps({"passed": False, "error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
