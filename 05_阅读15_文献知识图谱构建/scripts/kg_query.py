"""Three real queries over the extracted graph, each answer citable.

    python kg_query.py --graph out/graph.json neighbors --node YOLOv9
    python kg_query.py --graph out/graph.json path --from YOLOv9 --to YOLOv8
    python kg_query.py --graph out/graph.json metrics --node YOLOv10
    python kg_query.py --graph out/graph.json conflicts
    python kg_query.py --graph out/graph.json ask --query "which method beats YOLOv9"

Every answer returns `evidence` for each node and edge it used. When the graph
cannot answer, the result says `answered: false` and names the terms that were
missing -- it never fills the gap with what a model would guess.
"""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import material as mt                                   # noqa: E402


def load(path):
    data = mt.read_json(path, None)
    if not data:
        raise SystemExit("graph not found or unreadable: %s" % path)
    by_id = {n["id"]: n for n in data["nodes"]}
    by_key = {n["key"]: n for n in data["nodes"]}
    return data, by_id, by_key


def resolve(by_key, by_id, name):
    if name in by_id:
        return by_id[name]
    scope, sep, requested = name.partition("::")
    if not sep:
        scope, requested = "", name
    if scope:
        by_id = {k: n for k, n in by_id.items() if n.get("scope_source_id") == scope
                 or any(e.get("source_id", e.get("doc")) == scope for e in n["evidence"])}
        by_key = {n["key"]: n for n in by_id.values()}
    name = requested
    key = name.strip().lower()
    for candidate in (name, key):
        node = by_key.get(candidate.replace("-", "").replace(" ", ""))
        if node:
            return node
    lowered = name.lower()
    matches = [node for node in by_id.values()
               if lowered in [a.lower() for a in node.get("aliases", [])] or lowered == node["name"].lower()]
    return matches[0] if len(matches) == 1 else None


def neighbors(data, by_id, node, depth=1):
    out_edges = [e for e in data["edges"]
                 if e["src"] == node["id"] or e["dst"] == node["id"]]
    nodes = {node["id"]: node}
    rels = []
    for edge in out_edges:
        other = edge["dst"] if edge["src"] == node["id"] else edge["src"]
        target = by_id.get(other)
        if target:
            nodes[other] = target
        rels.append({"id": edge["id"], "type": edge["type"],
                     "direction": "out" if edge["src"] == node["id"] else "in",
                     "other": target["name"] if target else other,
                     "strength": edge["strength"], "condition": edge.get("condition"),
                     "source_id": edge.get("source_id"), "attribution": edge.get("attribution"),
                     "evidence": edge["evidence"]})
    return {"query": "neighbors", "node": node["name"],
            "answered": any(r["strength"] == "direct" for r in rels),
            "nodes": [{"id": n["id"], "name": n["name"], "type": n["type"],
                       "scope_source_id": n.get("scope_source_id"),
                       "evidence": n["evidence"][:2]} for n in nodes.values()],
            "relations": rels,
            "note": "" if rels else "该节点在图谱中没有关系，可能是单篇里的一句话"}


def metrics(data, by_id, node):
    """Values whose subject is this node, then values merely in its sentences.

    The split matters: "YOLOv10 beats YOLOv9, reaching 53.4 AP" puts one number
    in a sentence about two methods. Subject-bound values are answers; the
    others are context and are labelled that way.
    """
    bound = []
    for other in data["nodes"]:
        if other["type"] != "metric":
            continue
        for measure in other.get("measurements", []):
            if measure.get("subject_key") == node["key"] and \
                    measure.get("scope", "subject") == "subject":
                bound.append({**measure, "metric": other["name"], "evidence": [dict(measure)]})
    loose = []
    seen = {(b["metric"], b["value"], b["doc"], b.get("paragraph_id"), b.get("offset")) for b in bound}
    for other in data["nodes"]:
        if other["type"] != "metric":
            continue
        for value in other.get("values", []):
            if (other["name"], value["value"], value["doc"], value.get("paragraph_id"), value.get("offset")) in seen:
                continue
            quote = value.get("quote", "")
            if node.get("scope_source_id") and value["doc"] != node["scope_source_id"]:
                continue
            if node["name"] in quote or any(a in quote for a in node["aliases"]):
                loose.append({**value, "metric": other["name"], "scope": "sentence", "evidence": [dict(value)]})
    hits = bound + loose
    return {"query": "metrics", "node": node["name"], "answered": bool(bound),
            "values": hits,
            "note": "" if hits else "原文未给出该对象的指标数值",
            "context_note": ("同一句中出现但主语不是该对象的数值，已单独标注"
                             if loose else "")}


