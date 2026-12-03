"""Harbor entry point: /input/case.json -> /app/output/result.json.

Order of work, which mirrors how the chapter should be written:

  1. collect the fact base from every config/log/table/note in the input;
  2. if the case supplies a draft, check it against that fact base;
     if not, generate the evidence-bound skeleton the author will fill in;
  3. report status, gaps, findings and the artifacts, with file:line sources.

Nothing is written into the chapter that the fact base does not contain; a
missing field becomes `待作者确认`, never a plausible number.
"""

import argparse
import csv
import io
import json
import os
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import facts as fx                                      # noqa: E402
import plan_sections as pz                              # noqa: E402
import check_draft as ck                                # noqa: E402
import evidence_audit as ea                             # noqa: E402

FACT_EXT = tuple(fx.READERS)


def find_inputs(root, case):
    root = Path(root).resolve()
    known = {"case.json", "task.md", "result.json", "facts.json", "outline.json",
             "evidence-map.json", "methods-and-experiments.md", "skeleton.md", "params.csv"}
    named, drafts, missing = set(), set(), []
    declarations = {k: v for k,v in case.items() if k not in {"output_contract", "expected_output", "task",
                                                              "question", "task_description", "prompt", "constraints"}}

    def descend(value, role=""):
        if isinstance(value, dict):
            localrole = value.get("role", value.get("type", role))
            for k, v in value.items():
                descend(v, k if "draft" in k.lower() or "草稿" in k else localrole)
        elif isinstance(value, list):
            for item in value:
                descend(item, role)
        elif isinstance(value, str) and Path(value).suffix.lower() in FACT_EXT and "\n" not in value:
            rel = value.replace("\\", "/")
            if rel.startswith("/input/"):
                rel = rel[7:]
            try:
                path = ea.below(root, rel)
            except ValueError:
                missing.append(value)
                return
            if path.name.lower() in known:
                return
            if not path.is_file():
                missing.append(value)
                return
            label = str(role).lower() + " " + path.name.lower()
            (drafts if "draft" in label or "草稿" in label else named).add(path)

    descend(declarations)
    if not named and not missing:
        for path in root.rglob("*"):
            if (path.is_file() and path.resolve().is_relative_to(root) and path.suffix.lower() in FACT_EXT
                    and path.name.lower() not in known and "environment" not in path.relative_to(root).parts):
                (drafts if "draft" in path.name.lower() or "草稿" in path.name else named).add(path)
    return sorted(named - drafts), sorted(drafts), sorted(set(missing))


def dump(path, payload):
    tmp = path.with_name(path.name + ".pending")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)


def read(path):
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("JSON input must be an object")
    return value


def keys(contract):
    if isinstance(contract, list):
        output = {}
        for row in contract:
            if isinstance(row, str):
                output[row] = None
            elif isinstance(row, dict):
                key = row.get("name") or row.get("field") or row.get("key")
                if isinstance(key, str):
                    output[key] = row
        return output
    if isinstance(contract, dict):
        required = keys(contract.get("required", []))
        for k in ("properties", "fields", "required_fields"):
            if k in contract:
                return {**required, **keys(contract[k])}
        if contract.get("type") == "object" or "$schema" in contract:
            return required
        return contract
    return {}


def conforms(value, spec):
    aliases = {"str": "string", "list": "array", "dict": "object", "int": "integer", "bool": "boolean"}
    if isinstance(spec, str):
        spec = {"type": aliases.get(spec, spec)}
    if not isinstance(spec, dict):
        return True
    types = {"string": str, "array": list, "object": dict, "integer": int,
             "number": (float,int), "boolean": bool, "null": type(None)}
    typ = spec.get("type")
    if isinstance(typ, list):
        if not any(conforms(value, x) for x in typ):
            return False
    elif isinstance(typ, str) and typ in types:
        if not isinstance(value, types[typ]) or typ in {"number", "integer"} and type(value) is bool:
            return False
    if "enum" in spec and isinstance(spec["enum"], list) and value not in spec["enum"]:
        return False
    if "const" in spec and value != spec["const"]:
        return False
    if isinstance(value, dict):
        if not all(k in value for k in spec.get("required", [])):
            return False
        if isinstance(spec.get("properties"), dict):
            if spec.get("additionalProperties") is False and set(value)-set(spec["properties"]):
                return False
            return all(k not in value or conforms(value[k], v) for k, v in spec["properties"].items())
    if isinstance(value, list) and isinstance(spec.get("items"), dict):
        return all(conforms(v, spec["items"]) for v in value)
    return True


