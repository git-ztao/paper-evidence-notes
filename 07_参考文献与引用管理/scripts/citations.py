#!/usr/bin/env python3
"""Prepare, apply and independently check a reference-management plan."""
import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from contract import assemble, output_fields
from library import csl, dig, dump, read, render_ris
from manuscript import (_ignored, apply_edits, bibliography_bounds, bibliography_entry, inventory,
                        plan_edits, ref_key, render_marker, style_data)
from reconcile import Evidence, build_library, resolve_path


VERSION = "1.1.0"


def json_file(path):
    data = json.loads(read(path))
    if not isinstance(data, dict):
        raise ValueError(f"{path} requires a JSON object")
    return data


def load_plan(path):
    full = path.resolve()
    plan = json_file(full)
    if not isinstance(plan.get("manuscript"), str):
        raise ValueError("plan requires a manuscript file path")
    for field in ("libraries", "edits", "merges", "case_specific_markers", "export_formats"):
        if field in plan and not isinstance(plan[field], list):
            raise ValueError(f"{field} must be an array")
    if any(kind != "ris" for kind in plan.get("export_formats", [])):
        raise ValueError("export_formats can request RIS in addition to default CSL JSON")
    style = plan.get("style", "numeric")
    if style not in {"numeric", "numeric-super", "author-year", "footnote", "csl"}:
        raise ValueError(f"unsupported style {style}; use csl with an explicit style file for an exact publication style")
    return plan, full.parent


def load_manuscript(plan, base):
    target = resolve_path(plan["manuscript"], base)
    if target.suffix.casefold() not in {".md", ".markdown", ".txt"}:
        raise ValueError("the edit engine expects UTF-8 Markdown or text; preserve original structure when normalizing other formats")
    body = read(target)
    if not body.strip() or "\x00" in body:
        raise ValueError("empty or invalid text manuscript")
    item = {"file": plan.get("manuscript_origin", plan["manuscript"]), "sha256": dig(target), "locator": "whole file"}
    if item["file"] != plan["manuscript"]:
        original = resolve_path(item["file"], base)
        item = {"file": plan["manuscript"], "sha256": dig(target), "locator": "working text; line anchors use this file",
                "derived_from": {"file": item["file"], "sha256": dig(original)}}
    return body.splitlines(), target, item


def prepare(args):
    plan, base = load_plan(args.plan)
    lines, _, origin = load_manuscript(plan, base)
    evidence = Evidence(base)
    refs, canonical, _, pairs, changes, uncertainty = build_library(plan, base, evidence)
    data = {"manuscript": origin, "lines": len(lines), "inventory": list(inventory(lines, set(_ignored(lines)) | bibliography_bounds(plan, lines))),
            "records": refs, "canonical_records": list(canonical.values()), "merge_candidates": pairs, "change_log": changes, "uncertainty": uncertainty}
    if args.to:
        args.to.parent.mkdir(parents=True, exist_ok=True)
        dump(args.to, data)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))


def _safe_status(checks, obligations):
    if not checks and not obligations:
        return "completed"
    return "partial"


def _run_csl(plan, base, stage, keyed, output):
    if not isinstance(plan.get("csl"), str):
        raise ValueError("style csl needs a supplied or locally available .csl path")
    style = resolve_path(plan["csl"], base)
    if style.suffix.casefold() != ".csl" or not style.is_file():
        raise ValueError("CSL style file does not exist")
    for item in ("locale", "pandoc"):
        if item in plan and not isinstance(plan[item], str):
            raise ValueError(f"{item} must be a string")
    try:
        version = subprocess.run([plan.get("pandoc", "pandoc"), "--version"], capture_output=True, check=True, text=True, timeout=10).stdout.splitlines()[0]
        command = [plan.get("pandoc", "pandoc"), "-f", "markdown", "-t", "markdown", "--wrap=none", "--citeproc", "--sandbox",
                   "--csl", str(style), "--bibliography", str(stage / "references.csl.json"), "-o", str(output), str(keyed)]
        if plan.get("locale"):
            command.extend(["-M", "lang=" + plan["locale"]])
        proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
        if proc.returncode:
            raise ValueError("Pandoc citeproc: " + proc.stderr.strip()[-1000:])
        if not output.is_file() or not read(output).strip() or re.search(r"citation .+ not found", proc.stderr, re.I):
            raise ValueError("Pandoc output missing or unresolved citeproc reference")
        return {"style_file": plan["csl"], "style_sha256": dig(style), "tool": version, "stderr": proc.stderr.strip()}
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"could not run exact CSL formatting: {exc}") from exc