def conflicts(data, by_id):
    pairs = {}
    for edge in data["edges"]:
        if edge["type"] != "outperforms" or edge.get("strength") != "direct":
            continue
        a, b = edge["src"], edge["dst"]
        key = tuple(sorted((by_id[a]["name"].casefold(), by_id[b]["name"].casefold())))
        pairs.setdefault(key, []).append(edge)
    out = []
    for key, edges in pairs.items():
        if len(edges) > 1 and {e["src_name"].casefold() for e in edges} == set(key):
            cross = any(a.get("source_id") != b.get("source_id")
                        and a["src_name"].casefold() == b["dst_name"].casefold()
                        for a in edges for b in edges)
            out.append({"a": edges[0]["src_name"], "b": edges[0]["dst_name"],
                        "edges": edges, "classification": "opposite_direction_candidate",
                        "cross_source": cross, "comparable_conditions": "unverified",
                        "note": "字面方向不同；对象身份、指标、样本和条件尚未证明可比，不能判为研究矛盾"})
    return {"query": "conflicts", "answered": bool(out), "conflicts": out,
            "note": "" if out else "未检出可供核查的反向比较；不证明没有冲突"}


def path(data, by_id, src, dst, max_depth=3):
    adj = {}
    for edge in data["edges"]:
        if edge.get("strength") != "direct":
            continue
        adj.setdefault(edge["src"], []).append((edge["dst"], edge))
        adj.setdefault(edge["dst"], []).append((edge["src"], edge))
    queue = [(src["id"], [])]
    seen = {src["id"]}
    while queue:
        current, trail = queue.pop(0)
        if current == dst["id"]:
            return {"query": "path", "from": src["name"], "to": dst["name"],
                    "answered": True,
                    "hops": [{"from": by_id[a]["name"], "to": by_id[b]["name"],
                              "edge_id": e["id"], "type": e["type"], "condition": e.get("condition"),
                              "traversal": "forward" if e["src"] == a else "reverse",
                              "evidence": e["evidence"]}
                             for (a, b, e) in trail]}
        if len(trail) >= max_depth:
            continue
        for nxt, edge in adj.get(current, []):
            if nxt in seen:
                continue
            seen.add(nxt)
            queue.append((nxt, trail + [(current, nxt, edge)]))
    return {"query": "path", "from": src["name"], "to": dst["name"],
            "answered": False, "hops": [],
            "note": "%d 步之内没有找到有证据支持的路径；不要把无路径理解为无关系"
                    % max_depth}


def ask(data, by_key, by_id, query):
    terms = [t for t in query.replace("?", " ").replace("？", " ").split() if len(t) > 2]
    found = [resolve(by_key, by_id, t) for t in terms]
    nodes = [n for n in found if n]
    missing = [t for t, n in zip(terms, found) if not n]
    if not nodes:
        return {"query": "ask", "question": query, "answered": False,
                "missing_terms": terms,
                "note": "问题中的对象都不在图谱里；请先在原文中确认其名称"}
    primary = nodes[0]
    result = neighbors(data, by_id, primary)
    related = [n["name"] for n in nodes[1:]]
    if related:
        result["relations"] = [r for r in result["relations"] if r["other"] in related]
    return {"query": "ask", "question": query, "answered": any(r["strength"] == "direct" for r in result["relations"])
            and not missing,
            "anchored_on": primary["name"], "missing_terms": missing,
            "nodes": result["nodes"], "relations": result["relations"],
            "note": ("缺少证据支持的术语：%s" % "、".join(missing)) if missing else ""}


