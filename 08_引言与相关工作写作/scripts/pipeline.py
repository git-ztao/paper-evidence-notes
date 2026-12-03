#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Inspectable, fail-closed runtime for introduction-related-work.

Commands: inspect, validate, finalize, selftest, demo.
All paths are explicit. Failures return nonzero while preserving result.json.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path
from typing import Any, Optional
from xml.etree import ElementTree as ET

DOMAIN = "introduction-related-work"
VERSION = "3.0.0"
WORK_MATRIX = "related_work_matrix.json"
WORK_GAP = "gap_and_contribution_map.json"
WORK_EVIDENCE = "evidence_map.json"
WORK_DRAFT = "introduction_draft.md"
FINAL_DRAFT = "introduction_related_work.md"
REQUIRED_WORK = [WORK_MATRIX, WORK_GAP, WORK_EVIDENCE, WORK_DRAFT]
DELIVERABLES = [
    FINAL_DRAFT, WORK_DRAFT, WORK_MATRIX, WORK_GAP, WORK_EVIDENCE,
    "references.md", "citation_map.json", "validation_report.json", "domain_report.json", "result.json",
]
TEXT_EXT = {".txt", ".md", ".json", ".csv", ".tsv", ".xml", ".html", ".htm",
            ".tex", ".bib", ".yaml", ".yml", ".log", ".ris"}
MAX_INPUT_BYTES = 30 * 1024 * 1024


