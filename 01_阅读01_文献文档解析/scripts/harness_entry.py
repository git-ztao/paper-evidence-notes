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
    stack = [case]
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
                if os.path.exists(cand):
                    found.append(cand)
                else:
                    base = os.path.join(root, os.path.basename(node))
                    if os.path.exists(base):
                        found.append(base)
    if not found:
        for name in sorted(os.listdir(root)):
            if name.lower().endswith(READABLE):
                found.append(os.path.join(root, name))
    seen = set()
    out = []
    for f in sorted(found, key=lambda p: os.path.basename(p).lower()):
        key = os.path.abspath(f)
        if key not in seen:
            seen.add(key)
            out.append(key)
    return out


def case_id(case, fallback):
    for key in ("case_id", "id", "caseId", "name", "slug"):
        value = case.get(key)
        if isinstance(value, (str, int)) and str(value).strip():
            return str(value)
    return fallback


def main(argv=None):
    ap = argparse.ArgumentParser(description="run the skill under the harness")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--max-pages", type=int, default=400)
    args = ap.parse_args(argv)

    case, case_note = load_case(args.input)
    files = material_paths(args.input, case)
    base_id = case_id(case, os.path.splitext(os.path.basename(files[0]))[0]
                      if files else "case")
    if not files:
        payload = {"case_id": base_id, "status": "error",
                   "status_reason": ["输入目录内没有可解析的文档（pdf/docx/md/txt）",
                                     case_note or "case.json 未提供文件名"],
                   "skill": {"name": "paper-layout-reader",
                             "version": extract.SKILL_VERSION},
                   "documents": [], "uncertainty": [
                       {"kind": "parse_error",
                        "note": "请确认 /input 下有材料文件，或 case.json 中写明了路径"}]}
        lc.write_json(os.path.join(args.out, "result.json"), payload)
        sys.stderr.write("no material found under %s\n" % args.input)
        return 2

    documents = []
    for path in files:
        parsed = extract.parse(path, args.max_pages)
        cov = extract.coverage_report(parsed, parsed["src"])
        result = extract.build_result(path, parsed, cov,
                                      case_id=base_id if len(files) == 1 else None)
        extract.write_outputs(path, parsed, result, args.out)
        documents.append(result)

    merged = -1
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
            "uncertainty": [u for d in documents for u in d["uncertainty"]][:12],
        }
        merged = len(documents)

    if case:
        final["question"] = case.get("question") or case.get("task")
        final["input_contract"] = case.get("output_contract")
    if case_note:
        final.setdefault("status_reason", []).append(case_note)
    if "documents" not in final:
        final["documents"] = []

    lc.write_json(os.path.join(args.out, "result.json"), final)
    sys.stdout.write("harness: %s  case=%s  files=%d  -> %s\n"
                     % (final["status"], final["case_id"], len(documents),
                        os.path.join(args.out, "result.json")))
    return 0 if final["status"] in ("success", "partial") else 1


if __name__ == "__main__":
    sys.exit(main())