def main(argv=None):
    ap = argparse.ArgumentParser(description="query the knowledge graph")
    ap.add_argument("--graph", default="graph.json")
    ap.add_argument("--json", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("neighbors")
    p1.add_argument("--node", required=True)
    p2 = sub.add_parser("metrics")
    p2.add_argument("--node", required=True)
    p3 = sub.add_parser("path")
    p3.add_argument("--from", dest="src", required=True)
    p3.add_argument("--to", dest="dst", required=True)
    sub.add_parser("conflicts")
    p4 = sub.add_parser("ask")
    p4.add_argument("--query", required=True)
    args = ap.parse_args(argv)

    data, by_id, by_key = load(args.graph)
    if args.cmd == "conflicts":
        result = conflicts(data, by_id)
    else:
        if args.cmd == "path":
            src = resolve(by_key, by_id, args.src)
            dst = resolve(by_key, by_id, args.dst)
            if not src or not dst:
                missing = [n for n, v in ((args.src, src), (args.dst, dst)) if not v]
                result = {"query": "path", "answered": False,
                          "missing_terms": missing,
                          "note": "端点不在图谱中，无法查询"}
            else:
                result = path(data, by_id, src, dst)
        else:
            name = getattr(args, "node", None)
            node = resolve(by_key, by_id, name) if name else None
            if node is None and args.cmd == "ask":
                result = ask(data, by_key, by_id, args.query)
            elif node is None:
                result = {"query": args.cmd, "answered": False,
                          "missing_terms": [name],
                          "note": "该对象不在图谱中；请核对原文写法或先补充材料"}
            elif args.cmd == "metrics":
                result = metrics(data, by_id, node)
            else:
                result = neighbors(data, by_id, node)

    if args.json:
        sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    else:
        sys.stdout.write(_render(result))
    return 0


def _render(result):
    lines = ["query=%s answered=%s" % (result.get("query"), result.get("answered"))]
    if result.get("node"):
        lines.append("node=%s" % result["node"])
    for node in result.get("nodes", []):
        pages = ", ".join(mt.evidence_location(e) for e in node.get("evidence", [])[:2])
        lines.append("  [%s] %s   (%s)" % (node["type"], node["name"], pages))
    for rel in result.get("relations", []):
        ev = rel["evidence"][0] if rel["evidence"] else {}
        lines.append("  %s -%s-> %s  [%s] %s"
                     % ("·" if rel["direction"] == "in" else "",
                        rel["type"], rel["other"], rel["strength"],
                        mt.evidence_location(ev)))
        if ev.get("quote"):
            lines.append("      “%s”" % ev["quote"][:110])
    for value in result.get("values", []):
        lines.append("  %s = %s%s   (%s)%s"
                     % (value["metric"], value["value"], value["unit"],
                        mt.evidence_location(value),
                        "" if value.get("scope") == "subject"
                        else "  [同句上下文，主语待核]"))
    for conflict in result.get("conflicts", []):
        lines.append("  conflict: %s <> %s" % (conflict["a"], conflict["b"]))
        for edge in conflict["edges"]:
            ev = edge["evidence"][0]
            lines.append("      %s→%s  %s “%s”"
                         % (edge["src_name"], edge["dst_name"], mt.evidence_location(ev), ev["quote"][:90]))
    for hop in result.get("hops", []):
        lines.append("  %s -%s-> %s" % (hop["from"], hop["type"], hop["to"]))
    if result.get("note"):
        lines.append("  note: %s" % result["note"])
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(main())
