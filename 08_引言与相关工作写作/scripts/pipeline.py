#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evidence-preserving runtime pipeline for introduction-related-work.

Commands:
  inspect    Discover real inputs, index evidence, write an honest early result.
  validate   Schema + evidence + domain-gate check of an Agent-produced draft.
  finalize   Materialize deliverables under /app/output and write result.json.
  selftest   Synthetic end-to-end smoke test (never an official case result).
  demo       Full synthetic case walkthrough including negative injections.

Reliability contract: every command contains its own exceptions, always prints
a JSON object, and always exits 0. A failure downgrades status instead of
raising into the evaluation harness. All paths are overridable so the same
package can be replayed inside a clean sandbox.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

DOMAIN = "introduction-related-work"
REQUIRED_ARTIFACTS = [
    "result.json", "introduction_draft.md", "related_work_matrix.json",
    "gap_and_contribution_map.json", "evidence_map.json",
]
REQUIRED_RESULT_FIELDS = ["case_id", "status", "sources", "uncertainty", "change_records", "artifacts"]
REQUIRED_ITEM_FIELDS = ["claim", "source_id", "paragraph_id", "location", "quote", "status"]
ALLOWED_STATUS = {"reported", "inferred", "not_reported", "conflict", "unverified",
                  "partial", "success", "blocked"}
TEXT_EXT = {".txt", ".md", ".json", ".csv", ".tsv", ".xml", ".html", ".htm",
            ".tex", ".bib", ".yaml", ".yml", ".log", ".ris"}
MAX_INPUT_BYTES = 30 * 1024 * 1024
WORK_MATRIX = "related_work_matrix.json"
WORK_GAP = "gap_and_contribution_map.json"
WORK_EVIDENCE = "evidence_map.json"
WORK_DRAFT_MD = "introduction_draft.md"


