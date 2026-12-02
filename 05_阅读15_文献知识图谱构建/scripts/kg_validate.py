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


def source_key(ref):
    return (ref.get("source_id", ref.get("doc")), ref.get("page"),
            ref.get("paragraph_id"), ref.get("offset"))


def build_index(paths, max_pages=200, corpus_root=None):
    if corpus_root:
        import corpus
        loaded = corpus.load(corpus_root)
        if loaded is None:
            return {}, [], [], [{"code": "missing_corpus_manifest"}]
        blocks, meta, issues = loaded
    else:
        blocks, meta = mt.load_material(paths, max_pages)
        issues = []
    index = {}
    for block in blocks:
        key = source_key(block.ref())
        if key in index:
            issues.append({"code": "non_unique_locator", "key": key})
        index[key] = block
    return index, blocks, meta, issues


def check_quote(index, ev, problems, owner):
    key = source_key(ev)
    block = index.get(key)
    if block is None:
        problems.append(("quote_unanchored", owner,
                         "no block at %s" % (key,)))
        return False
    expected = block.ref()
    for field in ("doc", "source_id", "page", "paragraph_id", "line", "asset",
                  "asset_sha256", "json_pointer", "section"):
        if field in expected or field in ev:
            if expected.get(field) != ev.get(field):
                problems.append(("location_mismatch", owner, field))
                return False
    quote = mt.norm_space(ev.get("quote", ""))
    if not quote:
        problems.append(("quote_empty", owner, ""))
        return False
    if quote != mt.norm_space(block.text):
        problems.append(("quote_mismatch", owner, quote[:50]))
        return False
    return True


REL_CUES = {"outperforms": kg.OUTPERFORM, "uses": kg.USE, "supports": kg.SUPPORT,
            "compared_on": kg.TRAIN_ON, "contradicts": kg.CONTRADICT}


def mentioned(text, surface):
    if not isinstance(surface, str) or not surface.strip():
        return False
    surface = mt.norm_space(surface)
    pre = r"(?<![a-zA-Z0-9])" if surface[0].isascii() and surface[0].isalnum() else ""
    post = r"(?![a-zA-Z0-9])" if surface[-1].isascii() and surface[-1].isalnum() else ""
    return re.search(pre + re.escape(surface) + post, mt.norm_space(text), re.I) is not None


def metric_match(text, metric_names, value, unit):
    valid = {kg.norm_key(n) for n in metric_names}
    for m in kg.METRIC_RE.finditer(text):
        metric, number, suffix = m.groups()
        if kg.norm_key(metric) in valid and value == number and unit == (suffix or ""):
            yield m.start()
    for m in kg.METRIC_RE_REV.finditer(text):
        number, suffix, metric = m.groups()
        if kg.norm_key(metric) in valid and value == number and unit == (suffix or ""):
            yield m.start()