def _provenance(checks, articles, citations, changes):
    found = []
    for item in [checks, *articles, *changes, *citations]:
        def visit(value):
            if isinstance(value, list):
                for child in value:
                    visit(child)
            elif isinstance(value, dict):
                if "file" in value and "sha256" in value:
                    p = {k: value[k] for k in ("file", "sha256", "line", "end_line", "locator", "source_uri", "endpoint", "retrieved_utc", "record", "upstream_locator", "derived_from") if k in value}
                    if p not in found:
                        found.append(p)
                else:
                    for child in value.values():
                        if isinstance(child, (list, dict)):
                            visit(child)
        visit(item)
    return found


def execute(args):
    plan, base = load_plan(args.plan)
    case_path = args.case or (resolve_path(plan["case"], base) if plan.get("case") else None)
    case = json_file(case_path) if case_path else {"case_id": plan.get("case_id")}
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=True)
    lines, original, man_source = load_manuscript(plan, base)
    evidence = Evidence(base)
    originals, refs, lookup, pairs, changes, uncertainty = build_library(plan, base, evidence)
    skip_bib = bibliography_bounds(plan, lines)
    heading = plan.get("bibliography_heading", "参考文献" if plan.get("locale", "").startswith("zh") else "References")
    if not isinstance(heading, str) or not heading.strip() or "\n" in heading:
        raise ValueError("bibliography_heading must be one line")
    # Explicit bounds prevent the original bibliography from coexisting with a second numbered list.
    if not skip_bib:
        headings = [i for i, text in enumerate(lines, 1) if i not in set(_ignored(lines)) and re.fullmatch(r"\s*(?:#{1,6}\s*)?(?:references|bibliography|参考文献|引用文献|文献目录)\s*[:：]?\s*#*\s*", text, re.I)]
        if headings:
            raise ValueError(f"original bibliography heading at line(s) {headings}; declare exact bibliography_range including its heading")
    edits, candidates, advice, risks = plan_edits(plan, lines, plan["manuscript"], skip_bib, lookup, evidence)
    changes.extend(advice)
    uncertainty.extend(risks)
    old_unresolved = [u for u in risks if u["code"] == "marker_not_reviewed"]
    style = plan.get("style", "numeric")
    route = "pandoc" if style == "csl" else "internal"
    preview_mode = old_unresolved and style in {"numeric", "numeric-super", "footnote", "csl"}
    if preview_mode:
        route = "pandoc"
        uncertainty.append({"code": "numbering_withheld", "detail": "a legacy marker could still be a citation; output retains it and shows new citations as stable reference keys until it is reviewed"})
    order, nums, author_year = style_data(edits, refs, style)
    bibliography = [bibliography_entry(refs[k], style, nums[k], author_year.get(k, {})) for k in order]
    if style == "footnote":
        bibliography = [f"[^ref{nums[k]}]: " + line.partition("] ")[2] for line, k in zip(bibliography, order)] + [""] + bibliography
    output_text, trace = apply_edits(lines, edits, bibliography, nums, author_year, skip_bib,
                                     style, route, heading)
    if skip_bib:
        changes.append({"action": "replace_bibliography", "before": {"file": plan["manuscript"], "line": min(skip_bib), "end_line": max(skip_bib)},
                        "old_lines": [lines[i - 1] for i in sorted(skip_bib)], "new_records": [ref_key(k) for k in order]})
    changes.extend(trace)
    requested_status_notes = plan.get("uncertainty", [])
    if not isinstance(requested_status_notes, list):
        raise ValueError("uncertainty must be an array")
    uncertainty.extend(requested_status_notes)
    if pairs:
        uncertainty.extend({"code": "duplicate_needs_review", **p} for p in pairs)
    for k in order:
        verdict = refs[k]["metadata_verification"]
        if verdict["state"] != "metadata_verified" or verdict.get("missing_fields"):
            uncertainty.append({"code": "external_metadata_unconfirmed", "ref": k, "metadata": verdict})
    if not order and not any(e["action"] == "remove" for e in edits):
        uncertainty.append({"code": "no_citations_applied", "detail": "no source-backed citation edits were accepted"})
    if plan.get("manuscript_origin"):
        uncertainty.append({"code": "normalized_manuscript", "detail": "line trace refers to the working text. Confirm the required source-format rendering and format fidelity separately."})

    produced = {}
    with tempfile.TemporaryDirectory(prefix=".citation-stage-", dir=output) as tmp:
        stage = Path(tmp)
        bibpath = stage / "references.csl.json"
        cited_refs = [{**refs[k], "citation_key": ref_key(k), "number": nums[k], "author_year": author_year.get(k)} for k in order]
        bib = [csl({**row, "canonical_key": row["citation_key"]}) for row in cited_refs]
        if len({row["id"] for row in bib}) != len(bib):
            raise ValueError("derived bibliography key collision; use more digest characters")
        dump(bibpath, bib)
        produced["bibliography"] = bibpath
        if "ris" in plan.get("export_formats", []):
            ris = stage / "references.ris"
            ris.write_text(render_ris(cited_refs), encoding="utf-8", newline="\n")
            produced["ris_export"] = ris
        plain = stage / "manuscript.md"
        plain.write_text(output_text, encoding="utf-8", newline="\n")
        csl_run = None
        if style == "csl" and not preview_mode:
            keyed = stage / "manuscript-keyed.md"
            plain.replace(keyed)
            produced["keyed_manuscript"] = keyed
            try:
                csl_run = _run_csl(plan, base, stage, keyed, plain)
            except (OSError, ValueError) as exc:
                uncertainty.append({"code": "csl_format_incomplete", "detail": str(exc)})
                plain.write_bytes(keyed.read_bytes())
        produced["manuscript"] = plain
        for change in trace:
            change["after"]["file"] = "manuscript-keyed.md" if csl_run else "manuscript.md"
        mp = stage / "changes.diff"
        original_text, manuscript_text = read(original), read(plain)
        # For an exact CSL run the stable-key diff isolates citation edits from formatter reflow.
        diff_text = read(produced["keyed_manuscript"]) if csl_run else manuscript_text
        mp.write_text("".join(difflib.unified_diff(original_text.splitlines(True), diff_text.splitlines(True),
                                                 fromfile=plan["manuscript"], tofile="manuscript-keyed.md" if csl_run else "manuscript.md")), encoding="utf-8", newline="\n")
        produced["diff"] = mp
        checks = {"recognized_original_patterns": len(candidates), "unreviewed_original_patterns": len(old_unresolved),
                  "accepted_citation_actions": len(trace), "cited_records": len(cited_refs), "all_structured_links_resolve": all(x["ref"] in nums for t in trace for x in t["references"]),
                  "bibliography_numbers_contiguous": None if route == "pandoc" or style == "author-year" else list(nums.values()) == list(range(1, len(order) + 1)),
                  "exact_csl_render": csl_run, "content_assessment": "agent judgment with exact source quotes; the script verifies anchors and links"}
        audit_data = {"tool_version": VERSION, "style": style, "render_route": route, "check_artifacts": {"case": str(case_path) if case_path else None},
                      "original_manuscript": man_source, "original_candidate_markers": candidates,
                      "library_snapshots": originals, "canonical_library": list(refs.values()), "cited_references": cited_refs,
                      "not_cited": [ref_key(k) for k in refs if k not in nums], "citation_map": trace, "change_log": changes,
                      "checks": checks, "uncertainty": uncertainty}
        audit = stage / "citation-audit.json"
        produced["audit"] = audit
        artifacts = {key: p.name for key, p in produced.items()}
        result = assemble({"status": _safe_status(uncertainty, []), "sources": _provenance(man_source, originals, trace, changes),
                           "uncertainty": uncertainty, "change_log": changes, "artifacts": artifacts,
                           "manuscript": manuscript_text, "bibliography": cited_refs, "citation_map": trace,
                           "metadata_checks": {k: refs[k]["metadata_verification"] for k in refs},
                           "deduplication": [x for x in changes if x["action"] == "merge"],
                           "renumbering": {key: nums[key] for key in order} if checks["bibliography_numbers_contiguous"] else {},
                           "audit": checks, "result": {"artifacts": artifacts, "summary": checks}}, case, plan.get("contract_fields", {}))
        audit_data["uncertainty"] = result["uncertainty"]
        dump(audit, audit_data)
        dump(stage / "result.json", result)
        for p in produced.values():
            os.replace(p, output / p.name)
        os.replace(stage / "result.json", output / "result.json")
    print(json.dumps({"status": result["status"], "out": str(output), "edited_citations": len(trace), "cited_records": len(order),
                      "uncertainty_count": len(result["uncertainty"])}, ensure_ascii=False))


