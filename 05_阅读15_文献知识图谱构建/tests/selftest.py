"""Self-test: does the graph say what the two fixtures actually say?

The fixtures are two short documents written for this test, with facts chosen
so that each failure mode has a witness:

  * one sentence compares two methods with a benchmark in between
    ("YOLOv9 ... on COCO, 1.1 AP higher than YOLOv8") -- the pair must not
    become COCO→YOLOv8;
  * two papers give opposite verdicts on the same pair -- the conflict must be
    found and both quotes kept;
  * an acronym is declared in parentheses -- merged, with the declaration as
    evidence;
  * `YOLO` never appears alone, so a bare-name merge must not happen either.

Run: python tests/selftest.py
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
FIX = os.path.join(HERE, "fixtures")
sys.path.insert(0, SCRIPTS)

DOCS = [os.path.join(FIX, "paper_a.md"), os.path.join(FIX, "paper_b.md")]


def run(script, *args):
    proc = subprocess.run([sys.executable, os.path.join(SCRIPTS, script)]
                          + list(args), capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def query(graph, *args):
    code, out, err = run("kg_query.py", "--graph", graph, "--json", *args)
    try:
        return json.loads(out)
    except Exception:                                   # noqa: BLE001
        return {"error": err or out}


def main():
    work = tempfile.mkdtemp(prefix="kg-selftest-")
    out = os.path.join(work, "out")
    checks = []

    def add(label, ok, detail=""):
        checks.append((label, ok, detail))

    code, stdout, err = run("kg_extract.py", "--input", *DOCS, "--out", out)
    add("extract runs", code == 0, (stdout or err).strip().splitlines()[:1])
    graph_path = os.path.join(out, "graph.json")
    if not os.path.exists(graph_path):
        print("  [FAIL] no graph produced:", err[:200])
        return 1
    data = json.load(open(graph_path, encoding="utf-8"))
    names = {n["name"] for n in data["nodes"]}
    edges = {(e["src_name"], e["type"], e["dst_name"]) for e in data["edges"]}

    add("model entities found",
        {"YOLOv9", "YOLOv10", "YOLOv8"} <= names, sorted(names))
    add("benchmark entity found", "COCO" in names, "COCO")
    add("metric entity found", "AP" in names, "AP")
    add("compare edge v9>v8", ("YOLOv9", "outperforms", "YOLOv8") in edges,
        sorted(edges))
    add("compare edge v10>v9", ("YOLOv10", "outperforms", "YOLOv9") in edges,
        "v10 beats v9")
    add("benchmark is not a method",
        not any(e[0] == "COCO" and e[1] == "outperforms" for e in edges),
        "no COCO→method edge")

    merged = {(m["canonical"], m["alias"]) for m in data["alias_merges"]}
    add("acronym merged", ("可编程梯度信息", "PGI") in merged, sorted(merged))
    add("merge keeps evidence",
        all(m.get("evidence") for m in data["alias_merges"]), "")
    add("no sentence-fragment nodes",
        not any(n.startswith(("采用", "并使用", "上达到")) for n in names),
        sorted(names))

    code, stdout, _err = run("kg_validate.py", "--graph", graph_path,
                             "--input", *DOCS)
    add("validate passes", code == 0, stdout.strip().splitlines()[:1])

    conf = query(graph_path, "conflicts")
    add("conflict detected", bool(conf.get("conflicts")), conf.get("note"))
    if conf.get("conflicts"):
        pair = {conf["conflicts"][0]["a"], conf["conflicts"][0]["b"]}
        add("conflict pair correct", pair == {"YOLOv9", "YOLOv10"}, pair)
        quotes = [e["evidence"][0]["quote"]
                  for e in conf["conflicts"][0]["edges"]]
        add("conflict keeps both quotes",
            len(quotes) == 2 and all(q for q in quotes), len(quotes))

    metrics = query(graph_path, "metrics", "--node", "YOLOv9")
    values = {(v["metric"], v["value"]): v for v in metrics.get("values", [])}
    add("subject-bound value", ("AP", "53.0") in values, list(values))
    add("subject scope marked",
        values.get(("AP", "53.0"), {}).get("scope") == "subject",
        values.get(("AP", "53.0"), {}).get("scope"))

    path = query(graph_path, "path", "--from", "YOLOv8", "--to", "YOLOv10")
    add("two-hop path found", path.get("answered"), path.get("note"))
    add("path hops carry evidence",
        all(h.get("evidence") for h in path.get("hops", [])), "")

    unknown = query(graph_path, "ask", "--query", "Which method beats ResNeSt?")
    add("unknown term reported", not unknown.get("answered")
        and "ResNeSt" in (unknown.get("missing_terms") or []),
        unknown.get("missing_terms"))

    missing = query(graph_path, "neighbors", "--node", "FasterRCNN")
    add("missing node answered honestly", missing.get("answered") is False,
        missing.get("note"))

    code, exp_out, err = run("kg_export.py", "--graph", graph_path, "--out", out)
    add("export runs", code == 0, (exp_out or err).strip().splitlines()[:1])
    graphml = os.path.join(out, "graph.graphml")
    md = os.path.join(out, "graph.md")
    html = os.path.join(out, "graph.html")
    ok_xml = False
    try:
        import xml.etree.ElementTree as ET
        ET.parse(graphml)
        ok_xml = True
    except Exception as exc:                            # noqa: BLE001
        ok_xml = "%s" % exc
    add("graphml is valid xml", ok_xml is True, ok_xml)
    add("markdown has edges with pages",
        os.path.exists(md) and "p1" in open(md, encoding="utf-8").read(), "")
    page = open(html, encoding="utf-8").read() if os.path.exists(html) else ""
    add("html is self-contained",
        bool(page) and "http://" not in page and "https://" not in page, "")

    total = len(checks)
    failed = sum(1 for _l, ok, _d in checks if not ok)
    for label, ok, detail in checks:
        print("  [%s] %-30s %s" % ("ok  " if ok else "FAIL", label, detail))
    print("-" * 62)
    print("selftest: %d/%d passed" % (total - failed, total))
    shutil.rmtree(work, ignore_errors=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