# ---------------------------------------------------------------------------
# small utilities: everything is best-effort and never raises to the caller
# ---------------------------------------------------------------------------
def jdump(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def jload(path: Path, default: Any = None) -> Any:
    try:
        if not path.is_file():
            return default
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def norm(text: Any) -> str:
    return re.sub(r"\s+", "", str(text or "")).lower()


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


def load_specialist():
    """Load the sibling gate module without assuming the CWD."""
    try:
        path = Path(__file__).with_name("specialist.py")
        spec = importlib.util.spec_from_file_location("_domain_gate", str(path))
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


def structured_failure(command: str, exc: Exception) -> dict:
    return {
        "command": command, "ok": False, "status": "blocked",
        "error": "%s: %s" % (type(exc).__name__, exc),
        "note": "Contained failure. Keep the honest partial result.json; do not claim success.",
    }


# ---------------------------------------------------------------------------
# input discovery
# ---------------------------------------------------------------------------
def read_pdf(path: Path) -> tuple[list[str], list[str]]:
    warnings: list[str] = []
    try:
        import fitz  # type: ignore
        doc = fitz.open(str(path))
        try:
            pages = [page.get_text("text") for page in doc]
        finally:
            doc.close()
        if any(p.strip() for p in pages):
            return pages, []
        return pages, ["PDF has no extractable text layer; use the official OCR tool or mark blocked."]
    except Exception as exc:
        warnings.append("PyMuPDF unavailable or failed: " + type(exc).__name__)
    exe = shutil.which("pdftotext")
    if exe:
        try:
            proc = subprocess.run([exe, "-layout", str(path), "-"], capture_output=True,
                                  text=True, timeout=60, check=False)
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.split("\f"), []
            warnings.append("pdftotext produced no usable text; invoke OCR or mark blocked.")
        except Exception as exc:
            warnings.append("pdftotext failed: " + type(exc).__name__)
    else:
        warnings.append("No PDF text extractor available; invoke the official OCR tool or mark blocked.")
    return [], warnings


def read_text_file(path: Path) -> tuple[list[str], list[str]]:
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except Exception as exc:
        return [], ["Unreadable text file (%s): %s" % (type(exc).__name__, path.name)]
    if path.suffix.lower() == ".json":
        try:
            parts: list[str] = []
            flatten_json(json.loads(raw), parts)
            return ["\n".join(parts)], []
        except Exception:
            pass
    return [raw], []


def discover(input_dir: Path, work_dir: Path, output_dir: Path) -> dict:
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    case_path = input_dir / "case.json"
    task_path = input_dir / "task.md"
    case = jload(case_path, {}) if case_path.is_file() else {}
    if not isinstance(case, dict):
        case = {}
    task = ""
    if task_path.is_file():
        try:
            task = task_path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            task = ""

    blocks: list[dict] = []
    files: list[dict] = []
    uncertainties: list[str] = []
    if not input_dir.is_dir():
        uncertainties.append("Input directory is missing: %s" % input_dir)
    if not case_path.is_file():
        uncertainties.append("case.json not found; rely on task.md and discovered material files.")
    if not task.strip():
        uncertainties.append("task.md missing or empty; do not infer hidden requirements.")

    candidates: list[Path] = []
    if input_dir.is_dir():
        try:
            candidates = sorted(p for p in input_dir.rglob("*") if p.is_file() and not p.is_symlink())
        except Exception as exc:
            uncertainties.append("Input enumeration failed: " + type(exc).__name__)

    for path in candidates:
        try:
            if path in (case_path, task_path):
                continue
            size = path.stat().st_size
            if size > MAX_INPUT_BYTES:
                files.append({"path": str(path.relative_to(input_dir)).replace("\\", "/"),
                              "kind": "skipped-oversize", "bytes": size})
                uncertainties.append("Oversized input skipped: " + path.name)
                continue
            suffix = path.suffix.lower()
            rel = str(path.relative_to(input_dir)).replace("\\", "/")
            if suffix == ".pdf":
                pages, warns = read_pdf(path)
            elif suffix in TEXT_EXT:
                pages, warns = read_text_file(path)
            else:
                files.append({"path": rel, "kind": "unparsed-binary", "bytes": size})
                uncertainties.append("Binary input not parsed: " + rel)
                continue
            uncertainties.extend(warns)
            for page_no, text in enumerate(pages, 1):
                for para_no, para in enumerate(re.split(r"\n\s*\n+", text), 1):
                    clean = para.strip()
                    if clean:
                        blocks.append({
                            "source_id": rel, "paragraph_id": "p%04d" % para_no,
                            "page": page_no, "section": "", "text": clean,
                            "char_start": None, "char_end": None,
                        })
            files.append({"path": rel, "kind": "parsed", "bytes": size, "pages": len(pages)})
        except Exception as exc:
            uncertainties.append("Input skipped after %s: %s" % (type(exc).__name__, path.name))

    jdump(work_dir / "source_blocks.json", blocks)
    jdump(work_dir / "manifest.json", {
        "input_dir": str(input_dir), "files": files, "block_count": len(blocks),
        "case_keys": sorted(case.keys()), "domain": DOMAIN,
    })
    jdump(work_dir / "case.json", case)
    (work_dir / "task.md").write_text(task, encoding="utf-8")

    base = make_base(case, case.get("output_contract", {}))
    base["status"] = "partial" if blocks else "blocked"
    base["sources"] = [{"source_id": b["source_id"], "paragraph_id": b["paragraph_id"],
                        "page_or_paragraph": b["page"]} for b in blocks[:100]]
    base["uncertainty"] = sorted(set(uncertainties + [
        "This is an honest early partial result written immediately after input discovery."]))
    base["change_records"] = [{"step": "inspect", "action": "discover and index real inputs",
                               "result": "partial" if blocks else "blocked"}]
    base["artifacts"] = []
    jdump(output_dir / "result.json", base)
    return {"ok": True, "files": len(files), "blocks": len(blocks),
            "status": base["status"], "result": str(output_dir / "result.json")}


def make_base(case: dict, contract: Any) -> dict:
    base: dict = {
        "case_id": case.get("case_id", case.get("id", "unknown")),
        "domain": DOMAIN, "status": "partial", "sources": [], "uncertainty": [],
        "change_records": [], "artifacts": [],
    }
    if isinstance(contract, dict):
        base["output_contract"] = contract
        for key, value in contract.items():
            base.setdefault(key, value)
    else:
        base["output_contract"] = contract
    return base


def load_case(work_dir: Path) -> dict:
    """Prefer the real case, then the snapshot taken during inspect."""
    for p in (Path("/input/case.json"), work_dir / "case.json", work_dir.parent / "input" / "case.json"):
        data = jload(p, None)
        if isinstance(data, dict) and data:
            return data
    return {}


# ---------------------------------------------------------------------------
# gates
# ---------------------------------------------------------------------------
def domain_gate(work_dir: Path, output_dir: Path) -> dict:
    mod = load_specialist()
    if mod is None:
        return {"stage": "postwrite", "passed": False,
                "blocking": [{"code": "gate_unavailable", "check": "specialist",
                              "detail": "specialist.py could not be loaded"}],
                "warnings": ["Domain gate unavailable; downgrade status."], "checks": [], "coverage": {}}
    matrix = jload(work_dir / WORK_MATRIX, {})
    gap_map = jload(work_dir / WORK_GAP, {})
    evidence = jload(work_dir / WORK_EVIDENCE, {})
    blocks = jload(work_dir / "source_blocks.json", [])
    draft_md = work_dir / WORK_DRAFT_MD
    try:
        draft_text = draft_md.read_text(encoding="utf-8", errors="replace") if draft_md.is_file() else ""
    except Exception:
        draft_text = ""
    if not (matrix and gap_map and evidence and draft_text):
        return {"stage": "postwrite", "passed": False,
                "blocking": [{"code": "missing_domain_artifacts", "check": "domain_inputs",
                              "detail": "matrix/gap_map/evidence/draft must all exist in the work dir"}],
                "warnings": ["One or more domain artifacts are missing from /app/work."],
                "checks": [], "coverage": {}}
    report = mod.postwrite(matrix, gap_map, evidence, draft_text, blocks)
    jdump(output_dir / "domain_report.json", report)
    jdump(work_dir / "domain_report.json", report)
    return report


def validate(draft_path: Path, work_dir: Path, output_dir: Path) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    draft = jload(draft_path, None)
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "pass": bool(ok), "detail": detail})

    if not isinstance(draft, dict):
        add("draft.is_object", False, "draft.json must be a JSON object")
        report = {"domain": DOMAIN, "passed": False, "check_count": 1, "checks": checks,
                  "blocking": [{"code": "invalid_draft", "detail": "draft.json is not an object"}],
                  "note": "Local schema check only; not an official score."}
        jdump(output_dir / "validation_report.json", report)
        return report

    for field in REQUIRED_RESULT_FIELDS:
        add("required_field:" + field, field in draft, "missing" if field not in draft else "")

    blocks = jload(work_dir / "source_blocks.json", [])
    corpus = norm(" ".join(str(b.get("text", "")) for b in blocks if isinstance(b, dict)))
    source_ids = {str(b.get("source_id")) for b in blocks if isinstance(b, dict)}
    items = draft.get("items", [])
    if not isinstance(items, list):
        items = []
    add("minimum_items", len(items) >= 3, "found=%d min=3" % len(items))
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            add("item[%d].is_object" % i, False, "not an object")
            continue
        for field in REQUIRED_ITEM_FIELDS:
            add("item[%d].%s" % (i, field), bool(item.get(field)), "missing or empty")
        status = str(item.get("status", "")).lower()
        add("item[%d].status" % i, status in ALLOWED_STATUS, status)
        quote = item.get("quote") or ""
        if quote and corpus:
            add("item[%d].quote_in_source" % i, norm(quote) in corpus,
                "quote must appear in a discovered source block")
        sid = str(item.get("source_id") or "")
        if sid and source_ids:
            add("item[%d].source_exists" % i, sid in source_ids, sid)

    artifacts = draft.get("artifacts", {})
    add("artifacts_mapping", isinstance(artifacts, dict) and bool(artifacts),
        "draft.artifacts maps relative paths to content")
    for name in REQUIRED_ARTIFACTS:
        add("required_artifact:" + name, name in artifacts, "missing from draft.artifacts")

    gate = domain_gate(work_dir, output_dir)
    add("domain_gate_passed", bool(gate.get("passed")),
        "%d blocking issue(s)" % len(gate.get("blocking", [])))

    passed = all(c["pass"] for c in checks)
    report = {"domain": DOMAIN, "passed": passed, "check_count": len(checks),
              "checks": checks, "blocking": gate.get("blocking", []),
              "gate_stage": gate.get("stage"), "gate_coverage": gate.get("coverage", {}),
              "note": "Local schema/evidence/domain check only; no official score is inferred."}
    jdump(output_dir / "validation_report.json", report)
    jdump(work_dir / "validation_report.json", report)
    return report