def fill_contract(result, contract, custom):
    fields = keys(contract)
    aliases = {"manuscript": "chapter", "manuscript_path": "chapter", "chapter_path": "chapter",
               "methods_section": "chapter", "evidence": "evidence_map", "changes": "change_log"}
    for key, hint in fields.items():
        if key == "status":
            continue
        val = result.get(key, custom.get(key, result.get(aliases.get(key))))
        if val is None or not conforms(val, hint):
            # Keep explicitly declared missing fields visible; partial means type/meaning still unresolved.
            if key not in result:
                result[key] = None
            result["uncertainty"].append({"kind": "contract_field_unresolved", "field": key})
        else:
            result[key] = val
    if result["status"] == "success" and result["uncertainty"]:
        result["status"] = "partial"
    enum = fields.get("status")
    if isinstance(enum, dict) and isinstance(enum.get("enum"), list):
        state = result["status"]
        alternates = {"success": ("complete","completed","ok"),
                      "partial": ("partially_completed","incomplete"),
                      "error": ("failed","blocked","unable_to_determine")}
        if state not in enum["enum"]:
            option = next((s for s in alternates[state] if s in enum["enum"]), None)
            if option:
                result["status"] = option
            else:
                result["uncertainty"].append({"kind": "contract_status_unresolved", "actual": state})


