"""Harbor entry point: /input/case.json -> /app/output/result.json.

The evaluator runs the skill on fixed cases with the same layout every time:

    /input/case.json     the case descriptor (id, question, material paths)
    /input/*             the actual PDFs, no pre-extracted text
    /app/output/         where the result must land

This wrapper makes the skill work without the agent having to guess paths: it
finds the descriptor, locates every readable material it mentions (or every
document sitting next to it), parses each one, and writes a single result.json
whose `documents[]` holds one entry per file plus a merged `material` view.

    python scripts/harness_entry.py                     # uses the defaults
    python scripts/harness_entry.py --input /input --out /app/output

If the descriptor cannot be found the script still parses whatever documents
exist, and says in `status_reason` that the case id is unknown -- it never
invents one.
"""

import argparse
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import extract                                          # noqa: E402
import lib_common as lc                                 # noqa: E402

READABLE = (".pdf", ".docx", ".md", ".markdown", ".txt")


def load_case(root):
    path = os.path.join(root, "case.json")
    if not os.path.exists(path):
        return {}, "case.json not found"
    try:
        with io.open(path, encoding="utf-8-sig") as fh:
            case = json.load(fh)
    except Exception as exc:                            # noqa: BLE001
        return {}, "case.json unreadable: %s" % exc
    return case if isinstance(case, dict) else {}, ""


def material_paths(root, case):
    """Documents to parse: whatever the case names, else everything readable."""
    found = []
    root = os.path.realpath(root)
    stack = [{k: v for k, v in case.items() if k not in {"output_contract", "task", "question"}}]
    missing = []
    mentioned = False
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, str):
            low = node.lower()
            if low.endswith(READABLE):
                cand = node if os.path.isabs(node) else os.path.join(root, node)
                mentioned = True
                resolved = os.path.realpath(cand)
                if (os.path.isfile(resolved) and
                        os.path.commonpath([root, resolved]) == root and
                        os.path.basename(resolved).casefold() != "task.md"):
                    found.append(cand)
                else:
                    missing.append(node)
    if not mentioned and os.path.isdir(root):
        for directory, subdirectories, names in os.walk(root, followlinks=False):
            subdirectories[:] = [v for v in subdirectories
                                 if not os.path.islink(os.path.join(directory, v))]
            for name in sorted(names):
                candidate = os.path.join(directory, name)
                if name.lower().endswith(READABLE) and name.lower() != "task.md" and not os.path.islink(candidate):
                    found.append(candidate)
    seen = set()
    out = []
    for f in sorted(found, key=str.casefold):
        key = os.path.realpath(f)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out, missing


def case_id(case, fallback=None):
    for key in ("case_id", "id", "caseId"):
        value = case.get(key)
        if (type(value) is int) or (isinstance(value, str) and value.strip()):
            return value
    return fallback


def contract_specs(value):
    if isinstance(value, list):
        specs = {}
        for item in value:
            if isinstance(item, str):
                specs[item] = {}
            elif isinstance(item, dict):
                name = item.get("name") or item.get("field") or item.get("key")
                if isinstance(name, str):
                    specs[name] = item
        return specs
    if isinstance(value, dict):
        required = contract_specs(value.get("required", []))
        if isinstance(value.get("properties"), dict):
            return {**required, **value["properties"]}
        if "fields" in value:
            return {**required, **contract_specs(value["fields"])}
        return {**required, **{k: v for k, v in value.items()
                               if k not in {"type", "required", "title", "description",
                                            "$schema", "additionalProperties"}}}
    return {}


def shape_ok(value, spec):
    types = {"object": dict, "array": list, "number": (int, float),
             "integer": int, "string": str, "boolean": bool, "null": type(None)}
    if isinstance(spec, str):
        spec = {"type": spec}
    if not isinstance(spec, dict):
        return True
    kind = spec.get("type")
    options = kind if isinstance(kind, list) else [kind]
    if not any(x not in types or (isinstance(value, types[x]) and
               not (x in ("number", "integer") and type(value) is bool))
               for x in options if x is None or isinstance(x, str)):
        return False
    if isinstance(spec.get("enum"), list) and value not in spec["enum"]:
        return False
    if "const" in spec and value != spec["const"]:
        return False
    if isinstance(value, dict):
        props = spec.get("properties")
        if any(k not in value for k in spec.get("required", []) if isinstance(k, str)):
            return False
        if isinstance(props, dict):
            if spec.get("additionalProperties") is False and set(value) - set(props):
                return False
            return all(shape_ok(value[k], p) for k, p in props.items() if k in value)
    if isinstance(value, list) and isinstance(spec.get("items"), dict):
        return all(shape_ok(item, spec["items"]) for item in value)
    return True


