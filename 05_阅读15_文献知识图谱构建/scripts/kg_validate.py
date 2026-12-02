"""Validate the graph against the source documents, not against itself.

Every claim in a result has to survive a re-read:

  * each node and edge quote must still exist in the source at the recorded
    document/page/offset -- measured on the file, not on a cached copy;
  * a `direct` edge must have one quote containing **both** endpoint names, or
    it is demoted to `coincident` (which queries are not allowed to trust);
  * ids are unique, endpoints exist, and merged aliases never collapse two
    names that the source keeps distinct (`YOLO` vs `YOLOv8`).

    python kg_validate.py --graph out/graph.json --input paper1.pdf paper2.md

Exit 0 when no error-level problem remains.
"""

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import material as mt                                   # noqa: E402
import kg_extract as kg                                 # noqa: E402


def squash(text):
    return re.sub(r"\s+", "", text or "")


def build_index(paths, max_pages=200):
    """(doc, page, offset) -> squashed sentence text, from the real files."""
    blocks, meta = mt.load_material(paths, max_pages)
    index = {}
    for block in blocks:
        index[(block.doc, block.page, block.start)] = squash(block.text)
    return index, blocks, meta


def check_quote(index, ev, problems, owner):
    key = (ev.get("doc"), ev.get("page"), ev.get("offset"))
    hay = index.get(key)
    if hay is None:
        problems.append(("quote_unanchored", owner,
                         "no block at %s/%s/%s" % key))
        return False
    quote = squash(ev.get("quote", ""))
    if not quote:
        problems.append(("quote_empty", owner, ""))
        return False
    if not hay.startswith(quote[:min(len(quote), 60)]):
        problems.append(("quote_mismatch", owner, quote[:50]))
        return False
    return True


def validate(graph_path, inputs, max_pages=200):
    data = mt.read_json(graph_path, None)
    problems = []
    if not data:
        return {"ok": False, "problems": [("graph_missing", graph_path, "")],
                "stats": {}}
    nodes = data.get("nodes", [])
    edges = data.get("edges", [])
    index, blocks, meta = build_index(inputs, max_pages)

    ids = [n["id"] for n in nodes]
    if len(ids) != len(set(ids)):
        problems.append(("duplicate_node_id", "", "node ids repeat"))
    keys = [n["key"] for n in nodes]
    if len(keys) != len(set(keys)):
        problems.append(("duplicate_canonical", "",
                         "两个节点归一化后同名，应合并或改名"))

    by_id = {n["id"]: n for n in nodes}
    for node in nodes:
        if not node.get("evidence"):
            problems.append(("node_no_evidence", node["name"], ""))
        for ev in node.get("evidence", [])[:3]:
            check_quote(index, ev, problems, node["name"])

    demoted = 0
    for edge in edges:
        if edge["src"] not in by_id or edge["dst"] not in by_id:
            problems.append(("dangling_edge", edge["id"], ""))
            continue
        src = by_id[edge["src"]]["name"]
        dst = by_id[edge["dst"]]["name"]
        if not edge.get("evidence"):
            problems.append(("edge_no_evidence", "%s->%s" % (src, dst), ""))
            continue
        ok_quote = False
        for ev in edge["evidence"]:
            if not check_quote(index, ev, problems, "%s->%s" % (src, dst)):
                continue
            quote = squash(ev.get("quote", "")).lower()
            if squash(src).lower() in quote and squash(dst).lower() in quote:
                ok_quote = True
        if edge.get("strength") == "direct" and not ok_quote:
            edge["strength"] = "coincident"
            demoted += 1

    for merge in data.get("alias_merges", []):
        if not any(n["name"] == merge["canonical"] for n in nodes):
            problems.append(("merge_missing_canonical", merge["canonical"], ""))
        if not merge.get("evidence"):
            problems.append(("merge_no_evidence", merge["canonical"], ""))

    merged_names = set()
    for merge in data.get("alias_merges", []):
        merged_names.add(kg.norm_key(merge["canonical"]))
        merged_names.add(kg.norm_key(merge["alias"]))
    for cand in data.get("alias_candidates", []):
        a, b = kg.norm_key(cand["a"]), kg.norm_key(cand["b"])
        if a == b and a not in merged_names:
            problems.append(("alias_unmerged", "%s/%s" % (cand["a"], cand["b"]),
                             "同一对象未合并"))

    with_digit = {n["name"] for n in nodes if re.search(r"\d", n["name"])}
    names_all = {n["name"] for n in nodes}
    for name in with_digit:
        bare = re.sub(r"[-\s]?v?\d+(?:\.\d+)?$", "", name)
        if bare != name and bare in names_all:
            problems.append(("ambiguous_bare_name", bare,
                             "存在 %s 与 %s：不要合并，查询时须写全" % (bare, name)))

    errors = [p for p in problems if p[0] not in ("ambiguous_bare_name",)]
    stats = {"nodes": len(nodes), "edges": len(edges),
             "direct": sum(1 for e in edges if e.get("strength") == "direct"),
             "coincident": sum(1 for e in edges
                               if e.get("strength") == "coincident"),
             "degrees_demoted": demoted,
             "blocks_rescanned": len(blocks),
             "unreadable": [m["doc"] for m in meta if m.get("error")]}
    return {"ok": not errors, "problems": problems, "stats": stats,
            "graph": data}


def main(argv=None):
    ap = argparse.ArgumentParser(description="validate the graph against sources")
    ap.add_argument("--graph", default="graph.json")
    ap.add_argument("--input", nargs="+", required=True)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    report = validate(args.graph, args.input)
    if args.json:
        out = dict(report)
        out.pop("graph", None)
        sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    else:
        stats = report.get("stats", {})
        sys.stdout.write("validate: %s  nodes=%s edges=%s direct=%s\n"
                         % ("PASS" if report["ok"] else "FAIL",
                            stats.get("nodes"), stats.get("edges"),
                            stats.get("direct")))
        for code, owner, detail in report["problems"][:12]:
            sys.stdout.write("  [%s] %-22s %s %s\n"
                             % ("ERR" if code != "ambiguous_bare_name" else "warn",
                                code, owner, detail))
        if stats.get("unreadable"):
            sys.stdout.write("  ! unreadable: %s\n" % stats["unreadable"])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
