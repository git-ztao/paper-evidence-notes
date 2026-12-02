"""Negative tests: broken graph or broken input must be caught, not smoothed over.

The dangerous failure for a knowledge graph is quiet: a quote that no longer
matches the paper, an edge whose endpoint was deleted, an alias merged without
a stated reason. Each of those is provoked here and must make validate.py fail.

Run: python tests/negative_test.py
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
DOCS = [os.path.join(FIX, "paper_a.md"), os.path.join(FIX, "paper_b.md")]


def run(script, *args):
    proc = subprocess.run([sys.executable, os.path.join(SCRIPTS, script)]
                          + list(args), capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def main():
    work = tempfile.mkdtemp(prefix="kg-neg-")
    checks = []

    def add(label, ok, detail=""):
        checks.append((label, ok, detail))

    # 1 unsupported file
    weird = os.path.join(work, "data.xyz")
    open(weird, "w").write("nothing")
    out = os.path.join(work, "o1")
    code, _o, err = run("kg_extract.py", "--input", weird, "--out", out)
    add("unsupported input no traceback", "Traceback" not in err,
        err.strip()[:70])
    add("unsupported input exits 1", code == 1, "code=%d" % code)

    # 2 empty document
    empty = os.path.join(work, "empty.md")
    open(empty, "w").write("")
    out = os.path.join(work, "o2")
    code, _o, _e = run("kg_extract.py", "--input", empty, "--out", out)
    add("empty document exits 1", code == 1, "code=%d" % code)
    graph = os.path.join(out, "graph.json")
    add("empty document still writes graph", os.path.exists(graph), "")

    # 3 missing graph
    code, _o, err = run("kg_query.py", "--graph", os.path.join(work, "nope.json"),
                        "conflicts")
    add("missing graph reports", code != 0, err.strip()[:60])

    # 4 tampered quote
    code, stdout, _e = run("kg_extract.py", "--input", *DOCS,
                           "--out", os.path.join(work, "o4"))
    good = os.path.join(work, "o4", "graph.json")
    data = json.load(open(good, encoding="utf-8"))
    for node in data["nodes"]:
        if node["evidence"]:
            node["evidence"][0]["quote"] = "这是一句原文里不存在的话。"
            break
    bad = os.path.join(work, "bad_quote.json")
    json.dump(data, open(bad, "w", encoding="utf-8"), ensure_ascii=False)
    code, stdout, _e = run("kg_validate.py", "--graph", bad, "--input", *DOCS)
    add("tampered quote fails", code == 1, stdout.strip().splitlines()[:1])
    add("tampered quote names the block", "quote_mismatch" in stdout, "")

    # 5 dangling edge
    data = json.load(open(good, encoding="utf-8"))
    victim = data["edges"][0]["src"]
    data["nodes"] = [n for n in data["nodes"] if n["id"] != victim]
    bad2 = os.path.join(work, "bad_edge.json")
    json.dump(data, open(bad2, "w", encoding="utf-8"), ensure_ascii=False)
    code, stdout, _e = run("kg_validate.py", "--graph", bad2, "--input", *DOCS)
    add("dangling edge fails", code == 1 and "dangling_edge" in stdout,
        stdout.strip().splitlines()[:2])

    # 6 merge without evidence
    data = json.load(open(good, encoding="utf-8"))
    if data["alias_merges"]:
        data["alias_merges"][0]["evidence"] = None
        bad3 = os.path.join(work, "bad_merge.json")
        json.dump(data, open(bad3, "w", encoding="utf-8"), ensure_ascii=False)
        code, stdout, _e = run("kg_validate.py", "--graph", bad3, "--input", *DOCS)
        add("merge without evidence fails", code == 1 and "merge_no_evidence" in stdout,
            stdout.strip().splitlines()[:2])
    else:
        add("merge without evidence fails", False, "fixture produced no merges")

    # 7 direct edge whose quote lacks an endpoint is demoted, not trusted
    data = json.load(open(good, encoding="utf-8"))
    if data["edges"]:
        data["edges"][0]["evidence"][0]["quote"] = "无关的一句话，没有任何对象。"
        bad4 = os.path.join(work, "bad_strength.json")
        json.dump(data, open(bad4, "w", encoding="utf-8"), ensure_ascii=False)
        code, stdout, _e = run("kg_validate.py", "--graph", bad4, "--json",
                               "--input", *DOCS)
        demoted = False
        try:
            report = json.loads(stdout)
            demoted = report["stats"]["coincident"] >= 1
        except Exception:                               # noqa: BLE001
            pass
        add("unquoted edge demoted", demoted, "coincident>=1")

    total = len(checks)
    failed = sum(1 for _l, ok, _d in checks if not ok)
    for label, ok, detail in checks:
        print("  [%s] %-34s %s" % ("ok  " if ok else "FAIL", label, detail))
    print("-" * 64)
    print("negative: %d/%d passed" % (total - failed, total))
    shutil.rmtree(work, ignore_errors=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