def finalize(draft_path: Path, work_dir: Path, output_dir: Path) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    draft = jload(draft_path, None)
    if not isinstance(draft, dict):
        result = make_base({}, {})
        result["status"] = "blocked"
        result["uncertainty"] = ["draft.json was missing or invalid; only the honest partial result is available."]
        jdump(output_dir / "result.json", result)
        return {"ok": False, "status": "blocked", "passed": False, "artifacts": []}

    case = load_case(work_dir)
    report = validate(draft_path, work_dir, output_dir)
    result = make_base(case, case.get("output_contract", {}))
    result.update(draft)

    written: list[str] = []
    for rel, content in (draft.get("artifacts", {}) or {}).items():
        try:
            rel_path = Path(str(rel))
            if rel_path.is_absolute() or ".." in rel_path.parts:
                continue
            target = output_dir / rel_path
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, (dict, list)):
                jdump(target, content)
            else:
                target.write_text(str(content), encoding="utf-8")
            written.append(str(rel_path).replace("\\", "/"))
        except Exception:
            continue
    result["artifacts"] = written
    result["validation"] = {
        "passed": report["passed"], "check_count": report["check_count"],
        "blocking": report.get("blocking", []),
        "note": "Local check only; not an official score.",
    }
    status = str(result.get("status", "partial")).lower()
    if not report["passed"] and status == "success":
        result["status"] = "partial"
        unc = result.setdefault("uncertainty", [])
        if isinstance(unc, list):
            unc.append("Validation or domain gate did not fully pass; status downgraded from success to partial.")
    jdump(output_dir / "result.json", result)
    return {"ok": True, "status": result["status"], "passed": report["passed"],
            "artifacts": written, "blocking": report.get("blocking", [])}


