#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evidence-preserving Harbor pipeline for reference-citation-management.

Commands: inspect, validate, finalize, selftest. Validation failures return 2.
Only /app/output is the runtime deliverable boundary; runtime RIS files must
never be copied into the Skill submission directory.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True
from citation_core import CitationError, build_audit, metadata_delta

DOMAIN = "reference-citation-management"
REQUIRED_ARTIFACTS = ["manuscript_revised.md", "references_reconciled.json", "citation_audit.json", "duplicate_candidates.json", "evidence_registry.json", "change_diff.md"]
REQUIRED_ITEM_FIELDS = ["claim", "source_id", "paragraph_id", "location", "quote", "status"]
ALLOWED_STATUS = {"reported", "inferred", "not_reported", "conflict", "unverified", "partial", "success", "blocked"}
TEXT_EXT = {".txt", ".md", ".json", ".csv", ".tsv", ".xml", ".html", ".htm", ".tex", ".bib", ".ris", ".enw", ".ciw", ".nbib", ".yaml", ".yml"}
MAX_FILE_BYTES = 30 * 1024 * 1024


def jdump(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def jload(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def norm(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "")).casefold()


def sha256_file(path: Path) -> str:
    import hashlib
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def flatten_json(value: Any, out: list[str]) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            out.append(str(key))
            flatten_json(child, out)
    elif isinstance(value, list):
        for child in value:
            flatten_json(child, out)
    elif value is not None:
        out.append(str(value))


def read_pdf(path: Path) -> tuple[list[str], list[str]]:
    try:
        import fitz  # type: ignore
        doc = fitz.open(str(path))
        pages = [page.get_text("text") for page in doc]
        doc.close()
        if any(page.strip() for page in pages):
            return pages, []
        return pages, [f"{path.name}: PDF has no extractable text layer; OCR or an honest blocked state is required."]
    except Exception as exc:
        warning = "PyMuPDF unavailable or failed: " + type(exc).__name__
    executable = shutil.which("pdftotext")
    if executable:
        try:
            proc = subprocess.run([executable, "-layout", str(path), "-"], capture_output=True, text=True, timeout=60, check=False)
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.split("\f"), []
            return [], [warning, f"{path.name}: pdftotext produced no usable text."]
        except Exception as exc:
            return [], [warning, "pdftotext failed: " + type(exc).__name__]
    return [], [warning, f"{path.name}: no PDF text extractor available."]


def read_text_file(path: Path) -> tuple[list[str], list[str]]:
    raw = path.read_text(encoding="utf-8-sig", errors="strict")
    if path.suffix.lower() == ".json":
        try:
            parts: list[str] = []
            flatten_json(json.loads(raw), parts)
            return ["\n".join(parts)], []
        except json.JSONDecodeError:
            pass
    return [raw], []


def make_source_blocks(source_id: str, pages: list[str]) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for page_no, text in enumerate(pages, 1):
        para_matches = list(re.finditer(r".+?(?:\n\s*\n+|\Z)", text, re.S))
        para_no = 0
        for match in para_matches:
            clean = match.group(0).strip()
            if not clean:
                continue
            para_no += 1
            leading = len(match.group(0)) - len(match.group(0).lstrip())
            blocks.append({
                "source_id": source_id, "paragraph_id": f"page{page_no:04d}-p{para_no:04d}", "page": page_no,
                "section": "", "text": clean, "char_start": match.start() + leading,
                "char_end": match.start() + leading + len(clean),
            })
    return blocks


def contract_fields(contract: Any) -> dict[str, Any]:
    if not isinstance(contract, dict):
        return {}
    fields = contract.get("fields", contract)
    if not isinstance(fields, dict):
        return {}
    return {key: value for key, value in fields.items() if key not in {"required", "additionalProperties", "description", "title", "type"}}


def default_for_schema(schema: Any) -> Any:
    if not isinstance(schema, dict):
        return schema if schema is not None else ""
    if "default" in schema:
        return schema["default"]
    kind = schema.get("type")
    if kind == "array":
        return []
    if kind == "object":
        return {}
    if kind in {"number", "integer"}:
        return 0
    if kind == "boolean":
        return False
    return ""


def value_matches_schema(value: Any, schema: Any) -> bool:
    if not isinstance(schema, dict):
        return value is not None
    if "enum" in schema and value not in schema["enum"]:
        return False
    kind = schema.get("type")
    valid = True
    if kind == "string":
        valid = isinstance(value, str) and (bool(value.strip()) or schema.get("minLength") == 0)
    elif kind == "array":
        valid = isinstance(value, list)
        if valid and "minItems" in schema:
            valid = len(value) >= int(schema["minItems"])
    elif kind == "object":
        valid = isinstance(value, dict)
    elif kind == "integer":
        valid = isinstance(value, int) and not isinstance(value, bool)
    elif kind == "number":
        valid = isinstance(value, (int, float)) and not isinstance(value, bool)
    elif kind == "boolean":
        valid = isinstance(value, bool)
    elif kind == "null":
        valid = value is None
    return valid


def make_base(case: dict[str, Any], contract: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "case_id": case.get("case_id", case.get("id", "unknown")), "domain": DOMAIN, "status": "partial",
        "sources": [], "uncertainty": [], "change_records": [], "artifacts": [], "output_contract": contract,
    }
    for key, schema in contract_fields(contract).items():
        base.setdefault(key, default_for_schema(schema))
    return base


def original_input_root(work_dir: Path) -> Path | None:
    fixed = Path("/input")
    if fixed.is_dir():
        return fixed
    manifest_path = work_dir / "manifest.json"
    if manifest_path.is_file():
        value = jload(manifest_path).get("input_dir")
        if value and Path(value).is_dir():
            return Path(value)
    return None


def original_case_path(work_dir: Path) -> Path | None:
    root = original_input_root(work_dir)
    if root and (root / "case.json").is_file():
        return root / "case.json"
    return None


def load_case(work_dir: Path) -> dict[str, Any]:
    original = original_case_path(work_dir)
    if original:
        return jload(original)
    return {}


def discover(input_dir: Path, work_dir: Path, output_dir: Path) -> dict[str, Any]:
    if not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory does not exist: {input_dir}")
    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"
    case = jload(case_path) if case_path.is_file() else {}
    task = task_path.read_text(encoding="utf-8-sig", errors="strict") if task_path.is_file() else ""
    blocks: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    uncertainties: list[str] = []
    if not case_path.is_file():
        uncertainties.append("case.json was not found; case_id and output contract cannot be confirmed.")
    if not task.strip():
        uncertainties.append("task.md was empty or missing; do not infer hidden task requirements.")
    candidates = sorted(path for path in input_dir.rglob("*") if path.is_file() and not path.is_symlink())
    for path in candidates:
        if path in {case_path, task_path}:
            continue
        size = path.stat().st_size
        rel = path.relative_to(input_dir).as_posix()
        file_info: dict[str, Any] = {"path": rel, "bytes": size, "sha256": sha256_file(path)}
        if size > MAX_FILE_BYTES:
            file_info["kind"] = "oversize-unparsed"
            files.append(file_info)
            uncertainties.append(f"Oversize input not parsed: {rel}")
            continue
        try:
            if path.suffix.lower() == ".pdf":
                pages, warnings = read_pdf(path)
            elif path.suffix.lower() in TEXT_EXT:
                pages, warnings = read_text_file(path)
            else:
                file_info["kind"] = "unparsed-binary"
                files.append(file_info)
                uncertainties.append(f"Binary file not parsed: {rel}")
                continue
        except (UnicodeDecodeError, OSError) as exc:
            file_info["kind"] = "read-failed"
            files.append(file_info)
            uncertainties.append(f"Could not read {rel}: {type(exc).__name__}")
            continue
        uncertainties.extend(warnings)
        blocks.extend(make_source_blocks(rel, pages))
        file_info.update({"kind": "parsed", "pages": len(pages)})
        files.append(file_info)
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    jdump(work_dir / "source_blocks.json", blocks)
    jdump(work_dir / "case_snapshot.json", case)
    jdump(work_dir / "manifest.json", {"input_dir": str(input_dir.resolve()), "files": files, "block_count": len(blocks), "case_keys": sorted(case.keys())})
    (work_dir / "task.md").write_text(task, encoding="utf-8")
    base = make_base(case, case.get("output_contract", {}))
    base["status"] = "partial"
    base["sources"] = [{"source_id": block["source_id"], "paragraph_id": block["paragraph_id"], "location": f"page {block['page']}"} for block in blocks[:100]]
    base["uncertainty"] = sorted(set(uncertainties + ["Awaiting actual case analysis; this is an early partial result."]))
    base["change_records"] = [{"step": "inspect", "action": "discover, hash, and index real inputs", "result": "partial"}]
    base["artifacts"] = ["result.json"]
    ensure_safe_output_target(output_dir / "result.json", output_dir)
    jdump(output_dir / "result.json", base)
    return {"files": len(files), "blocks": len(blocks), "output": str(output_dir / "result.json"), "status": "partial"}


def safe_relative_path(value: Any) -> bool:
    path = Path(str(value))
    return bool(str(value)) and not path.is_absolute() and ".." not in path.parts and str(value) != "result.json"


def ensure_safe_output_target(target: Path, output_dir: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    output_root = output_dir.resolve()
    resolved_target = target.resolve()
    try:
        resolved_target.relative_to(output_root)
    except ValueError as exc:
        raise ValueError(f"Artifact resolves outside output directory: {target}") from exc
    if target.is_symlink():
        raise ValueError(f"Refusing to overwrite symlink: {target}")
    if target.exists() and target.stat().st_nlink > 1:
        raise ValueError(f"Refusing to overwrite hardlinked artifact: {target}")


def domain_audit_from_draft(draft: dict[str, Any]) -> dict[str, Any]:
    artifacts = draft.get("artifacts", {})
    if isinstance(artifacts, dict) and isinstance(artifacts.get("citation_audit.json"), dict):
        return artifacts["citation_audit.json"]
    return {}


def original_source_text(work_dir: Path, source_id: Any) -> str:
    root = original_input_root(work_dir)
    relative = Path(str(source_id))
    if not root or relative.is_absolute() or ".." in relative.parts:
        raise CitationError(f"Invalid original source anchor: {source_id}")
    path = (root / relative).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError as exc:
        raise CitationError(f"Source escapes original input root: {source_id}") from exc
    if not path.is_file():
        raise CitationError(f"Original source not found: {source_id}")
    if path.suffix.lower() == ".pdf":
        pages, warnings = read_pdf(path)
        if warnings and not pages:
            raise CitationError("; ".join(warnings))
        return "\n".join(pages)
    pages, _ = read_text_file(path)
    return "\n".join(pages)


def original_blocks(work_dir: Path) -> list[dict[str, Any]]:
    root = original_input_root(work_dir)
    if not root:
        return []
    blocks: list[dict[str, Any]] = []
    for path in sorted(candidate for candidate in root.rglob("*") if candidate.is_file() and not candidate.is_symlink()):
        if path.name in {"case.json", "task.md"} or path.stat().st_size > MAX_FILE_BYTES:
            continue
        if path.suffix.lower() == ".pdf":
            pages, _ = read_pdf(path)
        elif path.suffix.lower() in TEXT_EXT:
            pages, _ = read_text_file(path)
        else:
            continue
        blocks.extend(make_source_blocks(path.relative_to(root).as_posix(), pages))
    return blocks


def validate_source_bound_evidence(audit: dict[str, Any], artifacts: dict[str, Any], add: Any) -> None:
    registry = artifacts.get("evidence_registry.json")
    sources: dict[str, dict[str, Any]] = {}
    add("evidence_registry_object", isinstance(registry, dict) and isinstance(registry.get("sources"), list))
    if isinstance(registry, dict) and isinstance(registry.get("sources"), list):
        for index, source in enumerate(registry["sources"]):
            if not isinstance(source, dict) or not source.get("source_id"):
                add(f"evidence_source[{index}].valid", False, "source_id required")
                continue
            source_id = str(source["source_id"])
            text = source.get("text", source.get("raw", ""))
            valid = source_id not in sources and source.get("independent") is True and bool(source.get("retrieved_at")) and isinstance(text, str) and bool(text.strip())
            add(f"evidence_source[{index}].provenance", valid, source_id)
            if valid:
                sources[source_id] = source
    for occurrence in audit.get("citation_occurrences", []):
        status = str(occurrence.get("support_status", "unverified"))
        if status == "unverified":
            continue
        source = sources.get(str(occurrence.get("source_id", "")))
        add(f"support[{occurrence['occurrence_id']}].registered_source", source is not None, str(occurrence.get("source_id", "")))
        if source:
            text = source.get("text", source.get("raw", ""))
            add(f"support[{occurrence['occurrence_id']}].quote_in_source", norm(occurrence.get("evidence_quote")) in norm(text), "quote must occur verbatim in the declared independent source")
    reconciled = artifacts.get("references_reconciled.json", {})
    final_records = reconciled.get("records", []) if isinstance(reconciled, dict) else []
    record_by_id = {str(record.get("id")): record for record in final_records if isinstance(record, dict)}
    for index, verification in enumerate(audit.get("metadata_verification", [])):
        if verification.get("status") != "match":
            continue
        source = sources.get(str(verification.get("source_id", "")))
        metadata = source.get("metadata") if source else None
        final_record = record_by_id.get(str(verification.get("record_id", "")))
        add(f"metadata[{index}].registered_record", isinstance(metadata, dict) and isinstance(final_record, dict), str(verification.get("source_id", "")))
        if isinstance(metadata, dict) and isinstance(final_record, dict):
            try:
                deltas, uncompared = metadata_delta(final_record, metadata)
                add(f"metadata[{index}].source_bound_fields", not deltas, str(deltas))
            except (KeyError, TypeError, AttributeError) as exc:
                add(f"metadata[{index}].source_bound_fields", False, str(exc))
    redline = artifacts.get("change_diff.md")
    add("change_diff_present", isinstance(redline, str) and bool(redline.strip()), "editable before/after diff required")


def validate(draft_path: Path, work_dir: Path, output_dir: Path) -> dict[str, Any]:
    draft = jload(draft_path)
    if not isinstance(draft, dict):
        raise ValueError("Draft must be a JSON object")
    blocks = original_blocks(work_dir)
    case = load_case(work_dir)
    result = make_base(case, case.get("output_contract", {}))
    result.update(draft)
    checks: list[dict[str, Any]] = []

    def add(name: str, passed: bool, detail: str = "") -> None:
        checks.append({"name": name, "pass": bool(passed), "detail": detail})

    for field in ("case_id", "status", "sources", "uncertainty", "change_records", "artifacts"):
        add("required_field:" + field, field in draft, "missing from Agent draft; defaults do not discharge this requirement")
    add("status_enum", result.get("status") in {"success", "partial", "blocked"}, str(result.get("status")))
    expected_case_id = case.get("case_id", case.get("id"))
    add("case_confirmed", original_case_path(work_dir) is not None and expected_case_id not in {None, "unknown"}, "original input case.json is required; writable snapshots are not authoritative")
    if expected_case_id is not None:
        add("case_id_match", result.get("case_id") == expected_case_id, f"expected={expected_case_id}")
    original_contract = case.get("output_contract", {})
    add("output_contract_unchanged", result.get("output_contract") == original_contract, "draft may not replace the original contract")
    for field, schema in contract_fields(original_contract).items():
        add("output_contract_field:" + field, field in draft, "missing from Agent draft; schema defaults are not results")
        if field in draft:
            add("output_contract_type:" + field, value_matches_schema(draft[field], schema), f"value does not satisfy declared schema: {schema}")
    add("sources_nonempty", isinstance(draft.get("sources"), list) and bool(draft.get("sources")), "at least one actual input source anchor required")
    add("uncertainty_is_list", isinstance(draft.get("uncertainty"), list), "expected list, empty only when no known uncertainty")
    changes = draft.get("change_records")
    add("change_records_nonempty", isinstance(changes, list) and bool(changes), "actual processing actions required")
    if isinstance(changes, list):
        for index, change in enumerate(changes):
            add(f"change_record[{index}]_structured", isinstance(change, dict) and bool(change.get("action")) and bool(change.get("result") or change.get("outcome")), "action and result/outcome required")
    add("original_evidence_index", bool(blocks), "evidence anchors must be recomputed from original inputs")
    block_by_anchor = {(block.get("source_id"), block.get("paragraph_id")): block for block in blocks}
    for index, source in enumerate(draft.get("sources", []) if isinstance(draft.get("sources"), list) else []):
        anchor = (source.get("source_id"), source.get("paragraph_id")) if isinstance(source, dict) else (None, None)
        add(f"source[{index}].anchor_exists", anchor in block_by_anchor, str(anchor))
    items = draft.get("items", [])
    source_text_cache: dict[str, str] = {}
    add("evidence_items_present", isinstance(items, list) and bool(items), "at least one real evidence item; do not duplicate items to meet a quota")
    for index, item in enumerate(items if isinstance(items, list) else []):
        if not isinstance(item, dict):
            add(f"item[{index}].object", False, "expected object")
            continue
        for field in REQUIRED_ITEM_FIELDS:
            add(f"item[{index}].{field}", bool(item.get(field)), "missing or empty")
        add(f"item[{index}].status", str(item.get("status", "")).lower() in ALLOWED_STATUS, str(item.get("status")))
        anchor = (item.get("source_id"), item.get("paragraph_id"))
        block = block_by_anchor.get(anchor)
        add(f"item[{index}].anchor_exists", block is not None, str(anchor))
        if block:
            add(f"item[{index}].quote_at_anchor", norm(item.get("quote")) in norm(block.get("text")), "quote must occur in the declared source block")
        try:
            source_key = str(item.get("source_id"))
            if source_key not in source_text_cache:
                source_text_cache[source_key] = original_source_text(work_dir, item.get("source_id"))
            add(f"item[{index}].quote_in_original_input", norm(item.get("quote")) in norm(source_text_cache[source_key]), "quote must survive direct reread of the original input, not a writable work snapshot")
        except (CitationError, OSError, UnicodeDecodeError) as exc:
            add(f"item[{index}].quote_in_original_input", False, str(exc))
    artifacts = draft.get("artifacts", {})
    add("artifacts_mapping", isinstance(artifacts, dict) and bool(artifacts), "relative output paths mapped to text or JSON objects")
    if isinstance(artifacts, dict):
        for name in REQUIRED_ARTIFACTS:
            add("required_artifact:" + name, name in artifacts, "missing")
        for name in artifacts:
            add("safe_artifact_path:" + str(name), safe_relative_path(name), "absolute, parent traversal, and result.json are forbidden")
        manuscript = artifacts.get("manuscript_revised.md")
        add("manuscript_nonempty", isinstance(manuscript, str) and bool(manuscript.strip()), "real editable manuscript text required")
        reconciled = artifacts.get("references_reconciled.json")
        add("reconciled_records_shape", isinstance(reconciled, dict) and isinstance(reconciled.get("records"), list), "records list required")
        add("duplicate_candidates_shape", isinstance(artifacts.get("duplicate_candidates.json"), list), "candidate list required")
    domain_audit = domain_audit_from_draft(draft)
    add("domain_audit_present", bool(domain_audit), "citation_audit.json must contain the specialist audit object")
    if domain_audit:
        issues = domain_audit.get("issues", [])
        structural_errors = [issue for issue in issues if isinstance(issue, dict) and str(issue.get("severity", "")).lower() == "error"] if isinstance(issues, list) else [True]
        add("domain_audit_passed", domain_audit.get("passed") is True and not structural_errors, "declared structural errors remain")
        records = domain_audit.get("records", [])
        record_ids = [record.get("id") for record in records if isinstance(record, dict)] if isinstance(records, list) else []
        add("domain_records_present", bool(record_ids) and all(record_ids) and len(record_ids) == len(set(record_ids)), "nonempty unique final record IDs required")
        reconciled_records = reconciled.get("records", []) if isinstance(reconciled, dict) else []
        add("audit_records_match_artifact", records == reconciled_records, "audit and reconciled artifact must contain the same full records")
        try:
            actual_audit = build_audit(manuscript, reconciled_records, "delivered-manuscript")
            actual_errors = [issue for issue in actual_audit["issues"] if str(issue.get("severity", "")).lower() == "error"]
            add("delivered_audit_recomputed", not actual_errors, json.dumps(actual_errors, ensure_ascii=False))
            ambiguous_identities = [issue for issue in actual_audit["issues"] if issue.get("code") == "ambiguous_author_date"]
            add("citation_identity_unique", not ambiguous_identities, "Ambiguous author-year citations must be disambiguated before success")
            signature_fields = ("occurrence_id", "kind", "marker", "start", "end", "claim_text", "record_ids")
            actual_signatures = [{field: item.get(field) for field in signature_fields} for item in actual_audit["citation_occurrences"]]
            supplied_signatures = [{field: item.get(field) for field in signature_fields} for item in domain_audit.get("citation_occurrences", [])]
            add("audit_occurrences_match_delivered", actual_signatures == supplied_signatures, "citation markers, contexts, positions, and record links must be recomputed from delivered manuscript")
            candidate_artifact = artifacts.get("duplicate_candidates.json", [])
            candidates_valid = isinstance(candidate_artifact, list) and all(isinstance(item, dict) and item.get("candidate_id") and isinstance(item.get("record_ids"), list) and isinstance(item.get("reasons"), list) for item in candidate_artifact)
            add("duplicate_candidates_valid", candidates_valid, "each candidate needs candidate_id, record_ids, and reasons")
            if candidates_valid:
                supplied_candidate_ids = {item["candidate_id"] for item in candidate_artifact}
                actual_candidate_ids = {item["candidate_id"] for item in actual_audit["duplicate_candidates"]}
                add("duplicate_candidates_cover_delivered", actual_candidate_ids.issubset(supplied_candidate_ids), "initial candidates for absorbed IDs may be retained, but all final candidates must be covered")
        except (CitationError, TypeError, ValueError) as exc:
            add("delivered_audit_recomputed", False, f"{type(exc).__name__}: {exc}")
        occurrences = domain_audit.get("citation_occurrences", [])
        occurrence_ids = [item.get("occurrence_id") for item in occurrences if isinstance(item, dict)] if isinstance(occurrences, list) else []
        add("citation_occurrence_ids_unique", len(occurrence_ids) == len(occurrences) and all(occurrence_ids) and len(occurrence_ids) == len(set(occurrence_ids)), "nonempty unique occurrence IDs required")
        add("citation_occurrences_present", isinstance(occurrences, list) and bool(occurrences), "success requires actual reviewed citation occurrences")
        allowed_support = {"supported", "partially_supported", "unsupported"}
        for index, occurrence in enumerate(occurrences if isinstance(occurrences, list) else []):
            if not isinstance(occurrence, dict):
                add(f"citation[{index}].object", False, "expected object")
                continue
            status = occurrence.get("support_status")
            add(f"citation[{index}].support_status", status in allowed_support, str(status))
            for field in ("evidence_quote", "evidence_location", "source_id", "rationale"):
                add(f"citation[{index}].{field}", bool(str(occurrence.get(field, "")).strip()), "required for a resolved support verdict")
        metadata = domain_audit.get("metadata_verification")
        add("metadata_verification_present", isinstance(metadata, list), "independent metadata snapshot comparison required for success")
        if isinstance(metadata, list):
            metadata_ids = [item.get("record_id") for item in metadata if isinstance(item, dict)]
            add("metadata_unique_ids", len(metadata_ids) == len(metadata) and len(metadata_ids) == len(set(metadata_ids)), "one comparison per record required")
            add("metadata_coverage", set(metadata_ids) == set(record_ids), f"metadata IDs must exactly equal final record IDs: {set(metadata_ids) ^ set(record_ids)}")
            for index, item in enumerate(metadata):
                if not isinstance(item, dict):
                    add(f"metadata[{index}].object", False, "expected object")
                    continue
                add(f"metadata[{index}].match", item.get("status") == "match", str(item.get("status")))
                add(f"metadata[{index}].provenance", bool(item.get("source_id") and item.get("retrieved_at")), "source_id and retrieved_at required")
                add(f"metadata[{index}].field_evidence", isinstance(item.get("field_deltas"), list) and isinstance(item.get("uncompared_fields"), list), "field comparison evidence required")
    validate_source_bound_evidence(domain_audit, artifacts, add)
    passed = all(check["pass"] for check in checks)
    report = {
        "domain": DOMAIN, "passed": passed, "check_count": len(checks), "checks": checks,
        "note": "Local schema, evidence, and citation checks only; this is not an official score or platform dry-run.",
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    ensure_safe_output_target(output_dir / "validation_report.json", output_dir)
    jdump(output_dir / "validation_report.json", report)
    jdump(work_dir / "validation_report.json", report)
    return report


def finalize(draft_path: Path, work_dir: Path, output_dir: Path) -> dict[str, Any]:
    draft = jload(draft_path)
    case = load_case(work_dir)
    report = validate(draft_path, work_dir, output_dir)
    result = make_base(case, case.get("output_contract", {}))
    result.update(draft)
    result["output_contract"] = case.get("output_contract", {})
    if case.get("case_id", case.get("id")) is not None:
        result["case_id"] = case.get("case_id", case.get("id"))
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for rel, content in draft.get("artifacts", {}).items():
        if not safe_relative_path(rel):
            continue
        rel_path = Path(str(rel))
        target = output_dir / rel_path
        ensure_safe_output_target(target, output_dir)
        if isinstance(content, (dict, list)):
            jdump(target, content)
        else:
            target.write_text(str(content), encoding="utf-8")
        written.append(rel_path.as_posix())
    result["artifacts"] = sorted(set(written + ["result.json", "validation_report.json"]))
    result["validation"] = report
    if not report["passed"]:
        if result.get("status") == "success":
            result["status"] = "partial"
            result.setdefault("uncertainty", []).append("Validation did not fully pass; status downgraded from success to partial.")
    elif result.get("status") != "success":
        # A fully checked draft may still be explicitly partial because of a documented scope boundary.
        result.setdefault("uncertainty", []).append("Validation passed, but status remains non-success as declared by the Agent.")
    ensure_safe_output_target(output_dir / "result.json", output_dir)
    jdump(output_dir / "result.json", result)
    actual = {path.relative_to(output_dir).as_posix() for path in output_dir.rglob("*") if path.is_file()}
    missing = sorted(set(result["artifacts"]) - actual)
    return {"result": str(output_dir / "result.json"), "artifacts": result["artifacts"], "passed": report["passed"] and not missing, "missing": missing}


def selftest() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="skill-selftest-") as tmp:
        root = Path(tmp)
        inp, work, out = root / "input", root / "work", root / "output"
        inp.mkdir()
        case = {"case_id": "SYNTHETIC-EXAMPLE", "output_contract": {"main_result": {"type": "string"}, "required": ["main_result"]}}
        (inp / "case.json").write_text(json.dumps(case), encoding="utf-8")
        (inp / "task.md").write_text("Synthetic self-test only.\n", encoding="utf-8")
        (inp / "sample.md").write_text("Example only. Condition A improved accuracy by 3 percent.\n", encoding="utf-8")
        discover(inp, work, out)
        final_record = {"id": "synthetic-a", "original_number": 1, "title": "Synthetic Study", "authors": ["Example, Alice"], "year": "2024"}
        revised_text = "Synthetic claim [1].\n\n## References\n[1] Example, Alice. Synthetic Study[J]. 2024.\n"
        audit = build_audit(revised_text, [final_record], "synthetic-delivered-manuscript")
        audit["citation_occurrences"][0].update({"support_status": "supported", "evidence_quote": "Condition A improved accuracy by 3 percent.", "evidence_location": "sample.md:1", "source_id": "sample.md", "rationale": "Direct synthetic evidence."})
        audit["metadata_verification"] = [{"record_id": "synthetic-a", "status": "match", "source_id": "synthetic-independent-source", "source_url": "https://example.invalid/synthetic", "retrieved_at": "synthetic-example", "field_deltas": [], "uncompared_fields": []}]
        artifacts = {
            "manuscript_revised.md": revised_text,
            "references_reconciled.json": {"records": [final_record]}, "citation_audit.json": audit, "duplicate_candidates.json": [],
            "evidence_registry.json": {"sources": [
                {"source_id": "sample.md", "retrieved_at": "synthetic-example", "independent": True, "raw": "Condition A improved accuracy by 3 percent."},
                {"source_id": "synthetic-independent-source", "retrieved_at": "synthetic-example", "independent": True, "raw": "Synthetic metadata", "metadata": dict(final_record)}
            ]},
            "change_diff.md": "# Change diff\n\nSynthetic selftest change.\n",
        }
        draft = {
            "case_id": "SYNTHETIC-EXAMPLE", "status": "success", "summary": "Synthetic self-test only.", "main_result": "synthetic",
            "sources": [{"source_id": "sample.md", "paragraph_id": "page0001-p0001", "location": "synthetic"}],
            "uncertainty": [], "change_records": [{"step": "selftest", "action": "synthetic smoke test", "result": "success"}],
            "items": [{"claim": "Example only.", "source_id": "sample.md", "paragraph_id": "page0001-p0001", "location": "sample.md:1", "quote": "Condition A improved accuracy by 3 percent.", "status": "reported"}],
            "artifacts": artifacts,
        }
        draft_path = work / "draft.json"
        jdump(draft_path, draft)
        outcome = finalize(draft_path, work, out)
        assert outcome["passed"], [check for check in jload(out / "validation_report.json")["checks"] if not check["pass"]]
        result = jload(out / "result.json")
        assert result["case_id"] == "SYNTHETIC-EXAMPLE" and result["main_result"] == "synthetic"
        assert "result.json" in result["artifacts"]
        return {"selftest": "passed", "synthetic_only": True, "checks": ["inspect", "contract", "evidence_anchor", "domain_gate", "finalize"]}


def main() -> int:
    parser = argparse.ArgumentParser(description=DOMAIN + " evidence-preserving pipeline")
    sub = parser.add_subparsers(dest="command", required=True)
    inspect_parser = sub.add_parser("inspect")
    inspect_parser.add_argument("--input", default="/input")
    inspect_parser.add_argument("--work", default="/app/work")
    inspect_parser.add_argument("--output", default="/app/output")
    for command in ("validate", "finalize"):
        child = sub.add_parser(command)
        child.add_argument("--draft", required=True)
        child.add_argument("--work", default="/app/work")
        child.add_argument("--output", default="/app/output")
    sub.add_parser("selftest")
    args = parser.parse_args()
    try:
        if args.command == "inspect":
            result, code = discover(Path(args.input), Path(args.work), Path(args.output)), 0
        elif args.command == "validate":
            report = validate(Path(args.draft), Path(args.work), Path(args.output))
            result, code = report, 0 if report["passed"] else 2
        elif args.command == "finalize":
            result = finalize(Path(args.draft), Path(args.work), Path(args.output))
            code = 0 if result["passed"] else 2
        else:
            result, code = selftest(), 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"passed": False, "error": type(exc).__name__, "message": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