def check(args):
    base = args.out.resolve()
    result = json_file(base / "result.json")
    audit = json_file(base / result["artifacts"]["audit"])
    bib = json.loads(read(base / result["artifacts"]["bibliography"]))
    result_case = json_file(args.case) if args.case else {"case_id": result["case_id"], "output_contract": result.get("output_contract")}
    missing, faults = [], []
    if result["case_id"] != result_case.get("case_id", result_case.get("id")):
        faults.append("case_id differs from input")
    if result.get("output_contract") != result_case.get("output_contract"):
        faults.append("embedded contract differs from input")
    for key in output_fields(result_case.get("output_contract")):
        if key not in result:
            missing.append(key)
    if missing:
        faults.append(f"missing contract fields: {missing}")
    keys = [item["id"] for item in bib]
    refs = audit["cited_references"]
    if bib != [csl({**row, "canonical_key": row["citation_key"]}) for row in refs]:
        faults.append("CSL field content differs from the audited bibliography")
    if result["artifacts"].get("ris_export") and read(base / result["artifacts"]["ris_export"]) != render_ris(refs):
        faults.append("RIS output differs from the audited bibliography")
    used = set()
    if len(keys) != len(set(keys)) or keys != [ref["citation_key"] for ref in refs]:
        faults.append("bibliography duplicate keys, or disagreement with citation audit")
    if audit["checks"]["bibliography_numbers_contiguous"] is True and [ref["number"] for ref in refs] != list(range(1, len(refs) + 1)):
        faults.append("numbering has a gap or duplicate")
    loaded_text = {}
    for t in audit["citation_map"]:
        filename = t["after"]["file"]
        loc, a, b = (t["after"][f] for f in ("line", "column", "end_column"))
        if filename not in loaded_text:
            loaded_text[filename] = read(base / filename).splitlines()
        text = loaded_text[filename]
        if not 1 <= loc <= len(text) or text[loc - 1][a - 1:b - 1] != t["rendered"]:
            faults.append(f"rendered marker {t['id']} drifted from its output anchor")
        for x in t["references"]:
            used.add(x["bibliography_key"])
            if not x["evidence"] or x["relation"] != "supports":
                faults.append(f"citation {t['id']} lacks a supports judgment or source quote")
    if used != set(keys):
        faults.append("dangling citation or uncited entry in synchronized bibliography")
    for filename in result["artifacts"].values():
        if not (base / filename).is_file():
            faults.append(f"missing artifact {filename}")
    if result["status"] == "completed" and result["uncertainty"]:
        faults.append("completed status conflicts with unresolved uncertainty")
    record = {"passed": not faults, "case_status": result["status"], "file_count": len(result["artifacts"]) + 1,
              "references_seen": len(keys), "anchors_checked": len(audit["citation_map"]), "issues": faults}
    print(json.dumps(record, ensure_ascii=False))
    return int(bool(faults))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    cmd = parser.add_subparsers(dest="command", required=True)
    p = cmd.add_parser("prepare", help="inventory source lines and import the reference library into a work JSON")
    p.add_argument("--plan", required=True, type=Path)
    p.add_argument("--to", type=Path)
    p.set_defaults(run=prepare)
    p = cmd.add_parser("apply", help="validate and apply the anchored edit plan")
    p.add_argument("--plan", required=True, type=Path)
    p.add_argument("--case", type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.set_defaults(run=execute)
    p = cmd.add_parser("check", help="re-open emitted files and verify their cross-references and status")
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--case", type=Path)
    p.set_defaults(run=check)
    args = parser.parse_args()
    try:
        return args.run(args) or 0
    except (OSError, TypeError, IndexError, KeyError, ValueError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