# ---------------------------------------------------------------------------
# synthetic exercises (explicitly NOT official case results)
# ---------------------------------------------------------------------------
def synthetic_inputs(root: Path) -> tuple[Path, Path, Path]:
    inp, work, out = root / "input", root / "work", root / "output"
    inp.mkdir(parents=True, exist_ok=True)
    (inp / "case.json").write_text(json.dumps({
        "case_id": "SYNTHETIC-EXAMPLE",
        "output_contract": {"main_result": "", "draft": ""},
        "task": "Write introduction and related work for a synthetic scaling study.",
    }, ensure_ascii=False), encoding="utf-8")
    (inp / "task.md").write_text(
        "SYNTHETIC EXAMPLE ONLY. Write background, related work, gap and contributions.\n",
        encoding="utf-8")
    (inp / "p1.md").write_text(
        "Graph networks use message passing and are limited to small graphs under 100 nodes.\n",
        encoding="utf-8")
    (inp / "p2.md").write_text(
        "Transformer encoders scale to long sequences but require large labelled datasets.\n",
        encoding="utf-8")
    (inp / "own.md").write_text(
        "Our method evaluates condition X on Table 2 with 1,000-node graphs.\n",
        encoding="utf-8")
    return inp, work, out


def synthetic_draft() -> dict:
    matrix = {"grouping_basis": "method route", "works": [
        {"work_id": "W1", "authors": "A. Author", "year": "2024", "venue_source": "NeurIPS",
         "route": "graph", "problem": "scalability", "method": "message passing",
         "data_or_setting": "small graphs", "conclusion": "limited scale",
         "limitation": "limited to small graphs under 100 nodes",
         "source_id": "p1.md",
         "quote": "Graph networks use message passing and are limited to small graphs under 100 nodes."},
        {"work_id": "W2", "authors": "B. Author", "year": "2025", "venue_source": "ICLR",
         "route": "transformer", "problem": "scalability", "method": "attention",
         "data_or_setting": "long sequences", "conclusion": "needs labels",
         "limitation": "require large labelled datasets",
         "source_id": "p2.md",
         "quote": "Transformer encoders scale to long sequences but require large labelled datasets."},
    ]}
    gap_map = {
        "gap_chain": [{"observed_limitation": "limited to small graphs under 100 nodes",
                       "supported_by": ["W1", "W2"],
                       "inferred_gap": "no evaluation on 1,000-node graphs without large labels",
                       "addressed_by": "we evaluate condition X on 1,000-node graphs"}],
        "contributions": [{"claim": "we evaluate 1,000-node graphs",
                           "evidence_location": "Table 2", "source_id": "own.md",
                           "scope_limit": "only condition X"}],
    }
    evidence = {"anchors": [
        {"anchor_id": "E1", "claim": "graph methods are limited to small graphs",
         "source_id": "p1.md", "paragraph_id": "p0001", "location": "p1.md:p0001",
         "quote": "Graph networks use message passing and are limited to small graphs under 100 nodes.",
         "status": "reported"},
        {"anchor_id": "E2", "claim": "transformers need large labelled datasets",
         "source_id": "p2.md", "paragraph_id": "p0001", "location": "p2.md:p0001",
         "quote": "Transformer encoders scale to long sequences but require large labelled datasets.",
         "status": "reported"},
        {"anchor_id": "E3", "claim": "our evaluation covers 1,000-node graphs",
         "source_id": "own.md", "paragraph_id": "p0001", "location": "own.md:p0001",
         "quote": "Our method evaluates condition X on Table 2 with 1,000-node graphs.",
         "status": "reported"},
    ]}
    draft_md = "\n".join([
        "## 研究背景 Background",
        "Scaling graph learning beyond 100-node graphs is unresolved for message-passing models. " * 6,
        "## 相关工作 Related Work",
        "Two method routes dominate and differ in data needs. [W1] [W2] " * 5,
        "## 研究空白 Research Gap",
        "Both routes fail on large graphs without large labels. [E1] [E2] " * 5,
        "## 本文贡献 Contributions",
        "We report Table 2 results on 1,000-node graphs under condition X. [E3] " * 5,
        "",
    ])
    quote = "Graph networks use message passing and are limited to small graphs under 100 nodes."
    item = {"claim": "Graph networks are limited to small graphs.", "source_id": "p1.md",
            "paragraph_id": "p0001", "location": "p1.md:p0001", "quote": quote,
            "status": "reported"}
    draft = {
        "case_id": "SYNTHETIC-EXAMPLE", "status": "success",
        "summary": "Synthetic self-test only; not an official case result.",
        "sources": [{"source_id": "p1.md", "paragraph_id": "p0001", "location": "p1.md:p0001"}],
        "uncertainty": ["SYNTHETIC EXAMPLE ONLY - no official case material was used."],
        "change_records": [{"step": "selftest", "action": "synthetic end-to-end walkthrough",
                            "result": "success"}],
        "items": [dict(item, claim=item["claim"] + " (%d)" % i) for i in range(3)],
        "artifacts": {
            "introduction_draft.md": draft_md,
            "related_work_matrix.json": matrix,
            "gap_and_contribution_map.json": gap_map,
            "evidence_map.json": evidence,
            "result.json": "placeholder; overwritten by finalize\n",
        },
    }
    return {"draft": draft, "matrix": matrix, "gap_map": gap_map,
            "evidence": evidence, "draft_md": draft_md}