def main(argv=None):
    ap = argparse.ArgumentParser(description="write/check a methods chapter")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--draft", type=Path, help="Editable revision/generated Markdown from work directory")
    ap.add_argument("--evidence-plan", type=Path, help="Reviewed manifest; see references/evidence-workflow.md")
    args = ap.parse_args(argv)
    root, out = Path(args.input).resolve(), Path(args.out).resolve()
    if out == root or root in out.parents:
        ap.error("--out must stay outside immutable input")
    out.mkdir(parents=True, exist_ok=True)
    case, plan, initial = {}, {}, []
    case_path = root / "case.json"
    if case_path.is_file():
        try:
            case = read(case_path)
        except (OSError, ValueError) as e:
            initial.append({"kind": "invalid_case", "detail": str(e)})
    case_id = case.get("case_id", case.get("id", "methods-case"))
    facts_files, drafts, missing = find_inputs(root, case)
    if args.draft:
        facts_files = [p for p in facts_files if p.resolve() != args.draft.resolve()]
    if missing:
        initial.append({"kind": "input_missing_or_outside_root", "files": missing})
    collected, meta = fx.collect(facts_files, root=root)
    payload = {"skill": {"name": "methods-section-writer", "version": fx.VERSION},
               "facts": collected, "documents": meta, "gaps": fx.gaps(collected),
               "counts": {"facts": len(collected),
                          "numeric": sum(1 for f in collected
                                         if f["value"] is not None),
                          "confirmed": sum(1 for f in collected
                                           if f["status"] == "confirmed")}}
    dump(out / "facts.json", payload)
    skeleton, outline = pz.build(payload)
    (out / "skeleton.md").write_text(skeleton, encoding="utf-8")
    with (out / "params.csv").open("w", encoding="utf-8", newline="") as fh:
        csv.writer(fh).writerows(pz.params_csv(collected))
    dump(out / "outline.json", {"sections": outline, "gaps": payload["gaps"]})
    artifacts = ["facts.json", "skeleton.md", "params.csv", "outline.json", "result.json"]
    drafted = args.draft or (drafts[0] if len(drafts) == 1 else None)
    if not drafted and len(drafts) > 1:
        initial.append({"kind": "ambiguous_manuscripts", "files": [p.relative_to(root).as_posix() for p in drafts]})
    report, scoped, chapter = None, None, None
    if drafted:
        try:
            if args.evidence_plan:
                plan = read(args.evidence_plan)
                scoped = ea.audit(root, drafted, plan, {p.resolve() for p in facts_files})
                dump(out / "evidence-map.json", scoped)
                artifacts.append("evidence-map.json")
                dump(out / "reproduction.json", scoped["reproduction"])
                artifacts.append("reproduction.json")
            else:
                report = ck.check(str(drafted), payload)
                initial.append({"kind": "scoped_evidence_not_reviewed",
                                "detail": "Only the legacy precheck was run; provide --evidence-plan."})
            draft_text = drafted.read_text(encoding="utf-8-sig")
            if draft_text.strip():
                chapter = "methods-and-experiments.md"
                (out / chapter).write_text(draft_text, encoding="utf-8")
                artifacts.append(chapter)
        except (OSError, ValueError, TypeError, AttributeError) as e:
            initial.append({"kind": "draft_or_plan_invalid", "detail": str(e)})
    else:
        initial.append({"kind": "manuscript_not_written", "detail": "Current artifacts are the plan and facts, not a methods manuscript."})

    unreadable = [m["file"] for m in meta if m.get("error")]
    if unreadable:
        initial.append({"kind": "unreadable_source", "files": unreadable})
    if scoped:
        initial.extend({"kind": entry["state"], "field": key, "detail": entry["reason"]}
                       for key,entry in scoped["gap_dispositions"].items())
        original_hashes = {p["file"]: p.get("sha256") for p in meta}
        for p, digest in scoped["source_sha256"].items():
            if digest != original_hashes.get(p):
                initial.append({"kind": "source_changed_during_audit", "file": p})
    elif payload["gaps"] and not scoped:
        initial.append({"kind": "mechanical_gap_suggestions", "fields": [g["category"] for g in payload["gaps"]]})
    findings = scoped["findings"] if scoped else report["findings"] if report else []
    errors = [f for f in findings if f["severity"] == "error"]
    if errors:
        initial.append({"kind": "audit_errors", "count": len(errors)})
    status = "error" if not collected and not (scoped and scoped["claims"]) else "partial" if initial or not chapter else "success"
    if status == "error":
        initial.append({"kind": "no_reviewable_fact_base"})
    changes = [{"step": "fact_collection", "detail": "Collected supplied files without executing experiment commands."}]
    if chapter:
        changes.append({"step": "editable_chapter", "detail": "Preserved exact Agent-reviewed Markdown in output."})
    if scoped:
        changes.append({"step": "source_replay", "detail": "Replayed declared support quotes and origins."})

    result = {
        "case_id": case_id,
        "skill": payload["skill"],
        "question": case.get("question") or case.get("task"),
        "status": status,
        "status_reason": ["已生成可编辑章节和可重放证据附表。" if status == "success"
                          else "详见 uncertainty；不得将准备阶段或部分输出作为完整成稿。"],
        "inputs": {"facts_files": [p.relative_to(root).as_posix() for p in facts_files],
                   "draft": os.path.basename(drafted) if drafted else None},
        "facts": {"counts": payload["counts"], "by_category": _by_cat(collected),
                  "path": "facts.json"},
        "gaps": [{"field": field, **item} for field, item in scoped["gap_dispositions"].items()] if scoped else payload["gaps"],
        "findings": findings,
        "checks": ({"numbers_checked": report["numbers_checked"],
                    "citations": report["citations"],
                    "errors": report["counts"]["error"],
                    "warns": report["counts"]["warn"]} if report else {"claims": len(scoped["claims"]), "errors": len(errors)} if scoped else {}),
        "chapter": chapter, "evidence_map": "evidence-map.json" if scoped else None,
        "reproduction": "reproduction.json" if scoped else None,
        "artifacts": artifacts, "sources": meta, "change_log": changes,
        "uncertainty": initial,
    }
    contract_values = plan.get("contract_values")
    fill_contract(result, case.get("output_contract", {}), contract_values if isinstance(contract_values, dict) else {})
    if result["status"] == "partial":
        result["status_reason"] = ["详见 uncertainty；材料、审核或输出契约仍有未决项。"]
    dump(out / "result.json", result)
    sys.stdout.write("harness: %s case=%s facts=%d %s\n"
                     % (result["status"], case_id, len(collected),
                        "checked=%s" % os.path.basename(drafted) if drafted
                        else "skeleton generated"))
    return 0 if status in ("success", "partial") else 1


def _by_cat(collected):
    out = {}
    for fact in collected:
        out[fact["category"]] = out.get(fact["category"], 0) + 1
    return out


if __name__ == "__main__":
    sys.exit(main())
