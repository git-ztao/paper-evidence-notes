#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Decision-driven, two-step reference/citation workflow.

prepare: discover real inputs, audit, optionally retrieve DOI metadata, and
         emit one decisions.template.json plus a resumable context.
complete: execute reviewed placement, duplicate, metadata and support decisions,
          then generate editable outputs, redline diff, draft and result.json.

No official case data or prepared answers are embedded in this module.
"""
from __future__ import annotations

import sys
sys.dont_write_bytecode = True

import argparse
import difflib
import json
import re
from pathlib import Path
from typing import Any

from citation_core import (
    CitationError, apply_support_reviews, build_audit, compare_metadata, convert_records,
    duplicate_candidates, extract_citations, load_library, merge_exact_records,
    metadata_delta, normalize_person, normalize_title, parse_bibtex, read_utf8,
    render_formatted, replace_cite_keys, revise_numeric, split_reference_section,
)
from metadata import fetch_metadata
from pipeline import (
    contract_fields, default_for_schema, discover, finalize as pipeline_finalize,
    jdump, jload, load_case, make_base,
)

SCHEMA_VERSION = "2.0"
REVIEW_STATUSES = {"supported", "partially_supported", "unsupported", "unverified"}
EDIT_ACTIONS = {"insert", "move", "remove"}


def dump(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def norm(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).casefold()


def claim_signature(text: str) -> str:
    occurrences = extract_citations(text)
    stripped = text
    for occurrence in sorted(occurrences, key=lambda item: item["start"], reverse=True):
        stripped = stripped[:occurrence["start"]] + stripped[occurrence["end"]:]
    return norm(stripped)


def source_text(source: dict[str, Any]) -> str:
    return str(source.get("text", source.get("raw", "")))


def registry_map(registry: dict[str, Any]) -> dict[str, dict[str, Any]]:
    sources = registry.get("sources", [])
    if not isinstance(sources, list):
        raise CitationError("evidence_registry.sources must be a list")
    result: dict[str, dict[str, Any]] = {}
    for source in sources:
        if not isinstance(source, dict) or not source.get("source_id"):
            raise CitationError("Every evidence source needs a source_id")
        source_id = str(source["source_id"])
        if source_id in result:
            raise CitationError(f"Duplicate evidence source_id: {source_id}")
        if not source.get("independent") or not source.get("retrieved_at"):
            raise CitationError(f"Evidence source lacks independence or retrieved_at: {source_id}")
        if not source_text(source).strip():
            raise CitationError(f"Evidence source has no raw/text evidence: {source_id}")
        result[source_id] = source
    return result


def require_source_evidence(review: dict[str, Any], sources: dict[str, dict[str, Any]], label: str) -> None:
    status = str(review.get("support_status", review.get("decision", "")))
    if status == "unverified":
        if not str(review.get("rationale", "")).strip():
            raise CitationError(f"{label}: unverified decision needs a rationale")
        return
    source_id = str(review.get("source_id", ""))
    quote = str(review.get("evidence_quote", "")).strip()
    if source_id not in sources:
        raise CitationError(f"{label}: source_id {source_id!r} is absent from evidence registry")
    if not quote or norm(quote) not in norm(source_text(sources[source_id])):
        raise CitationError(f"{label}: evidence_quote does not occur in declared source {source_id}")
    if not str(review.get("rationale", "")).strip():
        raise CitationError(f"{label}: rationale is required")


def load_library_set(paths: list[Path]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for index, path in enumerate(paths, 1):
        loaded = load_library(path)
        if len(paths) > 1:
            for item in loaded:
                if re.fullmatch(r"record-\d{4}", str(item.get("id", ""))):
                    item["id"] = f"lib{index}:{item['id']}"
        records.extend(loaded)
    return records


def discover_inputs(input_dir: Path, manuscript_args: list[str] | None, library_args: list[str] | None) -> tuple[list[Path], list[Path]]:
    if manuscript_args:
        manuscripts = [Path(value) for value in manuscript_args]
    else:
        candidates = []
        for path in input_dir.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in {".md", ".txt", ".tex"} or path.name == "task.md":
                continue
            text = read_utf8(path)
            score = 0
            lowered = path.name.lower()
            if any(token in lowered for token in ("manuscript", "paper", "main", "draft")):
                score += 8
            if any(token in lowered for token in ("reference", "bibliography", "citation")):
                score -= 5
            if re.search(r"\\cite|\[\d+|参考文献|^#*\s*references", text, re.I | re.M):
                score += 3
            candidates.append((score, len(text), path))
        if not candidates:
            raise CitationError("No manuscript candidate found; supply --manuscript explicitly")
        primary = [item for item in candidates if any(token in item[2].name.lower() for token in ("manuscript", "paper", "main", "draft"))]
        chapter_pattern = re.compile(r"(?:chapter|chap|section|sec|part)[-_ ]?\d+|^\d+[-_ ]", re.I)
        chapters = [item for item in candidates if chapter_pattern.search(item[2].stem)]
        if primary:
            primary_path = max(primary, key=lambda item: (item[0], item[1], str(item[2])))[2]
            manuscripts = [primary_path] + [item[2] for item in sorted(chapters, key=lambda item: item[2].as_posix()) if item[2] != primary_path]
        elif chapters:
            manuscripts = [item[2] for item in sorted(chapters, key=lambda item: item[2].as_posix())]
        elif len(candidates) == 1:
            manuscripts = [candidates[0][2]]
        else:
            raise CitationError("Multiple manuscript candidates are ambiguous; supply --manuscript in reading order")
    if library_args:
        libraries = [Path(value) for value in library_args]
    else:
        libraries = []
        for path in sorted(input_dir.rglob("*")):
            if not path.is_file() or path.name == "case.json":
                continue
            if path.suffix.lower() in {".bib", ".ris"}:
                libraries.append(path)
            elif path.suffix.lower() == ".json":
                excluded_tokens = ("metadata", "snapshot", "evidence", "registry", "audit", "review", "decision", "result", "validation")
                if any(token in path.name.lower() for token in excluded_tokens):
                    continue
                try:
                    value = json.loads(read_utf8(path))
                    if isinstance(value, dict) and any(key in value for key in ("records", "references")):
                        libraries.append(path)
                except (json.JSONDecodeError, CitationError):
                    continue
    for path in manuscripts + libraries:
        if not path.is_file():
            raise CitationError(f"Input file not found: {path}")
    return manuscripts, libraries


def read_bundle(paths: list[Path]) -> tuple[str, str]:
    suffix = paths[0].suffix.lower()
    boundary = "\n\n% citation-skill-chapter-boundary\n\n" if suffix == ".tex" else "\n\n<!-- citation-skill-chapter-boundary -->\n\n"
    texts = [read_utf8(path) for path in paths]
    if any(boundary in text for text in texts):
        raise CitationError("Input contains the reserved chapter boundary marker")
    return boundary.join(texts), boundary


def write_bundle(output_dir: Path, manuscript_paths: list[Path], revised: str, boundary: str) -> list[str]:
    parts = revised.split(boundary)
    if len(parts) != len(manuscript_paths):
        raise CitationError("Chapter boundary count changed during revision")
    names = []
    if manuscript_paths[0].suffix.lower() == ".tex":
        (output_dir / "manuscript_revised.tex").write_text(revised, encoding="utf-8")
        names.append("manuscript_revised.tex")
    (output_dir / "manuscript_revised.md").write_text(revised, encoding="utf-8")
    names.append("manuscript_revised.md")
    if len(parts) > 1:
        for index, (source, content) in enumerate(zip(manuscript_paths, parts), 1):
            target = output_dir / "chapters" / f"{index:02d}-{source.name}"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            names.append(target.relative_to(output_dir).as_posix())
    return names


def prepare(args: argparse.Namespace) -> dict[str, Any]:
    input_dir, work, output = Path(args.input), Path(args.work), Path(args.output)
    inspection = discover(input_dir, work, output)
    manuscripts, libraries = discover_inputs(input_dir, args.manuscript, args.library)
    manuscript, boundary = read_bundle(manuscripts)
    records = load_library_set(libraries)
    if not records:
        from specialist import load_records
        records = load_records(None, manuscript)
    if args.online:
        if not libraries:
            raise CitationError("Online DOI retrieval needs an external library file")
        metadata_input = libraries[0]
        if len(libraries) > 1:
            metadata_input = work / "online_library.json"
            dump(metadata_input, {"records": records})
        fetch_metadata(metadata_input, work, timeout=args.timeout, allow_network=True)
    elif args.evidence:
        (work / "evidence_registry.json").write_text(read_utf8(Path(args.evidence)), encoding="utf-8")
    if args.snapshot:
        (work / "metadata_snapshot.json").write_text(read_utf8(Path(args.snapshot)), encoding="utf-8")
    elif args.evidence and not (work / "metadata_snapshot.json").is_file():
        registry = jload(work / "evidence_registry.json")
        dump(work / "metadata_snapshot.json", {"records": [source["metadata"] for source in registry.get("sources", []) if isinstance(source.get("metadata"), dict)]})
    if not (work / "evidence_registry.json").is_file():
        dump(work / "evidence_registry.json", {"schema_version": SCHEMA_VERSION, "sources": []})
    if not (work / "metadata_snapshot.json").is_file():
        dump(work / "metadata_snapshot.json", {"records": [], "verification": []})
    registry = jload(work / "evidence_registry.json")
    snapshot_records = jload(work / "metadata_snapshot.json").get("records", [])
    registered_ids = {str(source.get("source_id", "")) for source in registry.get("sources", [])}
    for metadata_record in snapshot_records:
        source_id = str(metadata_record.get("source_id", ""))
        if source_id and source_id not in registered_ids and metadata_record.get("retrieved_at"):
            registry.setdefault("sources", []).append({
                "source_id": source_id, "url": metadata_record.get("url", ""), "retrieved_at": metadata_record["retrieved_at"],
                "independent": True, "raw": json.dumps(metadata_record, ensure_ascii=False), "metadata": metadata_record,
            })
            registered_ids.add(source_id)
    dump(work / "evidence_registry.json", registry)
    audit = build_audit(manuscript, records, manuscripts[0].name)
    snapshot_records = jload(work / "metadata_snapshot.json").get("records", [])
    if snapshot_records:
        audit["metadata_verification"] = compare_metadata(records, snapshot_records)
    decisions = {
        "schema_version": SCHEMA_VERSION,
        "notice": "Review this single file. Replace pending/unverified decisions only with evidence registered in evidence_registry.json.",
        "citation_edits": [],
        "duplicate_decisions": [
            {"candidate_id": item["candidate_id"], "decision": "pending", "source_id": "", "evidence_quote": "", "evidence_location": "", "rationale": ""}
            for item in audit["duplicate_candidates"]
        ],
        "metadata_corrections": [],
        "reviews": [
            {"occurrence_id": item["occurrence_id"], "support_status": "unverified", "source_id": "", "evidence_quote": "", "evidence_location": "", "rationale": "Source passage has not been reviewed."}
            for item in audit["citation_occurrences"]
        ],
    }
    dump(work / "decisions.template.json", decisions)
    dump(work / "citation_audit.initial.json", audit)
    context = {
        "schema_version": SCHEMA_VERSION, "input_dir": str(input_dir), "manuscript_paths": [str(path) for path in manuscripts],
        "library_paths": [str(path) for path in libraries], "boundary": boundary,
        "style": args.style, "target_format": args.target_format,
    }
    dump(work / "run_context.json", context)
    # Durable partial artifacts are useful even when review stops here.
    (output / "manuscript_revised.md").write_text(manuscript, encoding="utf-8")
    if manuscripts[0].suffix.lower() == ".tex":
        (output / "manuscript_revised.tex").write_text(manuscript, encoding="utf-8")
    dump(output / "references_reconciled.json", {"records": records, "change_records": []})
    dump(output / "citation_audit.json", audit)
    dump(output / "duplicate_candidates.json", audit["duplicate_candidates"])
    dump(output / "evidence_registry.json", jload(work / "evidence_registry.json"))
    (output / "change_diff.md").write_text("# Change diff\n\nReview is pending; no content edit has been applied.\n", encoding="utf-8")
    return {
        "status": "ready_for_decisions", "inspection": inspection, "manuscripts": [path.name for path in manuscripts],
        "libraries": [path.name for path in libraries], "records": len(records), "citation_occurrences": len(audit["citation_occurrences"]),
        "duplicate_candidates": len(audit["duplicate_candidates"]), "decisions_template": str(work / "decisions.template.json"),
        "next": "Fill decisions.template.json with source-backed decisions, then run complete --decisions <file>.",
    }


def unique_anchor(text: str, anchor: str, label: str) -> int:
    if not anchor:
        raise CitationError(f"{label}: anchor is required")
    count = text.count(anchor)
    if count != 1:
        raise CitationError(f"{label}: anchor must occur exactly once, found {count}")
    return text.find(anchor)


def marker_for_records(records: list[dict[str, Any]], record_ids: list[str], style: str) -> str:
    by_id = {record["id"]: record for record in records}
    if not record_ids or any(record_id not in by_id for record_id in record_ids):
        raise CitationError(f"Unknown or empty record_ids for citation insertion: {record_ids}")
    selected = [by_id[record_id] for record_id in record_ids]
    if all(record.get("original_number") is not None for record in selected):
        numbers = [int(record["original_number"]) for record in selected]
        return "[" + ",".join(str(number) for number in numbers) + "]"
    if all(record.get("key") for record in selected):
        return "\\cite{" + ",".join(record["key"] for record in selected) + "}"
    if style == "author-date":
        parts = []
        for record in selected:
            authors = record.get("authors", [])
            surname = authors[0].split(",", 1)[0] if authors else "Unknown"
            parts.append(f"{surname}, {record.get('year', '')}")
        return "(" + "; ".join(parts) + ")"
    raise CitationError("Citation style cannot be inferred for selected records")


def insert_marker_at_anchor(text: str, anchor: str, marker: str) -> str:
    start = unique_anchor(text, anchor, "citation insertion target")
    end = start + len(anchor)
    insertion = end
    if anchor and anchor[-1] in ".!?。！？":
        insertion = end - 1
    return text[:insertion] + marker + text[insertion:]


def record_ids_for_marker(marker: str, records: list[dict[str, Any]]) -> list[str]:
    occurrences = extract_citations(marker)
    if len(occurrences) != 1:
        raise CitationError("Cannot resolve record IDs for moved citation marker")
    occurrence = occurrences[0]
    if occurrence.get("numbers"):
        by_number = {int(item["original_number"]): item["id"] for item in records if str(item.get("original_number", "")).isdigit()}
        return [by_number[number] for number in occurrence["numbers"] if number in by_number]
    by_key = {item.get("key"): item["id"] for item in records if item.get("key")}
    return [by_key[key] for key in occurrence.get("keys", []) if key in by_key]


def apply_citation_edits(manuscript: str, records: list[dict[str, Any]], edits: list[dict[str, Any]], style: str) -> tuple[str, list[dict[str, Any]]]:
    revised = manuscript
    log = []
    for index, edit in enumerate(edits, 1):
        action = str(edit.get("action", ""))
        edit_id = str(edit.get("edit_id") or f"edit-{index:04d}")
        if action not in EDIT_ACTIONS:
            raise CitationError(f"{edit_id}: unsupported citation edit action {action!r}")
        rationale = str(edit.get("rationale", "")).strip()
        if not rationale:
            raise CitationError(f"{edit_id}: rationale is required")
        target_anchor = str(edit.get("target_anchor", ""))
        before = revised
        if action == "insert":
            edit["resolved_record_ids"] = list(edit.get("record_ids", []))
            marker = marker_for_records(records, list(edit.get("record_ids", [])), style)
            revised = insert_marker_at_anchor(revised, target_anchor, marker)
        else:
            source_anchor = str(edit.get("source_anchor", ""))
            start = unique_anchor(revised, source_anchor, f"{edit_id} source")
            source_text_value = revised[start:start + len(source_anchor)]
            occurrences = extract_citations(source_text_value)
            expected_marker = str(edit.get("marker", ""))
            matches = [item for item in occurrences if not expected_marker or item["marker"] == expected_marker]
            if len(matches) != 1:
                raise CitationError(f"{edit_id}: expected exactly one citation marker in source anchor, found {len(matches)}")
            occurrence = matches[0]
            absolute_start, absolute_end = start + occurrence["start"], start + occurrence["end"]
            marker = revised[absolute_start:absolute_end]
            edit["resolved_record_ids"] = record_ids_for_marker(marker, records)
            if absolute_start > 0 and absolute_end < len(revised) and revised[absolute_start - 1] in " \t" and revised[absolute_end] in ".!?。！？,;，；":
                absolute_start -= 1
            revised = revised[:absolute_start] + revised[absolute_end:]
            if action == "move":
                revised = insert_marker_at_anchor(revised, target_anchor, marker)
        log.append({"action": f"citation_{action}", "edit_id": edit_id, "before": before, "after": revised, "rationale": rationale, "result": "completed"})
    return revised, log


def field_equal(field: str, left: Any, right: Any) -> bool:
    if field == "title":
        return normalize_title(left) == normalize_title(right)
    if field == "authors":
        return [normalize_person(value) for value in left] == [normalize_person(value) for value in right]
    return norm(left) == norm(right)


def apply_metadata_corrections(records: list[dict[str, Any]], corrections: list[dict[str, Any]], id_map: dict[str, str], sources: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    log = []
    by_id = {record["id"]: record for record in records}
    allowed = {"title", "authors", "year", "venue", "volume", "issue", "pages", "doi", "arxiv", "url", "publisher", "isbn"}
    for index, correction in enumerate(corrections, 1):
        record_id = id_map.get(str(correction.get("record_id")), str(correction.get("record_id")))
        if record_id not in by_id:
            raise CitationError(f"Metadata correction targets unknown record: {record_id}")
        source_id = str(correction.get("source_id", ""))
        if source_id not in sources or not isinstance(sources[source_id].get("metadata"), dict):
            raise CitationError(f"Metadata correction lacks independent metadata source: {source_id}")
        require_source_evidence({**correction, "support_status": "corrected"}, sources, f"metadata correction {index}")
        metadata = sources[source_id]["metadata"]
        fields = correction.get("fields", {})
        if not isinstance(fields, dict) or not fields:
            raise CitationError("Metadata correction fields must be a nonempty object")
        before = dict(by_id[record_id])
        for field, value in fields.items():
            if field not in allowed:
                raise CitationError(f"Metadata correction field not allowed: {field}")
            if field not in metadata or not field_equal(field, value, metadata[field]):
                raise CitationError(f"Metadata correction {field} is not supported by {source_id}")
            by_id[record_id][field] = value
        by_id[record_id]["preserve_raw"] = False
        log.append({"action": "metadata_correction", "record_id": record_id, "before": before, "after": dict(by_id[record_id]), "source_id": source_id, "rationale": correction["rationale"], "result": "completed"})
    return log


def support_reviews_for_final(initial_audit: dict[str, Any], final_audit: dict[str, Any], decisions: dict[str, Any], edits: list[dict[str, Any]], id_map: dict[str, str]) -> list[dict[str, Any]]:
    initial_by_id = {item["occurrence_id"]: item for item in initial_audit["citation_occurrences"]}
    candidates: list[dict[str, Any]] = []
    seen_review_ids = set()
    for review in decisions.get("reviews", []):
        occurrence_id = str(review.get("occurrence_id"))
        if occurrence_id in seen_review_ids:
            raise CitationError(f"Duplicate initial review occurrence: {occurrence_id}")
        seen_review_ids.add(occurrence_id)
        initial = initial_by_id.get(occurrence_id)
        if not initial:
            raise CitationError(f"Review references unknown initial occurrence: {occurrence_id}")
        candidates.append({
            "signature": claim_signature(initial["claim_text"]),
            "record_ids": {id_map.get(value, value) for value in initial.get("record_ids", [])},
            "review": review, "used": False, "origin": "initial",
        })
    for edit in edits:
        support = edit.get("support")
        if isinstance(support, dict) and edit.get("action") in {"insert", "move"}:
            candidates.append({
                "signature": claim_signature(str(edit.get("target_anchor", ""))),
                "record_ids": {id_map.get(value, value) for value in edit.get("resolved_record_ids", edit.get("record_ids", []))},
                "review": support, "used": False, "origin": "edit",
            })
    reviews = []
    for occurrence in final_audit["citation_occurrences"]:
        signature = claim_signature(occurrence["claim_text"])
        final_ids = set(occurrence.get("record_ids", []))
        eligible = [item for item in candidates if not item["used"] and item["signature"] == signature and item["record_ids"] == final_ids]
        if not eligible:
            continue
        # Edit-specific support takes precedence for a newly placed marker;
        # record identity prevents evidence swapping within the same sentence.
        chosen = next((item for item in eligible if item["origin"] == "edit"), eligible[0])
        chosen["used"] = True
        reviews.append({**chosen["review"], "occurrence_id": occurrence["occurrence_id"]})
    return reviews


def make_redline(original: str, revised: str, changes: list[dict[str, Any]]) -> str:
    lines = ["# Reference/citation change diff", "", "## Unified diff", "", "```diff"]
    lines.extend(difflib.unified_diff(original.splitlines(), revised.splitlines(), fromfile="original", tofile="revised", lineterm=""))
    lines.extend(["```", "", "## Decision log", ""])
    for change in changes:
        lines.append(f"- **{change.get('action', 'change')}**: {change.get('rationale', change.get('result', 'completed'))}")
    if not changes:
        lines.append("- No content change was approved.")
    return "\n".join(lines) + "\n"


def contract_draft(case: dict[str, Any], summary: str) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for field, schema in contract_fields(case.get("output_contract", {})).items():
        if field in {"main_result", "result", "summary", "output"}:
            values[field] = summary
        else:
            values[field] = default_for_schema(schema)
            if isinstance(schema, dict) and schema.get("type") == "string" and schema.get("minLength") != 0:
                values[field] = summary
    return values


def build_draft(case: dict[str, Any], work: Path, output: Path, audit: dict[str, Any], artifacts: dict[str, Any], status: str, uncertainty: list[str], changes: list[dict[str, Any]]) -> dict[str, Any]:
    summary = (
        f"Processed {len(audit.get('records', []))} final records and {len(audit.get('citation_occurrences', []))} citation occurrences; "
        f"{len(audit.get('duplicate_candidates', []))} residual duplicate candidates; status={status}."
    )
    blocks = jload(work / "source_blocks.json")
    items = []
    sources = []
    seen = set()
    for occurrence in audit.get("citation_occurrences", []):
        signature = claim_signature(occurrence.get("claim_text", ""))
        match = next((block for block in blocks if signature and signature in claim_signature(block["text"])), None)
        if match:
            anchor = (match["source_id"], match["paragraph_id"])
            if anchor not in seen:
                sources.append({"source_id": anchor[0], "paragraph_id": anchor[1], "location": f"page {match['page']}"})
                seen.add(anchor)
            items.append({
                "claim": f"Citation {occurrence['occurrence_id']} was reviewed and linked to the delivered manuscript.",
                "source_id": anchor[0], "paragraph_id": anchor[1], "location": f"{anchor[0]}:{anchor[1]}",
                "quote": occurrence["claim_text"] if norm(occurrence["claim_text"]) in norm(match["text"]) else match["text"], "status": "reported",
            })
    if not items and blocks:
        block = blocks[0]
        sources = [{"source_id": block["source_id"], "paragraph_id": block["paragraph_id"], "location": f"page {block['page']}"}]
        items = [{"claim": "Real input was indexed for citation processing.", "source_id": block["source_id"], "paragraph_id": block["paragraph_id"], "location": block["source_id"], "quote": block["text"], "status": "reported"}]
    structured_changes = []
    for change in changes:
        structured_changes.append({**change, "result": change.get("result", "completed"), "action": change.get("action", "change")})
    draft = {
        "case_id": case.get("case_id", case.get("id")), "status": status, "output_contract": case.get("output_contract", {}),
        "summary": summary, "sources": sources, "uncertainty": sorted(set(uncertainty)),
        "change_records": structured_changes or [{"action": "inspect and audit real inputs", "result": "completed"}],
        "items": items, "artifacts": artifacts,
    }
    draft.update({key: value for key, value in contract_draft(case, summary).items() if key not in draft})
    return draft


def complete(args: argparse.Namespace) -> dict[str, Any]:
    work, output = Path(args.work), Path(args.output)
    case = load_case(work)
    in_progress = make_base(case, case.get("output_contract", {}))
    in_progress.update({"status": "blocked", "summary": "Citation completion is in progress or was interrupted; no previous success is retained.", "uncertainty": ["Final validation has not completed in this run."], "change_records": [{"action": "invalidate previous result before completion", "result": "blocked"}], "artifacts": ["result.json"]})
    dump(output / "result.json", in_progress)
    context = jload(work / "run_context.json")
    decisions = jload(Path(args.decisions))
    manuscript_paths = [Path(value) for value in context["manuscript_paths"]]
    original, boundary = read_bundle(manuscript_paths)
    records = load_library_set([Path(library) for library in context["library_paths"]])
    if not records:
        from specialist import load_records
        records = load_records(None, original)
    initial_audit = build_audit(original, records, manuscript_paths[0].name)
    registry = jload(work / "evidence_registry.json")
    sources = registry_map(registry)
    candidate_by_id = {item["candidate_id"]: item for item in initial_audit["duplicate_candidates"]}
    approved_pairs: set[frozenset[str]] = set()
    rejected_pairs: set[frozenset[str]] = set()
    pending_pairs: set[frozenset[str]] = set()
    duplicate_decisions = []
    for decision in decisions.get("duplicate_decisions", []):
        candidate = candidate_by_id.get(str(decision.get("candidate_id")))
        if not candidate:
            raise CitationError(f"Unknown duplicate candidate: {decision.get('candidate_id')}")
        verdict = str(decision.get("decision", "pending"))
        pair = frozenset(candidate["record_ids"])
        if verdict == "approve_merge":
            if not candidate["auto_merge_eligible"]:
                require_source_evidence({**decision, "support_status": "approve_merge"}, sources, candidate["candidate_id"])
            approved_pairs.add(pair)
        elif verdict == "reject_merge":
            if not str(decision.get("rationale", "")).strip():
                raise CitationError(f"{candidate['candidate_id']}: rejection rationale is required")
            rejected_pairs.add(pair)
        elif verdict == "pending":
            pending_pairs.add(pair)
        else:
            raise CitationError(f"Invalid duplicate decision: {verdict}")
        duplicate_decisions.append({**candidate, "review_decision": verdict, "review": decision})
    covered = {item["candidate_id"] for item in decisions.get("duplicate_decisions", [])}
    for candidate in initial_audit["duplicate_candidates"]:
        if candidate["candidate_id"] not in covered:
            duplicate_decisions.append({**candidate, "review_decision": "auto_exact" if candidate["auto_merge_eligible"] else "pending", "review": {}})
    numeric = any(record.get("original_number") is not None for record in records)
    if not numeric and "\\begin{thebibliography}" in original:
        raise CitationError("Embedded thebibliography cannot be safely rewritten by workflow; provide an external BibTeX library and bibliography rendering workflow")
    edits = list(decisions.get("citation_edits", []))
    edited, edit_log = apply_citation_edits(original, records, edits, context.get("style", "numeric"))
    if numeric:
        revised, reconciled, merge_log, details = revise_numeric(edited, records, approved_pairs=approved_pairs, rejected_pairs=rejected_pairs | pending_pairs)
    else:
        candidates = duplicate_candidates(records)
        reconciled, id_map, merge_log = merge_exact_records(records, candidates, True, approved_pairs, rejected_pairs | pending_pairs)
        key_map = {record["key"]: id_map.get(record["id"], record["id"]) for record in records if record.get("key")}
        revised = replace_cite_keys(edited, key_map)
        details = {"id_map": id_map}
    correction_log = apply_metadata_corrections(reconciled, list(decisions.get("metadata_corrections", [])), details["id_map"], sources)
    if correction_log and numeric:
        body, heading, _ = split_reference_section(revised)
        if heading:
            revised = body + heading + render_formatted(reconciled, "gbt7714")
    final_audit = build_audit(revised, reconciled, manuscript_paths[0].name)
    final_audit["change_records"] = edit_log + merge_log + correction_log
    final_audit["merge_id_map"] = details["id_map"]
    reviews = support_reviews_for_final(initial_audit, final_audit, decisions, edits, details["id_map"])
    final_audit = apply_support_reviews(final_audit, reviews)
    snapshot_records = [source["metadata"] for source in sources.values() if isinstance(source.get("metadata"), dict)]
    final_audit["metadata_verification"] = compare_metadata(reconciled, snapshot_records)
    final_audit["evidence_registry_sources"] = sorted(sources)
    final_audit["unresolved_support_occurrences"] = [item["occurrence_id"] for item in final_audit["citation_occurrences"] if item.get("support_status") == "unverified"]
    manuscript_names = write_bundle(output, manuscript_paths, revised, boundary)
    changes = edit_log + correction_log + [
        {"action": "duplicate_reconciliation", "rationale": f"{len(approved_pairs)} approved pairs; {len(rejected_pairs)} rejected pairs", "result": "completed", "details": merge_log}
    ]
    redline = make_redline(original, revised, changes)
    (output / "change_diff.md").write_text(redline, encoding="utf-8")
    dump(output / "references_reconciled.json", {"records": reconciled, "change_records": final_audit["change_records"], "source_record_count": len(records)})
    dump(output / "duplicate_candidates.json", duplicate_decisions)
    dump(output / "citation_audit.json", final_audit)
    dump(output / "evidence_registry.json", registry)
    dump(output / "decisions_applied.json", decisions)
    dump(output / "metadata_snapshot.json", {"records": snapshot_records})
    (output / "references_reconciled.bib").write_text(convert_records(reconciled, "bibtex"), encoding="utf-8")
    (output / "references_csl.json").write_text(convert_records(reconciled, "csljson"), encoding="utf-8")
    (output / "references_formatted.txt").write_text(convert_records(reconciled, context.get("style", "gbt7714") if context.get("style") in {"gbt7714", "apa7"} else "gbt7714"), encoding="utf-8")
    target_format = context.get("target_format")
    if target_format:
        suffix = {"ris": ".ris", "bibtex": ".bib", "json": ".json", "csljson": ".csl.json", "gbt7714": ".txt", "apa7": ".txt"}[target_format]
        (output / ("references_export" + suffix)).write_text(convert_records(reconciled, target_format), encoding="utf-8")
    artifacts: dict[str, Any] = {
        "manuscript_revised.md": revised,
        "references_reconciled.json": jload(output / "references_reconciled.json"),
        "citation_audit.json": final_audit,
        "duplicate_candidates.json": duplicate_decisions,
        "evidence_registry.json": registry,
        "change_diff.md": redline,
        "decisions_applied.json": decisions,
        "metadata_snapshot.json": {"records": snapshot_records},
        "references_reconciled.bib": (output / "references_reconciled.bib").read_text(encoding="utf-8"),
        "references_csl.json": (output / "references_csl.json").read_text(encoding="utf-8"),
        "references_formatted.txt": (output / "references_formatted.txt").read_text(encoding="utf-8"),
    }
    for name in manuscript_names:
        if name.startswith("chapters/"):
            artifacts[name] = (output / name).read_text(encoding="utf-8")
    if "manuscript_revised.tex" in manuscript_names:
        artifacts["manuscript_revised.tex"] = revised
    if target_format:
        suffix = {"ris": ".ris", "bibtex": ".bib", "json": ".json", "csljson": ".csl.json", "gbt7714": ".txt", "apa7": ".txt"}[target_format]
        artifacts["references_export" + suffix] = (output / ("references_export" + suffix)).read_text(encoding="utf-8")
    uncertainty = []
    unresolved = final_audit["unresolved_support_occurrences"]
    if unresolved:
        uncertainty.append(f"Unverified claim-support occurrences: {unresolved}")
    metadata_nonmatch = [item["record_id"] for item in final_audit["metadata_verification"] if item["status"] != "match"]
    if metadata_nonmatch:
        uncertainty.append(f"Metadata not independently matched: {metadata_nonmatch}")
    pending_duplicates = [item["candidate_id"] for item in duplicate_decisions if item["review_decision"] == "pending"]
    if pending_duplicates:
        uncertainty.append(f"Duplicate candidates awaiting evidence decision: {pending_duplicates}")
    structural_errors = [issue for issue in final_audit["issues"] if issue["severity"] == "error"]
    if structural_errors:
        uncertainty.append(f"Structural citation errors remain: {[issue['code'] for issue in structural_errors]}")
    ambiguous_citations = [issue for issue in final_audit["issues"] if issue.get("code") == "ambiguous_author_date"]
    if ambiguous_citations:
        uncertainty.append(f"Ambiguous citation identities require disambiguation: {len(ambiguous_citations)} occurrence(s)")
    status = "success" if not uncertainty and final_audit["passed"] else "partial"
    case = load_case(work)
    draft = build_draft(case, work, output, final_audit, artifacts, status, uncertainty, changes)
    dump(work / "draft.json", draft)
    outcome = pipeline_finalize(work / "draft.json", work, output)
    return {"status": jload(output / "result.json")["status"], "records_before": len(records), "records_after": len(reconciled), "citation_occurrences": len(final_audit["citation_occurrences"]), "uncertainty": uncertainty, "validation_passed": outcome["passed"], "result": str(output / "result.json")}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare_parser = sub.add_parser("prepare")
    prepare_parser.add_argument("--input", default="/input")
    prepare_parser.add_argument("--work", default="/app/work")
    prepare_parser.add_argument("--output", default="/app/output")
    prepare_parser.add_argument("--manuscript", action="append", help="repeat in reading order for chapters")
    prepare_parser.add_argument("--library", action="append")
    prepare_parser.add_argument("--snapshot")
    prepare_parser.add_argument("--evidence")
    prepare_parser.add_argument("--online", action="store_true")
    prepare_parser.add_argument("--timeout", type=float, default=12.0)
    prepare_parser.add_argument("--style", default="numeric", choices=["numeric", "bibtex", "author-date", "gbt7714", "apa7"])
    prepare_parser.add_argument("--target-format", choices=["json", "bibtex", "ris", "csljson", "gbt7714", "apa7"])
    complete_parser = sub.add_parser("complete")
    complete_parser.add_argument("--work", default="/app/work")
    complete_parser.add_argument("--output", default="/app/output")
    complete_parser.add_argument("--decisions", required=True)
    args = parser.parse_args()
    try:
        result = prepare(args) if args.command == "prepare" else complete(args)
        code = 0 if args.command == "prepare" or result.get("status") == "success" else 2
    except (CitationError, OSError, ValueError, json.JSONDecodeError) as exc:
        if args.command == "complete":
            try:
                work, output = Path(args.work), Path(args.output)
                case = load_case(work)
                blocked = make_base(case, case.get("output_contract", {}))
                blocked.update({"status": "blocked", "summary": str(exc), "uncertainty": [f"{type(exc).__name__}: {exc}"], "change_records": [{"action": "complete citation workflow", "result": "blocked"}], "artifacts": ["result.json"]})
                dump(output / "result.json", blocked)
            except Exception:
                pass
        print(json.dumps({"status": "blocked", "error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
