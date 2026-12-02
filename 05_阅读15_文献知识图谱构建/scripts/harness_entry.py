"""Harbor entry point: /input/case.json -> /app/output/result.json.

Reads the case descriptor, builds the graph from every document it finds,
validates it against those documents, exports GraphML/Markdown/HTML, and runs
the four standing queries so the result contains answers, not just structures.

    python scripts/harness_entry.py            # --input /input --out /app/output
"""

import argparse
import glob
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

READABLE = (".pdf", ".docx", ".md", ".markdown", ".txt", ".csv", ".tsv")


def load_case(root):
    case = mt.read_json(os.path.join(root, "case.json"), {}) or {}
    note = "" if case else "case.json 缺失或不可解析，case_id 取文件名"
    return case, note


def find_docs(root, case):
    found = []
    import json
    raw = json.dumps(case, ensure_ascii=False)
    for token in raw.replace('"', " ").replace(",", " ").split():
        if token.lower().endswith(READABLE):
            cand = token if os.path.isabs(token) else os.path.join(root, token)
            if not os.path.exists(cand):
                cand = os.path.join(root, os.path.basename(token))
            if os.path.exists(cand):
                found.append(cand)
    if not found:
        for ext in READABLE:
            found.extend(glob.glob(os.path.join(root, "*" + ext)))
    return sorted({os.path.abspath(p) for p in found},
                  key=lambda p: os.path.basename(p).lower())


def standing_queries(data):
    """Four queries that a reviewer would actually run, with honest misses."""
    by_id = {n["id"]: n for n in data["nodes"]}
    degree = {}
    for edge in data["edges"]:
        for side in ("src", "dst"):
            degree[edge[side]] = degree.get(edge[side], 0) + 1
    top = sorted(degree.items(), key=lambda kv_: -kv_[1])[:2]
    out = [kq.conflicts(data, by_id)]
    if top:
        anchor = by_id[top[0][0]]
        out.append(kq.neighbors(data, by_id, anchor))
        out.append(kq.metrics(data, by_id, anchor))
        if len(top) > 1:
            other = by_id[top[1][0]]
            out.append(kq.path(data, by_id, anchor, other))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="build the graph under the harness")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--out", default="/app/output")
    ap.add_argument("--max-pages", type=int, default=200)
    args = ap.parse_args(argv)

    case, note = load_case(args.input)
    docs = find_docs(args.input, case)
    case_id = str(case.get("case_id") or case.get("id") or
                  (os.path.splitext(os.path.basename(docs[0]))[0] if docs else "case"))
    if not docs:
        payload = {"case_id": case_id, "status": "error",
                   "status_reason": ["/input 下没有可解析的文献材料", note],
                   "skill": {"name": "paper-knowledge-graph", "version": kg.VERSION},
                   "nodes": [], "edges": [], "queries": []}
        mt.write_json(os.path.join(args.out, "result.json"), payload)
        sys.stderr.write("no material found\n")
        return 2

    blocks, meta = mt.load_material(docs, args.max_pages)
    graph = kg.extract(blocks, meta)
    data = kg.dump(graph, args.out, meta)
    kx.main(["--graph", os.path.join(args.out, "graph.json"), "--out", args.out])

    report = kv.validate(os.path.join(args.out, "graph.json"), docs, args.max_pages)
    data = report.get("graph") or data
    mt.write_json(os.path.join(args.out, "graph.json"), data)

    unreadable = [m["doc"] for m in meta if m.get("error")]
    status = "success"
    reasons = []
    if not data["nodes"]:
        status = "error"
        reasons.append("未从材料中抽到任何实体，需人工确认文本是否可读")
    elif unreadable:
        status = "partial"
        reasons.append("以下文件无法读取：%s" % "、".join(unreadable))
    if not report["ok"]:
        status = "partial"
        reasons.append("校验发现 %d 项问题，见 validation.problems"
                       % len(report["problems"]))
    direct = report["stats"].get("direct", 0)
    if data["edges"] and direct == 0:
        status = "partial"
        reasons.append("没有一条关系能同时引用两端对象，结论需人工复核")

    payload = {
        "case_id": case_id,
        "skill": {"name": "paper-knowledge-graph", "version": kg.VERSION},
        "question": case.get("question") or case.get("task"),
        "status": status,
        "status_reason": reasons or ["图谱构建完成，全部关系均有原文引用"],
        "input": {"documents": [{"doc": m["doc"], "blocks": m["blocks"],
                                 "error": m.get("error")} for m in meta],
                  "blocks": len(blocks)},
        "graph": {"nodes": len(data["nodes"]), "edges": len(data["edges"]),
                  "alias_merges": len(data["alias_merges"]),
                  "alias_candidates": len(data["alias_candidates"]),
                  "path": "graph.json"},
        "nodes": data["nodes"],
        "edges": data["edges"],
        "queries": standing_queries(data),
        "validation": {"ok": report["ok"], "stats": report["stats"],
                       "problems": report["problems"][:20]},
        "uncertainty": ([{"kind": "alias_candidates",
                          "note": "%d 组疑似同义但未合并，见 graph.json"
                                  % len(data["alias_candidates"])}]
                        if data["alias_candidates"] else []),
        "artifacts": ["graph.json", "nodes.jsonl", "edges.jsonl",
                      "graph.graphml", "graph.md", "graph.html"],
    }
    if note:
        payload["status_reason"].append(note)
    mt.write_json(os.path.join(args.out, "result.json"), payload)
    sys.stdout.write("harness: %s case=%s nodes=%d edges=%d docs=%d\n"
                     % (status, case_id, len(data["nodes"]), len(data["edges"]),
                        len(docs)))
    return 0 if status in ("success", "partial") else 1


if __name__ == "__main__":
    sys.exit(main())