def run_end_to_end(root: Path, corrupt: bool = False) -> dict:
    inp, work, out = synthetic_inputs(root)
    info = discover(inp, work, out)
    bundle = synthetic_draft()
    if corrupt:
        bundle["evidence"]["anchors"][0]["quote"] = "This quote was fabricated and appears nowhere."
        bundle["draft"]["artifacts"]["evidence_map.json"] = bundle["evidence"]
    jdump(work / WORK_MATRIX, bundle["matrix"])
    jdump(work / WORK_GAP, bundle["gap_map"])
    jdump(work / WORK_EVIDENCE, bundle["evidence"])
    (work / WORK_DRAFT_MD).write_text(bundle["draft_md"], encoding="utf-8")
    draft_path = work / "draft.json"
    jdump(draft_path, bundle["draft"])
    outcome = finalize(draft_path, work, out)
    result = jload(out / "result.json", {}) or {}
    return {
        "blocks": info["blocks"], "status": outcome["status"],
        "passed": outcome["passed"], "artifacts": outcome["artifacts"],
        "blocking_codes": sorted({b.get("code") for b in outcome.get("blocking", [])}),
        "result_fields_present": all(k in result for k in REQUIRED_RESULT_FIELDS + ["output_contract"]),
        "artifact_files_exist": all((out / n).is_file() for n in REQUIRED_ARTIFACTS),
    }


