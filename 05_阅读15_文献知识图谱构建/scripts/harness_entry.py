"""Harbor entry point: /input/case.json -> /app/output/result.json.

Reads the case descriptor, builds the graph from every document it finds,
validates it against those documents, exports GraphML/Markdown/HTML, and runs
the four standing queries so the result contains answers, not just structures.

    python scripts/harness_entry.py            # --input /input --out /app/output
"""

import argparse
import glob
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import material as mt                                   # noqa: E402
import kg_extract as kg                                 # noqa: E402
import kg_validate as kv                                # noqa: E402
import kg_query as kq                                   # noqa: E402
import kg_export as kx                                  # noqa: E402
import corpus                                           # noqa: E402

READABLE = (".pdf", ".docx", ".md", ".markdown", ".txt", ".csv", ".tsv")


def load_case(root):
    case = mt.read_json(os.path.join(root, "case.json"), {}) or {}
    note = "" if case else "case.json 缺失或不可解析，case_id 取文件名"
    return case, note


def find_docs(root, case):
    def paths(value):
        if isinstance(value, dict):
            for v in value.values():
                yield from paths(v)
        elif isinstance(value, list):
            for v in value:
                yield from paths(v)
        elif isinstance(value, str) and value.lower().endswith(READABLE):
            target = os.path.realpath(os.path.join(root, value))
            if os.path.commonpath((os.path.realpath(root), target)) == os.path.realpath(root) and os.path.isfile(target):
                yield target
    found = list(paths(case))
    if not found:
        for ext in READABLE:
            found.extend(glob.glob(os.path.join(root, "*" + ext)))
    return sorted({os.path.abspath(p) for p in found if os.path.basename(p).lower() != "task.md"},
                  key=lambda p: os.path.basename(p).lower())


def standing_queries(data):
    """Four queries that a reviewer would actually run, with honest misses."""
    by_id = {n["id"]: n for n in data["nodes"]}
    degree = {}
    for edge in data["edges"]:
        if edge["strength"] != "direct":
            continue
        for side in ("src", "dst"):
            degree[edge[side]] = degree.get(edge[side], 0) + 1
    top = sorted(degree.items(), key=lambda kv_: -kv_[1])[:2]
    out = [kq.conflicts(data, by_id)]
    anchor = by_id[top[0][0]] if top else next(iter(by_id.values()), None)
    if anchor:
        out.append(kq.neighbors(data, by_id, anchor))
        out.append(kq.metrics(data, by_id, anchor))
        if len(top) > 1:
            other = by_id[top[1][0]]
            out.append(kq.path(data, by_id, anchor, other))
    else:
        for mode in ("neighbors", "metrics"):
            out.append({"query": mode, "answered": False, "note": "没有可供查询的有证据节点"})
    return out


def case_queries(data, requested):
    if not isinstance(requested, list) or not requested:
        return []
    by_id = {n["id"]: n for n in data["nodes"]}
    by_key = {n["key"]: n for n in data["nodes"]}
    rows = []
    for idx, spec in enumerate(requested):
        if isinstance(spec, str):
            spec = {"type": "ask", "question": spec}
        if not isinstance(spec, dict):
            spec = {}
        kind = spec.get("type", spec.get("query", "ask"))
        name = spec.get("node", "")
        node = kq.resolve(by_key, by_id, name) if isinstance(name, str) and name else None
        if kind in ("neighbors", "metrics") and node is not None:
            response = getattr(kq, kind)(data, by_id, node)
        elif kind == "path":
            endpoints = [kq.resolve(by_key, by_id, spec.get(key, "")) for key in ("from", "to")]
            response = kq.path(data, by_id, *endpoints) if all(endpoints) else None
        elif kind == "conflicts":
            response = kq.conflicts(data, by_id)
        elif kind == "ask" and isinstance(spec.get("question"), str):
            response = kq.ask(data, by_key, by_id, spec["question"])
        else:
            response = None
        rows.append({"request_id": spec.get("id", idx + 1), "requested": spec,
                     **(response or {"query": kind, "answered": False,
                                     "note": "查询类型、对象或身份未能从图谱唯一定位"})})
    return rows