def jdump(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def text_dump(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    temporary.replace(path)


def jload(path: Path, default: Any = None, strict: bool = False) -> Any:
    try:
        if not path.is_file():
            if strict:
                raise ValueError("required JSON file not found: %s" % path)
            return default
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        if strict:
            raise
        return default


def load_specialist():
    path = Path(__file__).with_name("specialist.py")
    spec = importlib.util.spec_from_file_location("_domain_gate_v3", str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load specialist.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def flatten_json(value: Any, out: list[str], path: str = "$") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            flatten_json(child, out, path + "." + str(key))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            flatten_json(child, out, path + "[%d]" % i)
    elif value is not None:
        out.append(path + ": " + str(value))


def read_pdf(path: Path) -> tuple[list[str], list[str]]:
    warnings: list[str] = []
    try:
        import fitz  # type: ignore
        document = fitz.open(str(path))
        try:
            pages = [page.get_text("text") for page in document]
        finally:
            document.close()
        if any(page.strip() for page in pages):
            return pages, []
        warnings.append("PDF has no extractable text layer; OCR or manual transcription is required.")
    except Exception as exc:
        warnings.append("PyMuPDF unavailable or failed: " + type(exc).__name__)
    executable = shutil.which("pdftotext")
    if executable:
        try:
            process = subprocess.run([executable, "-layout", str(path), "-"], capture_output=True,
                                     text=True, timeout=60, check=False)
            if process.returncode == 0 and process.stdout.strip():
                return process.stdout.split("\f"), warnings
            warnings.append("pdftotext produced no usable text.")
        except Exception as exc:
            warnings.append("pdftotext failed: " + type(exc).__name__)
    else:
        warnings.append("No PDF text extractor available.")
    return [], warnings


def read_docx(path: Path) -> tuple[list[str], list[str]]:
    try:
        with zipfile.ZipFile(path) as archive:
            xml = archive.read("word/document.xml")
        root = ET.fromstring(xml)
        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paragraphs = []
        for paragraph in root.iter(namespace + "p"):
            text = "".join(node.text or "" for node in paragraph.iter(namespace + "t"))
            if text.strip():
                paragraphs.append(text)
        return ["\n\n".join(paragraphs)], [] if paragraphs else ["DOCX contains no extractable paragraphs."]
    except Exception as exc:
        return [], ["DOCX extraction failed: %s" % type(exc).__name__]


def read_text_file(path: Path) -> tuple[list[str], list[str]]:
    try:
        raw = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return [], ["Non-UTF-8 input skipped: " + path.name]
    except Exception as exc:
        return [], ["Unreadable input (%s): %s" % (type(exc).__name__, path.name)]
    if path.suffix.lower() == ".json":
        try:
            parts: list[str] = []
            flatten_json(json.loads(raw), parts)
            return ["\n\n".join(parts)], []
        except Exception:
            return [], ["Invalid JSON material skipped: " + path.name]
    return [raw], []


def make_base(case: dict) -> dict:
    contract = case.get("output_contract", {})
    base = {"case_id": case.get("case_id", case.get("id", "unknown")), "domain": DOMAIN,
            "status": "partial", "sources": [], "uncertainty": [], "change_records": [],
            "artifacts": [], "output_contract": copy.deepcopy(contract)}
    if isinstance(contract, dict):
        for key, value in contract.items():
            base[key] = copy.deepcopy(value)
    return base


def discover(input_dir: Path, work_dir: Path, output_dir: Path) -> dict:
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    case_path, task_path = input_dir / "case.json", input_dir / "task.md"
    uncertainties: list[str] = []
    blocking_uncertainties: list[str] = []
    case = jload(case_path, {})
    if not isinstance(case, dict):
        uncertainties.append("case.json is not a JSON object; case metadata remain unknown.")
        case = {}
    if case_path.is_file() and not case:
        uncertainties.append("case.json is missing required metadata or could not be parsed.")
    if not case_path.is_file():
        uncertainties.append("case.json not found; case_id and output_contract cannot be verified.")
    try:
        task = task_path.read_bytes().decode("utf-8") if task_path.is_file() else ""
    except Exception as exc:
        task = ""
        uncertainties.append("task.md unreadable: " + type(exc).__name__)
    if not task.strip():
        uncertainties.append("task.md missing or empty; do not infer hidden requirements.")

    blocks: list[dict] = []
    files: list[dict] = []
    candidates: list[Path] = []
    if input_dir.is_dir():
        try:
            candidates = sorted(input_dir.rglob("*"))
        except Exception as exc:
            uncertainties.append("Input enumeration failed: " + type(exc).__name__)
    else:
        uncertainties.append("Input directory is missing: %s" % input_dir)
    for path in candidates:
        if path in (case_path, task_path):
            continue
        rel = str(path.relative_to(input_dir)).replace("\\", "/")
        if path.is_symlink():
            files.append({"path": rel, "kind": "skipped-symlink"})
            uncertainties.append("Symbolic-link input skipped: " + rel)
            continue
        if not path.is_file():
            continue
        try:
            size = path.stat().st_size
            if size > MAX_INPUT_BYTES:
                files.append({"path": rel, "kind": "skipped-oversize", "bytes": size})
                uncertainties.append("Oversized input skipped: " + rel)
                continue
            suffix = path.suffix.lower()
            if suffix == ".pdf":
                pages, warnings = read_pdf(path)
            elif suffix == ".docx":
                pages, warnings = read_docx(path)
            elif suffix in TEXT_EXT:
                pages, warnings = read_text_file(path)
            else:
                files.append({"path": rel, "kind": "unparsed-binary", "bytes": size})
                uncertainties.append("Unsupported input format: " + rel)
                continue
            uncertainties.extend(warnings)
            sequence = 0
            for page_number, text in enumerate(pages, 1):
                for paragraph in re.split(r"\n\s*\n+", text):
                    clean = paragraph.strip()
                    if not clean:
                        continue
                    sequence += 1
                    pid = "p%04d" % sequence
                    blocks.append({"source_id": rel, "paragraph_id": pid, "location": rel + ":" + pid,
                                   "page": page_number, "section": "", "text": clean,
                                   "char_start": None, "char_end": None})
            files.append({"path": rel, "kind": "parsed" if sequence else "unverified", "bytes": size,
                          "pages": len(pages), "blocks": sequence})
        except Exception as exc:
            uncertainties.append("Input skipped after %s: %s" % (type(exc).__name__, rel))
            files.append({"path": rel, "kind": "skipped-error"})

    if not input_dir.is_dir():
        blocking_uncertainties.append("Input directory is missing.")
    if not case_path.is_file() or not case:
        blocking_uncertainties.append("case.json is missing, empty, or invalid.")
    if not task.strip():
        blocking_uncertainties.append("task.md is missing, empty, or unreadable.")
    for file_record in files:
        if file_record.get("kind") != "parsed":
            blocking_uncertainties.append("Input not fully verified: %s (%s)" %
                                          (file_record.get("path"), file_record.get("kind")))
    blocking_uncertainties = sorted(set(blocking_uncertainties))

    jdump(work_dir / "source_blocks.json", blocks)
    jdump(work_dir / "manifest.json", {"schema_version": VERSION, "files": files,
                                       "block_count": len(blocks), "case_keys": sorted(case.keys()), "domain": DOMAIN})
    jdump(work_dir / "case.json", case)
    text_dump(work_dir / "task.md", task)
    base = make_base(case)
    base["status"] = "partial" if blocks else "blocked"
    base["sources"] = [{"source_id": f["path"], "location": f["path"]} for f in files if f.get("kind") == "parsed"]
    base["uncertainty"] = sorted(set(uncertainties + ["Early inspection result; writing and validation are not yet complete."]))
    base["change_records"] = [{"step": "inspect", "action": "discover and index real inputs",
                               "result": base["status"], "files": len(files), "blocks": len(blocks)}]
    jdump(output_dir / "result.json", base)
    jdump(work_dir / "inspection_record.json", {"uncertainty": base["uncertainty"],
                                                "blocking_uncertainty": blocking_uncertainties,
                                                "change_records": base["change_records"]})
    if not (work_dir / "run_metadata.json").is_file():
        jdump(work_dir / "run_metadata.json", {"requested_status": "success", "uncertainty": [], "change_records": []})
    return {"ok": bool(blocks), "status": base["status"], "files": len(files), "blocks": len(blocks),
            "uncertainty": base["uncertainty"], "result": str(output_dir / "result.json")}


def load_canonical(work_dir: Path) -> tuple[dict, dict, dict, str, list]:
    matrix = jload(work_dir / WORK_MATRIX, strict=True)
    gap_map = jload(work_dir / WORK_GAP, strict=True)
    evidence = jload(work_dir / WORK_EVIDENCE, strict=True)
    blocks = jload(work_dir / "source_blocks.json", strict=True)
    draft_path = work_dir / WORK_DRAFT
    if not draft_path.is_file():
        raise ValueError("required draft not found: %s" % draft_path)
    draft = draft_path.read_bytes().decode("utf-8")
    if not all(isinstance(x, dict) for x in (matrix, gap_map, evidence)) or not isinstance(blocks, list):
        raise ValueError("matrix/gap/evidence must be objects and source_blocks must be a list")
    return matrix, gap_map, evidence, draft, blocks


def domain_gate(work_dir: Path, output_dir: Path) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        module = load_specialist()
        matrix, gap_map, evidence, draft, blocks = load_canonical(work_dir)
        report = module.postwrite(matrix, gap_map, evidence, draft, blocks)
    except Exception as exc:
        report = {"schema_version": VERSION, "stage": "postwrite", "passed": False, "success_eligible": False,
                  "blocking": [{"code": "invalid_domain_inputs", "check": "canonical_inputs",
                                "detail": "%s: %s" % (type(exc).__name__, exc)}],
                  "warnings": [], "checks": [], "coverage": {}, "manual_review": [],
                  "note": "Local gate only; not an official score."}
    jdump(output_dir / "domain_report.json", report)
    jdump(work_dir / "domain_report.json", report)
    return report


def bib_escape(value: Any) -> str:
    text = str(value or "")
    replacements = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "_": r"\_",
                    "#": r"\#", "$": r"\$", "%": r"\%", "&": r"\&"}
    return "".join(replacements.get(char, char) for char in text)


def render_citations(matrix: dict, draft: str) -> tuple[str, str, dict, Optional[str]]:
    works = matrix.get("works", [])
    style = str(matrix.get("citation_style") or "numeric")
    if style not in {"numeric", "author-year", "latex"}:
        raise ValueError("unsupported citation_style: " + style)
    mapping: dict[str, str] = {}
    references: list[str] = []
    citation_records: list[dict] = []
    for index, work in enumerate(works, 1):
        wid = str(work.get("work_id"))
        authors = str(work.get("authors"))
        year = str(work.get("year"))
        title = str(work.get("title"))
        venue = str(work.get("venue_source"))
        if style == "numeric":
            citation = "[%d]" % index
        elif style == "author-year":
            citation = "(%s, %s)" % (authors, year)
        else:
            citation = "\\cite{%s}" % wid
        mapping[wid] = citation
        reference = "%s. %s. %s, %s." % (authors, title, venue, year)
        extra = str(work.get("doi_or_url") or "")
        if extra and extra.lower() not in {"not supplied", "unknown", "n/a"}:
            reference += " " + extra
        references.append((citation + " " if style != "author-year" else "- ") + reference)
        citation_records.append({"work_id": wid, "citation": citation, "reference": reference,
                                 "source_id": work.get("source_id"), "paragraph_id": work.get("metadata_paragraph_id")})
    def replace_marker(match: re.Match) -> str:
        marker = match.group(1)
        if marker.startswith("W"):
            return mapping.get(marker, match.group(0))
        return ""

    rendered = re.sub(r"\s*\[([WERC]\d+)\]", replace_marker, draft)
    if style == "numeric":
        rendered = re.sub(r"\]\s*\[", ", ", rendered)
    elif style == "author-year":
        rendered = re.sub(r"\)\s*\(", "; ", rendered)
    else:
        rendered = re.sub(r"\}\s*\\cite\{", ", ", rendered)
    rendered = re.sub(r"[ \t]+([,.;:!?，。；：！？])", r"\1", rendered)
    rendered = re.sub(r"[ \t]{2,}", " ", rendered)
    rendered = re.sub(r"\n{3,}", "\n\n", rendered).strip() + "\n"
    if re.search(r"\[[WERC]\d+\]", rendered):
        raise ValueError("unresolved internal evidence marker after rendering")
    bib = None
    if style == "latex":
        entries = []
        for work in works:
            fields = {"author": work.get("authors"), "title": work.get("title"), "year": work.get("year"),
                      "note": work.get("venue_source")}
            extra = str(work.get("doi_or_url") or "")
            if extra.startswith("10."):
                fields["doi"] = extra
            elif extra.startswith("http"):
                fields["url"] = extra
            body = ",\n".join("  %s = {%s}" % (key, bib_escape(value))
                               for key, value in fields.items() if value)
            entries.append("@misc{%s,\n%s\n}" % (work.get("work_id"), body))
        bib = "\n\n".join(entries) + "\n"
    citation_map = {"schema_version": VERSION, "style": style, "works": citation_records,
                    "internal_markers_removed": ["E=evidence audit", "R=gap map", "C=contribution map"]}
    return rendered, "\n\n".join(references) + "\n", citation_map, bib


def used_sources(matrix: dict, gap_map: dict, evidence: dict, blocks: list) -> list[dict]:
    keys: set[tuple[str, str]] = set()
    for work in matrix.get("works", []):
        sid = str(work.get("source_id"))
        for field in ("paragraph_id", "metadata_paragraph_id", "conclusion_paragraph_id", "limitation_paragraph_id"):
            keys.add((sid, str(work.get(field))))
    for contribution in gap_map.get("contributions", []):
        keys.add((str(contribution.get("source_id")), str(contribution.get("paragraph_id"))))
    for anchor in evidence.get("anchors", []):
        keys.add((str(anchor.get("source_id")), str(anchor.get("paragraph_id"))))
    result = []
    for block in blocks:
        key = (str(block.get("source_id")), str(block.get("paragraph_id")))
        if key in keys:
            result.append({k: block.get(k) for k in ("source_id", "paragraph_id", "location", "page", "section")})
    return result


def fill_contract(result: dict, final_draft: str, matrix: dict, gap_map: dict, evidence: dict,
                  references: str, passthrough: Optional[set[str]] = None) -> list[str]:
    contract = result.get("output_contract")
    if not isinstance(contract, dict):
        return ["output_contract is not an object"]
    passthrough = passthrough or set()
    reserved = {"case_id", "status", "sources", "uncertainty", "change_records", "artifacts", "validation"}
    unmapped = []
    for key, original in contract.items():
        if key in reserved or key in passthrough:
            continue
        low = key.lower()
        value: Any = original
        mapped = True
        if "matrix" in low:
            value = matrix if isinstance(original, dict) else json.dumps(matrix, ensure_ascii=False)
        elif "evidence" in low or "anchor" in low:
            value = evidence if isinstance(original, dict) else json.dumps(evidence, ensure_ascii=False)
        elif "gap" in low or "contribution" in low:
            value = gap_map if isinstance(original, dict) else json.dumps(gap_map, ensure_ascii=False)
        elif "reference" in low or "bibliograph" in low:
            value = references
        elif any(token in low for token in ("main_result", "draft", "introduction", "related_work", "markdown", "text")):
            value = final_draft
        else:
            mapped = False
        if mapped:
            result[key] = value
        else:
            unmapped.append(key)
    return unmapped


def finalize(work_dir: Path, output_dir: Path) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    early = jload(output_dir / "result.json", {})
    inspection = jload(work_dir / "inspection_record.json", None)
    inspection_record_ok = (isinstance(inspection, dict) and isinstance(inspection.get("uncertainty"), list)
                            and isinstance(inspection.get("blocking_uncertainty"), list)
                            and isinstance(inspection.get("change_records"), list))
    if not inspection_record_ok:
        inspection = {"uncertainty": [], "blocking_uncertainty": ["inspection_record.json is missing or invalid."],
                      "change_records": []}
    case = jload(work_dir / "case.json", {})
    if not isinstance(case, dict):
        case = {}
    metadata = jload(work_dir / "run_metadata.json", {})
    if not isinstance(metadata, dict):
        metadata = {}
    raw_passthrough = metadata.get("contract_passthrough", [])
    contract_passthrough = {str(x) for x in raw_passthrough} if isinstance(raw_passthrough, list) else set()
    inspection_blocking = inspection.get("blocking_uncertainty", [])
    inspection_blocking = inspection_blocking if isinstance(inspection_blocking, list) else []
    report = domain_gate(work_dir, output_dir)
    matrix: dict = {}; gap_map: dict = {}; evidence: dict = {}; blocks: list = []; internal = ""
    canonical_error = ""
    try:
        matrix, gap_map, evidence, internal, blocks = load_canonical(work_dir)
        final_draft, references, citation_map, bib = render_citations(matrix, internal)
    except Exception as exc:
        canonical_error = "%s: %s" % (type(exc).__name__, exc)
        final_draft, references, citation_map, bib = "", "", {"error": canonical_error}, None

    written: list[str] = []
    write_errors: list[str] = []
    artifacts: dict[str, Any] = {
        FINAL_DRAFT: final_draft, WORK_DRAFT: internal, WORK_MATRIX: matrix, WORK_GAP: gap_map,
        WORK_EVIDENCE: evidence, "references.md": references, "citation_map.json": citation_map,
    }
    if bib is not None:
        artifacts["references.bib"] = bib
    for name, content in artifacts.items():
        try:
            target = output_dir / name
            if target.is_symlink():
                raise ValueError("refuse to overwrite symbolic link")
            if isinstance(content, (dict, list)):
                jdump(target, content)
            else:
                text_dump(target, str(content))
            written.append(name)
        except Exception as exc:
            write_errors.append("%s: %s" % (name, type(exc).__name__))

    verification: dict[str, str] = {}
    for name in written:
        target = output_dir / name
        try:
            if not target.is_file() or target.stat().st_size == 0 and name != "references.md":
                write_errors.append(name + ": missing or empty after write")
            else:
                verification[name] = sha256(target)
        except Exception as exc:
            write_errors.append(name + ": " + type(exc).__name__)
    case_ok = bool(case.get("case_id") or case.get("id"))
    contract_ok = "output_contract" in case and isinstance(case.get("output_contract"), dict)
    unfilled = fill_contract({"output_contract": case.get("output_contract", {})}, final_draft, matrix, gap_map,
                             evidence, references, contract_passthrough) if not canonical_error else []
    passed = (bool(report.get("passed")) and not canonical_error and not write_errors and case_ok and contract_ok
              and not unfilled and not inspection_blocking)
    checks = [
        {"name": "domain_gate_passed", "pass": bool(report.get("passed"))},
        {"name": "canonical_artifacts_rendered", "pass": not canonical_error, "detail": canonical_error},
        {"name": "artifacts_written_and_hashed", "pass": not write_errors, "detail": write_errors},
        {"name": "case_id_verified", "pass": case_ok},
        {"name": "inspection_inputs_resolved", "pass": not inspection_blocking, "detail": inspection_blocking},
        {"name": "output_contract_present", "pass": contract_ok},
        {"name": "output_contract_fields_mapped", "pass": not unfilled, "detail": unfilled},
        {"name": "gated_and_delivered_json_identical", "pass": all(
            jload(output_dir / name, {}) == obj for name, obj in
            ((WORK_MATRIX, matrix), (WORK_GAP, gap_map), (WORK_EVIDENCE, evidence)))},
    ]
    passed = passed and all(check["pass"] for check in checks)
    validation = {"schema_version": VERSION, "passed": passed, "check_count": len(report.get("checks", [])) + len(checks),
                  "checks": checks, "blocking": report.get("blocking", []), "artifact_sha256": verification,
                  "coverage": report.get("coverage", {}), "note": "Local structural/evidence check only; not an official score."}
    jdump(output_dir / "validation_report.json", validation)
    jdump(work_dir / "validation_report.json", validation)
    if "validation_report.json" not in written:
        written.append("validation_report.json")
    if "domain_report.json" not in written:
        written.append("domain_report.json")

    result = make_base(case)
    result["sources"] = used_sources(matrix, gap_map, evidence, blocks)
    uncertainties = [x for x in inspection.get("uncertainty", early.get("uncertainty", []))
                     if x != "Early inspection result; writing and validation are not yet complete."]
    uncertainties += list(metadata.get("uncertainty", [])) if isinstance(metadata.get("uncertainty", []), list) else []
    uncertainties += [str(x) for x in inspection_blocking]
    for item in evidence.get("uncertainties", []):
        if isinstance(item, dict):
            uncertainties.append("%s: %s (affected=%s; resolved=%s)" %
                                 (item.get("uncertainty_id", "U?"), item.get("reason", "unspecified"),
                                  item.get("affected_ids", []), item.get("resolved", False)))
    if canonical_error:
        uncertainties.append("Canonical artifact error: " + canonical_error)
    if not case_ok:
        uncertainties.append("case_id is missing or unverified.")
    if not contract_ok:
        uncertainties.append("output_contract is missing or is not an object.")
    uncertainties += write_errors
    uncertainties += ["Unfilled output_contract fields: " + ", ".join(unfilled)] if unfilled else []
    if not passed:
        uncertainties += ["%s (%s)" % (b.get("code"), b.get("check")) for b in report.get("blocking", [])]
    result["uncertainty"] = sorted(set(str(x) for x in uncertainties if str(x).strip()))
    records = list(inspection.get("change_records", early.get("change_records", [])))
    records += list(metadata.get("change_records", [])) if isinstance(metadata.get("change_records", []), list) else []
    records.append({"step": "finalize", "action": "gate canonical work files, render citations, write and hash deliverables",
                    "result": "success" if passed else "partial"})
    result["change_records"] = records
    result["artifacts"] = sorted(set(written + ["result.json"]))
    result["validation"] = {"passed": passed, "check_count": validation["check_count"],
                            "blocking": validation["blocking"], "note": validation["note"]}
    result["status"] = "success" if passed and metadata.get("requested_status", "success") == "success" else "partial"
    if not blocks:
        result["status"] = "blocked"
    fill_contract(result, final_draft, matrix, gap_map, evidence, references, contract_passthrough)
    result["case_id"] = case.get("case_id", case.get("id", "unknown"))
    result["output_contract"] = copy.deepcopy(case.get("output_contract", {}))
    result["status"] = "success" if passed and metadata.get("requested_status", "success") == "success" else "partial"
    if not blocks:
        result["status"] = "blocked"
    jdump(output_dir / "result.json", result)
    return {"ok": result["status"] == "success", "status": result["status"], "passed": passed,
            "artifacts": result["artifacts"], "blocking": report.get("blocking", []),
            "write_errors": write_errors, "unfilled_contract_fields": unfilled}


def validate(work_dir: Path, output_dir: Path) -> dict:
    report = domain_gate(work_dir, output_dir)
    validation = {"schema_version": VERSION, "passed": bool(report.get("passed")),
                  "check_count": len(report.get("checks", [])), "blocking": report.get("blocking", []),
                  "coverage": report.get("coverage", {}), "note": "Domain validation only; run finalize to validate written artifacts."}
    jdump(output_dir / "validation_report.json", validation)
    return validation


def write_synthetic_inputs(root: Path) -> tuple[Path, Path, Path]:
    module = load_specialist()
    bundle = module.synthetic_bundle()
    inp, work, output = root / "input", root / "work", root / "output"
    inp.mkdir(parents=True, exist_ok=True)
    jdump(inp / "case.json", {"case_id": "SYNTHETIC-EXAMPLE", "output_contract": {"main_result": "", "draft": ""}})
    text_dump(inp / "task.md", "SYNTHETIC EXAMPLE ONLY. Write the four required sections with numeric citations.\n")
    by_source: dict[str, list] = {}
    for block in bundle["blocks"]:
        by_source.setdefault(block["source_id"], []).append(block)
    for source, blocks in by_source.items():
        text_dump(inp / source, "\n\n".join(block["text"] for block in blocks) + "\n")
    return inp, work, output


def run_end_to_end(root: Path, corrupt: bool = False, style: str = "numeric") -> dict:
    module = load_specialist()
    bundle = module.synthetic_bundle()
    bundle["matrix"]["citation_style"] = style
    if corrupt:
        bundle["evidence"]["anchors"][0]["source_id"] = "p2.md"
        bundle["evidence"]["anchors"][0]["location"] = "p2.md:p0002"
    inp, work, output = write_synthetic_inputs(root)
    info = discover(inp, work, output)
    jdump(work / WORK_MATRIX, bundle["matrix"])
    jdump(work / WORK_GAP, bundle["gap_map"])
    jdump(work / WORK_EVIDENCE, bundle["evidence"])
    text_dump(work / WORK_DRAFT, bundle["draft"])
    outcome = finalize(work, output)
    result = jload(output / "result.json", {})
    return {"inspection_blocks": info["blocks"], "status": outcome["status"], "passed": outcome["passed"],
            "blocking_codes": sorted({x.get("code") for x in outcome.get("blocking", [])}),
            "artifacts": outcome["artifacts"], "case_id": result.get("case_id"),
            "main_result_populated": bool(result.get("main_result")),
            "all_artifacts_exist": all((output / name).is_file() for name in outcome["artifacts"]),
            "output_dir": str(output)}


def selftest() -> dict:
    root = Path(tempfile.gettempdir()) / ("intro-skill-v3-" + uuid.uuid4().hex)
    try:
        good = run_end_to_end(root / "good")
        assert good["passed"] and good["status"] == "success", good
        assert good["main_result_populated"] and good["all_artifacts_exist"], good
        good_result = jload(Path(good["output_dir"]) / "result.json", {})
        assert not any("not yet complete" in item for item in good_result.get("uncertainty", [])), good_result["uncertainty"]
        repeat = run_end_to_end(root / "repeat")
        first_hash = sha256(Path(good["output_dir"]) / FINAL_DRAFT)
        second_hash = sha256(Path(repeat["output_dir"]) / FINAL_DRAFT)
        assert first_hash == second_hash, "rendering is not deterministic"
        author_year = run_end_to_end(root / "author-year", style="author-year")
        assert author_year["passed"], author_year
        latex = run_end_to_end(root / "latex", style="latex")
        assert latex["passed"] and "references.bib" in latex["artifacts"], latex
        unsupported = run_end_to_end(root / "unsupported-style", style="apa")
        assert not unsupported["passed"] and "unsupported_citation_style" in unsupported["blocking_codes"], unsupported
        bad = run_end_to_end(root / "bad", corrupt=True)
        assert not bad["passed"] and bad["status"] == "partial", bad
        assert "claim_not_supported" in bad["blocking_codes"], bad
        empty = discover(root / "missing-input", root / "empty-work", root / "empty-output")
        assert empty["status"] == "blocked", empty
        probe_input = root / "ingestion-probe" / "input"
        probe_input.mkdir(parents=True)
        jdump(probe_input / "case.json", {"case_id": "SYNTHETIC-INGESTION", "output_contract": {}})
        text_dump(probe_input / "task.md", "synthetic ingestion probe\n")
        text_dump(probe_input / "good.md", "Readable evidence.\n")
        (probe_input / "bad.md").write_bytes(b"\xff\xfe")
        (probe_input / "unsupported.bin").write_bytes(b"\x00\x01")
        probe = discover(probe_input, root / "ingestion-probe" / "work", root / "ingestion-probe" / "output")
        assert probe["blocks"] == 1 and any("Non-UTF-8" in x for x in probe["uncertainty"]), probe
        assert any("Unsupported input format" in x for x in probe["uncertainty"]), probe

        unresolved = run_end_to_end(root / "unresolved-record")
        unresolved_work = Path(unresolved["output_dir"]).parent / "work"
        unresolved_evidence = jload(unresolved_work / WORK_EVIDENCE, {})
        unresolved_evidence["uncertainties"].append({"uncertainty_id": "U9", "reason": "metadata remains unverified"})
        jdump(unresolved_work / WORK_EVIDENCE, unresolved_evidence)
        unresolved_outcome = finalize(unresolved_work, Path(unresolved["output_dir"]))
        unresolved_result = jload(Path(unresolved["output_dir"]) / "result.json", {})
        assert unresolved_outcome["status"] == "partial" and any("U9" in x for x in unresolved_result["uncertainty"]), unresolved_outcome

        inspection_failure = run_end_to_end(root / "inspection-failure")
        inspection_work = Path(inspection_failure["output_dir"]).parent / "work"
        inspection_record = jload(inspection_work / "inspection_record.json", {})
        inspection_record["blocking_uncertainty"] = ["critical-paper.pdf remains unverified"]
        jdump(inspection_work / "inspection_record.json", inspection_record)
        inspection_outcome = finalize(inspection_work, Path(inspection_failure["output_dir"]))
        assert inspection_outcome["status"] == "partial" and not inspection_outcome["passed"], inspection_outcome

        unknown_contract = run_end_to_end(root / "unknown-contract")
        unknown_work = Path(unknown_contract["output_dir"]).parent / "work"
        unknown_case = jload(unknown_work / "case.json", {})
        unknown_case["output_contract"] = {"summary": "TODO"}
        jdump(unknown_work / "case.json", unknown_case)
        unknown_outcome = finalize(unknown_work, Path(unknown_contract["output_dir"]))
        assert unknown_outcome["status"] == "partial" and unknown_outcome["unfilled_contract_fields"] == ["summary"], unknown_outcome

        deliberate = run_end_to_end(root / "deliberate-partial")
        deliberate_work = Path(deliberate["output_dir"]).parent / "work"
        deliberate_metadata = jload(deliberate_work / "run_metadata.json", {})
        deliberate_metadata["requested_status"] = "partial"
        jdump(deliberate_work / "run_metadata.json", deliberate_metadata)
        deliberate_outcome = finalize(deliberate_work, Path(deliberate["output_dir"]))
        assert deliberate_outcome["passed"] and deliberate_outcome["status"] == "partial", deliberate_outcome

        missing_inspection = run_end_to_end(root / "missing-inspection")
        missing_inspection_work = Path(missing_inspection["output_dir"]).parent / "work"
        (missing_inspection_work / "inspection_record.json").unlink()
        missing_inspection_outcome = finalize(missing_inspection_work, Path(missing_inspection["output_dir"]))
        assert missing_inspection_outcome["status"] == "partial" and not missing_inspection_outcome["passed"], missing_inspection_outcome

        module = load_specialist()
        special_matrix = module.synthetic_bundle()["matrix"]
        special_matrix["citation_style"] = "latex"
        special_matrix["works"][0]["title"] = "A_B # {Test}"
        _, _, _, special_bib = render_citations(special_matrix, module.synthetic_bundle()["draft"])
        assert special_bib and r"A\_B \# \{Test\}" in special_bib, special_bib

        return {"selftest": "passed", "synthetic_only": True, "schema_version": VERSION,
                "cases": {"positive": good, "repeat": repeat, "author_year": author_year, "latex": latex,
                          "unsupported_style": unsupported, "cross_source_negative": bad,
                          "missing_input": {"status": empty["status"], "blocks": empty["blocks"]},
                          "ingestion_probe": {"status": probe["status"], "blocks": probe["blocks"],
                                              "uncertainty": probe["uncertainty"]},
                          "unresolved_record": {"status": unresolved_outcome["status"], "propagated": True},
                          "inspection_failure": {"status": inspection_outcome["status"]},
                          "unknown_contract": {"status": unknown_outcome["status"],
                                               "fields": unknown_outcome["unfilled_contract_fields"]},
                          "deliberate_partial": {"status": deliberate_outcome["status"],
                                                 "validation_passed": deliberate_outcome["passed"]},
                          "missing_inspection_record": {"status": missing_inspection_outcome["status"]},
                          "bibtex_escaping": "passed"}}
    finally:
        shutil.rmtree(root, ignore_errors=True)


def demo(work_dir: Path, output_dir: Path) -> dict:
    root = Path(tempfile.gettempdir()) / ("intro-demo-input-" + uuid.uuid4().hex)
    try:
        inp, _, _ = write_synthetic_inputs(root)
        info = discover(inp, work_dir, output_dir)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    module = load_specialist()
    bundle = module.synthetic_bundle()
    jdump(work_dir / WORK_MATRIX, bundle["matrix"])
    jdump(work_dir / WORK_GAP, bundle["gap_map"])
    jdump(work_dir / WORK_EVIDENCE, bundle["evidence"])
    text_dump(work_dir / WORK_DRAFT, bundle["draft"])
    outcome = finalize(work_dir, output_dir)
    if not outcome["passed"]:
        raise RuntimeError("synthetic demo failed: " + json.dumps(outcome["blocking"], ensure_ascii=False))
    gate_tests = module.selftest()
    return {"demo": "passed", "synthetic_only": True, "inspection": info, "run": outcome,
            "gate_regression_cases": gate_tests["cases"],
            "note": "Artifacts were materialized in the requested output directory; no official case or score is involved."}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command")
    p = sub.add_parser("inspect")
    p.add_argument("--input", default="/input"); p.add_argument("--work", default="/app/work"); p.add_argument("--output", default="/app/output")
    p = sub.add_parser("validate")
    p.add_argument("--work", default="/app/work"); p.add_argument("--output", default="/app/output")
    p = sub.add_parser("finalize")
    p.add_argument("--work", default="/app/work"); p.add_argument("--output", default="/app/output")
    sub.add_parser("selftest")
    p = sub.add_parser("demo")
    p.add_argument("--work", default="/tmp/intro-demo/work"); p.add_argument("--output", default="/tmp/intro-demo/output")
    args = parser.parse_args()
    command = args.command or "selftest"
    try:
        if command == "inspect":
            result = discover(Path(args.input), Path(args.work), Path(args.output))
            code = 0 if result["ok"] else 3
        elif command == "validate":
            result = validate(Path(args.work), Path(args.output))
            code = 0 if result["passed"] else 2
        elif command == "finalize":
            result = finalize(Path(args.work), Path(args.output))
            code = 0 if result["status"] == "success" else (3 if result["status"] == "blocked" else 2)
        elif command == "demo":
            result = demo(Path(args.work), Path(args.output))
            code = 0
        else:
            result = selftest()
            code = 0
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return code
    except Exception as exc:
        failure = {"ok": False, "status": "blocked", "command": command,
                   "error": "%s: %s" % (type(exc).__name__, exc),
                   "note": "Failure was contained; any earlier result.json remains available."}
        try:
            if hasattr(args, "output"):
                output_dir = Path(args.output)
                existing = jload(output_dir / "result.json", {})
                if isinstance(existing, dict) and existing:
                    existing["status"] = "blocked"
                    existing.setdefault("uncertainty", []).append(failure["error"])
                    jdump(output_dir / "result.json", existing)
        except Exception:
            pass
        print(json.dumps(failure, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    sys.exit(main())