def selftest() -> dict:
    with tempfile.TemporaryDirectory(prefix="skill-selftest-") as tmp:
        root = Path(tmp)
        good = run_end_to_end(root / "good")
        assert good["blocks"] >= 3, good
        assert good["passed"] and good["status"] == "success", good
        assert good["artifact_files_exist"] and good["result_fields_present"], good
        bad = run_end_to_end(root / "bad", corrupt=True)
        assert not bad["passed"], bad
        assert bad["status"] == "partial", "status must be downgraded when the gate blocks"
        assert "claim_not_supported" in bad["blocking_codes"], bad
        return {"selftest": "passed", "synthetic_only": True,
                "cases": {"positive": good, "negative": bad}}


def demo(work: Path, output: Path) -> dict:
    """Full synthetic walkthrough in caller-supplied directories."""
    work.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="skill-demo-") as tmp:
        root = Path(tmp)
        good = run_end_to_end(root / "good")
        bad = run_end_to_end(root / "bad", corrupt=True)
    mod = load_specialist()
    gate = mod.selftest() if mod else {"selftest": "unavailable"}
    return {"demo": "passed", "synthetic_only": True,
            "positive": good, "negative": bad, "gate_selftest": gate,
            "note": "No official case, score, benchmark or credential is involved."}


# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser(description=DOMAIN + " evidence-preserving pipeline")
    sub = ap.add_subparsers(dest="command")
    p = sub.add_parser("inspect")
    p.add_argument("--input", default="/input"); p.add_argument("--work", default="/app/work")
    p.add_argument("--output", default="/app/output")
    p = sub.add_parser("validate")
    p.add_argument("--draft", required=True); p.add_argument("--work", default="/app/work")
    p.add_argument("--output", default="/app/output")
    p = sub.add_parser("finalize")
    p.add_argument("--draft", required=True); p.add_argument("--work", default="/app/work")
    p.add_argument("--output", default="/app/output")
    sub.add_parser("selftest")
    p = sub.add_parser("demo")
    p.add_argument("--work", default="/tmp/skill-demo/work")
    p.add_argument("--output", default="/tmp/skill-demo/output")
    args = ap.parse_args()
    command = args.command or "selftest"
    try:
        if command == "inspect":
            result = discover(Path(args.input), Path(args.work), Path(args.output))
        elif command == "validate":
            result = validate(Path(args.draft), Path(args.work), Path(args.output))
        elif command == "finalize":
            result = finalize(Path(args.draft), Path(args.work), Path(args.output))
        elif command == "demo":
            result = demo(Path(args.work), Path(args.output))
        else:
            result = selftest()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:  # noqa: BLE001 - never raise into the harness
        print(json.dumps(structured_failure(command, exc), ensure_ascii=False, indent=2))
        return 0


if __name__ == "__main__":
    sys.exit(main())