def contract_fields(contract):
    if isinstance(contract, list):
        names = {}
        for row in contract:
            if isinstance(row, str):
                names[row] = {}
            elif isinstance(row, dict):
                key = row.get("field") or row.get("name") or row.get("key")
                if isinstance(key, str):
                    names[key] = row
        return names
    if isinstance(contract, dict):
        required = contract_fields(contract.get("required", []))
        props = contract.get("properties", contract.get("fields"))
        if isinstance(props, (list, dict)):
            return {**required, **contract_fields(props)}
        return {**required, **{k: v for k, v in contract.items()
                                if k not in ("required", "type", "$schema", "additionalProperties", "description")}}
    return {}


def type_matches(value, hint):
    if isinstance(hint, str):
        typ = {"object": dict, "array": list, "string": str, "integer": int, "number": float,
               "boolean": bool, "null": type(None)}.get(hint)
        return (typ is None or type(value) is typ or hint == "number" and type(value) is int)
    if isinstance(hint, dict):
        typ = hint.get("type")
        if isinstance(typ, list) and not any(type_matches(value, item) for item in typ):
            return False
        if isinstance(typ, str) and not type_matches(value, typ):
            return False
        if isinstance(hint.get("enum"), list) and value not in hint["enum"]:
            return False
        if isinstance(value, dict):
            required = hint.get("required")
            if isinstance(required, list) and not all(k in value for k in required):
                return False
            props = hint.get("properties")
            if isinstance(props, dict) and not all(k not in value or type_matches(value[k], v) for k, v in props.items()):
                return False
        if isinstance(value, list) and isinstance(hint.get("items"), (str, dict)):
            return all(type_matches(item, hint["items"]) for item in value)
    return True


def apply_contract(case, payload, supplied):
    fields = contract_fields(case.get("output_contract"))
    aliases = {"entities": "nodes", "relations": "edges", "query_results": "queries",
               "change_records": "change_log", "changes": "change_log", "output_files": "artifacts"}
    unresolved = []
    for field, hint in fields.items():
        if field in ("case_id", "status"):
            continue
        source = aliases.get(field, field)
        val = payload.get(source)
        if field not in {"graph", "nodes", "edges", "sources", "uncertainty", "change_log", "artifacts", "validation"}:
            val = supplied.get(field, val)
        if val is None or not type_matches(val, hint):
            unresolved.append({"kind": "output_contract_unresolved", "field": field})
            if field not in payload:
                payload[field] = None
        else:
            payload[field] = val
    if not type_matches(payload["case_id"], fields.get("case_id")):
        unresolved.append({"kind": "output_contract_unresolved", "field": "case_id"})
    if unresolved:
        if payload["status"] == "success":
            payload["status"] = "partial"
        payload["uncertainty"].extend(unresolved)
        payload["status_reason"].append("原始契约部分字段需要按案例补齐或确认")
    status_hint = fields.get("status")
    if isinstance(status_hint, dict) and isinstance(status_hint.get("enum"), list):
        choices = status_hint["enum"]
        equivalents = {"success": ("completed", "complete", "ok"), "partial": ("partially_completed",),
                       "error": ("failed", "blocked", "unable_to_determine")}
        if payload["status"] not in choices:
            selected = next((x for x in equivalents[payload["status"]] if x in choices), None)
            if selected is not None:
                payload["status"] = selected
            else:
                payload["uncertainty"].append({"kind": "output_contract_unresolved", "field": "status"})
    return payload