def validate(graph_path, inputs=(), max_pages=200, corpus_root=None):
    data = mt.read_json(graph_path, None)
    problems = []
    if not data:
        return {"ok": False, "problems": [("graph_missing", graph_path, "")],
                "stats": {}}
    nodes = data.get("nodes", [])
    edges = data.get("edges", [])
    index, blocks, meta, issues = build_index(inputs, max_pages, corpus_root)
    problems.extend((i["code"], i.get("source_id") or i.get("asset") or "corpus", str(i)) for i in issues)

    catalog = {m["doc"]: m for m in meta}
    stale = ("doi", "title", "authors", "license", "declared_source_sha256",
             "manifest_sha256", "assets", "asset_sha256")
    claimed = {m["doc"]: m for m in data.get("documents", [])}
    if claimed.keys() != catalog.keys():
        problems.append(("source_inventory_mismatch", "documents", str(sorted(claimed.keys() ^ catalog.keys()))))
    for sid in claimed.keys() & catalog.keys():
        for field in stale:
            if claimed[sid].get(field) != catalog[sid].get(field):
                problems.append(("source_metadata_mismatch", sid, field))

    ids = [n["id"] for n in nodes]
    if len(ids) != len(set(ids)):
        problems.append(("duplicate_node_id", "", "node ids repeat"))
    keys = [n["key"] for n in nodes]
    if len(keys) != len(set(keys)):
        problems.append(("duplicate_canonical", "",
                         "两个节点归一化后同名，应合并或改名"))

    by_id = {n["id"]: n for n in nodes}
    edge_ids = [e["id"] for e in edges]
    if len(edge_ids) != len(set(edge_ids)):
        problems.append(("duplicate_edge_id", "", "edge ids repeat"))
    for node in nodes:
        if not node.get("evidence"):
            problems.append(("node_no_evidence", node["name"], ""))
        for ev in node.get("evidence", []):
            if not check_quote(index, ev, problems, node["name"]):
                continue
            if node.get("scope_source_id") and node["scope_source_id"] != ev.get("source_id"):
                problems.append(("node_cross_scope", node["name"], ev.get("source_id")))
            names = [node["name"], *node.get("aliases", [])]
            if not any(mentioned(ev["quote"], n) for n in names):
                problems.append(("node_name_missing", node["name"], ev["quote"][:70]))
        for measure in node.get("values", []) + node.get("measurements", []):
            if not check_quote(index, measure, problems, node["name"]):
                continue
            block = index[source_key(measure)]
            at = list(metric_match(block.text, [node["name"], *node.get("aliases", [])],
                                   measure.get("value"), measure.get("unit")))
            if not at:
                problems.append(("measurement_value_missing", node["name"], measure.get("value")))
            if measure.get("scope") == "subject":
                scoped = kg.Graph(scoped=bool(block.location.get("paragraph_id")))
                names_at = kg._sentence_entities(block.text)
                for term in names_at:
                    kind = "material" if any(m.group(1) == term for m in kg.EN_MATERIAL.finditer(block.text)) else None
                    if kind is None and any(m.group(1) == term for m in kg.EN_METHOD.finditer(block.text)):
                        kind = "method"
                    scoped.add_node(term, block, kind)
                subjects = {n["key"] for n in (kg.measurement_subject(block.text, p, names_at, scoped, block) for p in at) if n}
                if kg.relation_attribution(block) != "source_statement" or measure.get("subject_key") not in subjects or \
                        not mentioned(measure["quote"], measure.get("subject")):
                    problems.append(("measurement_subject_unverified", node["name"], measure.get("subject")))

    demoted = 0
    for edge in edges:
        if edge["src"] not in by_id or edge["dst"] not in by_id:
            problems.append(("dangling_edge", edge["id"], ""))
            continue
        src = by_id[edge["src"]]["name"]
        dst = by_id[edge["dst"]]["name"]
        if edge.get("src_name") != src or edge.get("dst_name") != dst:
            problems.append(("edge_endpoint_label_mismatch", edge["id"], "%s -> %s" % (src, dst)))
        if not edge.get("evidence"):
            problems.append(("edge_no_evidence", "%s->%s" % (src, dst), ""))
            continue
        ok_quote = True
        for ev in edge["evidence"]:
            if not check_quote(index, ev, problems, "%s->%s" % (src, dst)):
                ok_quote = False
                continue
            block = index[source_key(ev)]
            if edge.get("source_id") != block.doc or any(
                    by_id[edge[side]].get("scope_source_id", block.doc) != block.doc for side in ("src", "dst")):
                problems.append(("edge_cross_scope", edge["id"], block.doc))
                ok_quote = False
            if edge.get("strength") != "direct":
                continue
            quote = ev["quote"]
            surfaces = [ev.get("src_surface", src), ev.get("dst_surface", dst)]
            actual = [[by_id[edge[side]]["name"], *by_id[edge[side]].get("aliases", [])]
                      for side in ("src", "dst")]
            prior = len(problems)
            if any(not mentioned(quote, surface) or kg.norm_key(surface) not in {kg.norm_key(n) for n in names}
                   for surface, names in zip(surfaces, actual)):
                problems.append(("edge_semantic_endpoints", edge["id"], "surface form is not a name/alias of its endpoint"))
            cue = ev.get("cue", "")
            expected = REL_CUES.get(edge["type"])
            if not (cue and expected and expected.fullmatch(cue) and cue in quote):
                problems.append(("edge_predicate_mismatch", edge["id"], edge["type"]))
            elif surfaces[0] in quote and surfaces[1] in quote:
                # Refuse reversed endpoint order and relationships looser than the extracted text.
                cue_at = quote.find(cue)
                cue_len = 1 if cue.startswith("比") and len(cue) > 2 else len(cue)
                if not (quote.find(surfaces[0]) < cue_at <= quote.find(surfaces[1], cue_at + cue_len)):
                    problems.append(("edge_direction_unverified", edge["id"], edge["type"]))
            if kg.relation_attribution(block) != "source_statement":
                problems.append(("edge_attribution_unverified", edge["id"], kg.relation_attribution(block)))
            if edge.get("condition") and any(v not in quote for v in edge["condition"].split(" | ")):
                problems.append(("edge_condition_unverified", edge["id"], edge["condition"]))
            ok_quote = ok_quote and len(problems) == prior
        if edge.get("strength") == "direct" and not ok_quote:
            edge["strength"] = "coincident"
            edge["confidence"] = "low"
            demoted += 1

    for merge in data.get("alias_merges", []):
        if not any(n["name"] == merge["canonical"] for n in nodes):
            problems.append(("merge_missing_canonical", merge["canonical"], ""))
        if not merge.get("evidence"):
            problems.append(("merge_no_evidence", merge["canonical"], ""))
        elif check_quote(index, merge["evidence"], problems, merge["canonical"]):
            quote = merge["evidence"]["quote"]
            if not (mentioned(quote, merge["canonical"]) and mentioned(quote, merge["alias"])):
                problems.append(("merge_names_missing", merge["canonical"], merge["alias"]))
            if merge.get("canonical_id") and by_id.get(merge["canonical_id"], {}).get("name") != merge["canonical"]:
                problems.append(("merge_wrong_node", merge["canonical"], merge["canonical_id"]))

    merged_names = set()
    for merge in data.get("alias_merges", []):
        merged_names.add(kg.norm_key(merge["canonical"]))
        merged_names.add(kg.norm_key(merge["alias"]))
    for cand in data.get("alias_candidates", []):
        a, b = kg.norm_key(cand["a"]), kg.norm_key(cand["b"])
        if len(set(cand.get("sources", []))) > 1:
            for ev in cand.get("evidence", []):
                check_quote(index, ev, problems, "%s/%s" % (cand["a"], cand["b"]))
            continue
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
    ap.add_argument("--input", nargs="+")
    ap.add_argument("--corpus", help="directory containing corpus-manifest.json")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if bool(args.input) == bool(args.corpus):
        ap.error("choose --input or --corpus")
    report = validate(args.graph, args.input, corpus_root=args.corpus)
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