def apply_contract(final, contract):
    specs = contract_specs(contract)
    misses = []
    aliases = {"change_records": "change_log", "changes": "change_log",
               "uncertainties": "uncertainty", "parsed_documents": "documents"}
    strict_top = isinstance(contract, dict) and contract.get("additionalProperties") is False
    status = specs.get("status")
    enum = status.get("enum") if isinstance(status, dict) else None
    raw_status = final["status"]
    statuses = {"success": ("success", "completed", "ok"),
                "partial": ("partial", "partially_completed"),
                "error": ("error", "failed", "unable_to_determine", "blocked")}
    def map_status(state):
        if not isinstance(enum, list):
            return state
        return next((x for x in statuses[state] if x in enum), state)
    for field, spec in specs.items():
        if field == "status":
            continue
        alias = aliases.get(field)
        present = field in final or (alias and alias in final)
        candidate = final.get(field, final.get(alias))
        if not present or not shape_ok(candidate, spec):
            misses.append(field)
            # Keep the true core result and mark other unmatched fields explicitly.
            if field not in final or field not in {"case_id", "sources", "uncertainty", "change_log"}:
                final[field] = None
        else:
            final[field] = candidate
    if not shape_ok(map_status(raw_status), status):
        misses.append("status")
    if misses:
        if isinstance(final.get("uncertainty"), list):
            final["uncertainty"].append({"kind": "unresolved_output_contract",
                                         "fields": misses,
                                         "note": "需按任务从实物核对并补齐；未填字段不是已完成的答案。"})
        if isinstance(final.get("status_reason"), list):
            final["status_reason"].append("部分案例字段需要人工或 Agent 补齐：" + "、".join(misses))
        if raw_status == "success":
            raw_status = "partial"
    final["status"] = map_status(raw_status)
    if strict_top:
        return {k: v for k, v in final.items() if k in specs or k == "case_id"}, raw_status
    return final, raw_status


def main(argv=None):
    ap = argparse.ArgumentParser(description="run the skill under the harness")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--max-pages", type=int, default=400)
    ap.add_argument("--ocr-lang", help="Optional offline Tesseract languages, e.g. chi_sim+eng")
    ap.add_argument("--tessdata", help="Local directory with .traineddata")
    args = ap.parse_args(argv)

    case, case_note = load_case(args.input)
    try:
        files, missing = material_paths(args.input, case)
    except (OSError, ValueError) as exc:
        files, missing = [], [str(exc)]
    base_id = case_id(case)
    if base_id is None:
        case_note = case_note or "case.json 未提供真实 case_id"
    if not files:
        payload = {"case_id": base_id, "status": "error",
                   "status_reason": ["输入目录内没有可解析的文档（pdf/docx/md/txt）",
                                     case_note or "case.json 未提供文件名"],
                   "skill": {"name": "paper-layout-reader",
                             "version": extract.SKILL_VERSION},
                   "documents": [], "sources": [], "change_log": [],
                   "uncertainty": [
                       {"kind": "parse_error",
                        "note": "请确认 /input 下有材料文件，或 case.json 中写明了路径"}]}
        if missing:
            payload["uncertainty"].append({"kind": "missing_material", "paths": missing})
        payload, _ = apply_contract(payload, case.get("output_contract"))
        lc.write_json(os.path.join(args.out, "result.json"), payload)
        sys.stderr.write("no material found under %s\n" % args.input)
        return 2

    documents = []
    failures = []
    for index, path in enumerate(files, 1):
        rel = os.path.relpath(path, args.input).replace(os.sep, "/")
        output = args.out if len(files) == 1 else os.path.join(args.out, "documents", "%03d" % index)
        try:
            parsed = extract.parse(path, args.max_pages, args.ocr_lang, args.tessdata)
            cov = extract.coverage_report(parsed, parsed["src"])
            result = extract.build_result(path, parsed, cov, case_id=base_id)
            result["case_id"] = base_id
            result["input"]["path"] = result["sources"][0]["path"] = rel
            names = extract.write_outputs(path, parsed, result, output)
            result["artifacts"] = [os.path.relpath(n, args.out).replace(os.sep, "/") for n in names]
            documents.append(result)
        except Exception as exc:                       # file failure does not erase other results
            failures.append({"kind": "parse_error", "path": rel, "note": str(exc)})

    if len(documents) == 1:
        # a single-material case stays flat for readability, but `documents`
        # is only a summary so the JSON cannot reference itself
        final = dict(documents[0])
        final["documents"] = [{"path": documents[0]["input"]["path"],
                               "pages": documents[0]["input"]["pages"],
                               "status": documents[0]["status"],
                               "title": documents[0]["document"]["title"]}]
    else:
        statuses = [d["status"] for d in documents]
        status = "success" if all(s == "success" for s in statuses) else (
            "partial" if any(s in ("success", "partial") for s in statuses)
            else "error")
        final = {
            "case_id": base_id,
            "skill": {"name": "paper-layout-reader",
                      "version": extract.SKILL_VERSION},
            "status": status,
            "status_reason": ["本案例含 %d 份材料，逐份结果见 documents[]"
                              % len(documents)],
            "documents": documents,
            "material": [{"path": d["input"]["path"], "pages": d["input"]["pages"],
                          "status": d["status"], "title": d["document"]["title"]}
                         for d in documents],
            "sources": [s for d in documents for s in d["sources"]],
            "change_log": [e for d in documents for e in d["change_log"]],
            "uncertainty": [u for d in documents for u in d["uncertainty"]],
            "artifacts": [a for d in documents for a in d["artifacts"]],
        }

    if case:
        final["question"] = case.get("question") or case.get("task")
        final["input_contract"] = case.get("output_contract")
    if failures or missing:
        if final["status"] == "success":
            final["status"] = "partial"
        final["uncertainty"].extend(failures)
        if missing:
            final["uncertainty"].append({"kind": "missing_material", "paths": missing})
    if case_note:
        final.setdefault("status_reason", []).append(case_note)
        if final["status"] == "success":
            final["status"] = "partial"
    if "documents" not in final:
        final["documents"] = []

    final, actual_status = apply_contract(final, case.get("output_contract"))
    lc.write_json(os.path.join(args.out, "result.json"), final)
    sys.stdout.write("harness: %s  case=%s  files=%d  -> %s\n"
                     % (final.get("status", actual_status), final["case_id"], len(documents),
                        os.path.join(args.out, "result.json")))
    return 0 if actual_status in ("success", "partial") else 1


if __name__ == "__main__":
    sys.exit(main())