def main(argv=None):
    ap = argparse.ArgumentParser(description="build the graph under the harness")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--max-pages", type=int, default=200)
    ap.add_argument("--queries", help="Agent-created JSON array of case-specific queries")
    ap.add_argument("--contract-values", help="Agent-created JSON mapping for case-specific contract fields")
    args = ap.parse_args(argv)

    case, note = load_case(args.input)
    loaded = corpus.load(args.input)
    docs = [] if loaded is not None else find_docs(args.input, case)
    case_id = case.get("case_id", case.get("id"))
    if case_id is None and not case:
        case_id = os.path.splitext(os.path.basename(docs[0]))[0] if docs else None
    blocks, meta, corpus_issues = loaded if loaded is not None else (*mt.load_material(docs, args.max_pages), [])
    graph = kg.extract(blocks, meta)
    data = kg.dump(graph, args.out, meta)
    report = kv.validate(os.path.join(args.out, "graph.json"), docs, args.max_pages,
                         corpus_root=args.input if loaded is not None else None)
    data = report.get("graph") or data
    kg.write_graph(data, args.out)
    kx.main(["--graph", os.path.join(args.out, "graph.json"), "--out", args.out])

    unreadable = [m["doc"] for m in meta if m.get("error")]
    status = "success"
    reasons = []
    if not data["nodes"]:
        status = "error"
        reasons.append("未从材料中抽到任何实体，需人工确认文本是否可读")
    elif unreadable:
        status = "partial"
        reasons.append("以下文件无法读取：%s" % "、".join(unreadable))
    if not report["ok"] and status != "error":
        status = "partial"
        reasons.append("校验发现 %d 项问题，见 validation.problems"
                       % len(report["problems"]))
    direct = report["stats"].get("direct", 0)
    if data["nodes"] and direct == 0:
        status = "partial"
        reasons.append("没有一条关系能同时引用两端对象，结论需人工复核")

    request = mt.read_json(args.queries, None) if args.queries else case.get("queries", case.get("query_requests"))
    customized = case_queries(data, request)
    query_results = list(customized)
    if len(query_results) < 3:
        query_results += standing_queries(data)
    uncertain = list(corpus_issues)
    if args.queries and not isinstance(request, list):
        uncertain.append({"kind": "query_plan_invalid"})
    if any(not row["answered"] for row in customized):
        uncertain.append({"kind": "requested_queries_unanswered",
                          "requests": [row["request_id"] for row in customized if not row["answered"]]})
        if status == "success":
            status = "partial"
    if data["alias_candidates"]:
        uncertain.append({"kind": "alias_candidates", "count": len(data["alias_candidates"])})
    payload = {
        "case_id": case_id,
        "skill": {"name": "paper-knowledge-graph", "version": kg.VERSION},
        "question": case.get("question") or case.get("task"),
        "status": status,
        "status_reason": reasons or ["已构建和重放图谱，请同时核对来源范围和查询的不确定项"],
        "output_contract": case.get("output_contract"),
        "sources": meta,
        "input": {"documents": [{"doc": m["doc"], "blocks": m["blocks"],
                                 "error": m.get("error")} for m in meta],
                  "blocks": len(blocks)},
        "graph": {"nodes": len(data["nodes"]), "edges": len(data["edges"]),
                  "alias_merges": len(data["alias_merges"]),
                  "alias_candidates": len(data["alias_candidates"]),
                  "path": "graph.json"},
        "nodes": data["nodes"],
        "edges": data["edges"],
        "queries": query_results,
        "validation": {"ok": report["ok"], "stats": report["stats"],
                       "problems": report["problems"][:20]},
        "uncertainty": uncertain,
        "change_log": [{"action": "extract", "sources": [m["doc"] for m in meta]},
                       {"action": "replay", "demoted_edges": report["stats"].get("degrees_demoted", 0)},
                       {"action": "query", "count": len(query_results)}],
        "artifacts": ["graph.json", "nodes.jsonl", "edges.jsonl",
                      "graph.graphml", "graph.md", "graph.html"],
    }
    if note:
        payload["status_reason"].append(note)
    extras = mt.read_json(args.contract_values, {}) if args.contract_values else {}
    payload = apply_contract(case, payload, extras if isinstance(extras, dict) else {})
    mt.write_json(os.path.join(args.out, "result.json"), payload)
    sys.stdout.write("harness: %s case=%s nodes=%d edges=%d docs=%d\n"
                     % (payload["status"], case_id, len(data["nodes"]), len(data["edges"]),
                        len(meta)))
    return 0 if status in ("success", "partial") else 1


if __name__ == "__main__":
    sys.exit(main())
