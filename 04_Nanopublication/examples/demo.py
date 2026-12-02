"""Exercise published synthetic example data. This is not a scientific extractor."""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
NANO = HERE.parent / "scripts" / "nano.py"
os.environ["PYTHONUTF8"] = "1"


def dump(path, x):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(x, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def run(*args, want=0):
    p = subprocess.run([sys.executable, "-B", str(NANO), *map(str, args)], capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    if p.returncode != want:
        raise AssertionError((p.returncode, want, p.stdout, p.stderr))
    return p.stdout.strip() or p.stderr.strip()


def drafts(key, blocks):
    ans = []
    for x in key:
        primary = {"block": blocks[x["e"][0]], "quote": x["e"][1], "role": "direct"}
        sides, extras = ([], {})
        if "side" in x:
            sides.append({"block": blocks[x["side"][0]], "quote": x["side"][1], "role": "qualifier"})
        if "rl" in x:
            extras["relation_label"] = x["rl"]
        statement = "模式 Q 的等待时间为 8 ms" if x["e"][0] == 19 else (
            "空载试验中，乙机记录到跳变" if x["s"] == "乙机跳变" else x["e"][1])
        ans.append({
            "statement": statement, "subject": x["s"], "relation": x["r"], "object": x["o"],
            "polarity": x.get("p", "affirmed"), "modality": x.get("m", "stated"),
            "support": "direct", "attribution": x.get("a", "authors_result"), "qualifiers": x.get("q", {}),
            "evidence": [primary] + sides, "confidence": {
                "level": "medium" if sides or x.get("a") in ("cited_work", "authors_interpretation") else "high",
                "rationale": "合成练习：按参考键人工对齐括定范围，关系和客体逐项与原句核对。"
            }, **extras,
        })
    return ans


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True, help="new scratch output directory")
    ap.add_argument("--one", action="store_true", help="minimal one-assertion call")
    p = ap.parse_args()
    out = p.out.resolve()
    if out.is_relative_to(HERE.parent):
        raise ValueError("put run output outside the skill package")
    out.mkdir(parents=True, exist_ok=False)
    original, draft_path, case_path, idx_path = out / "input", out / "draft.json", out / "input" / "case.json", out / "index.json"
    original.mkdir()
    shutil.copyfile(HERE / "practice.json", original / "practice.json")
    case = {"case_id": "synthetic-nano-demo",
            "output_contract": {"properties": {"case_id": {"type": "string"}, "status": {"enum": ["completed","partial","unable_to_determine"]},
                "nanopublications": {"type": "array"}, "uncertainty": {"type": "array"},
                "sources": {"type": "array"}, "changes": {"type": "array"}, "research_question": {"type": "string"}}}}
    dump(case_path, case)
    print(run("index", "--input", original, "--source", "practice.json", "--output", idx_path))
    blocks = {int(b["location"]["id"].split("-")[-1]): b["id"] for b in load(idx_path)["blocks"] if b["location"].get("kind") == "text"}
    keys = load(HERE / "answer-key.json")[:1] if p.one else load(HERE / "answer-key.json")
    draft = {"status": "success", "status_labels": {"success":"completed"},
             "candidates": drafts(keys, blocks),
             "scope_coverage": [{"target":"合成练习", "status":"covered"}],
             "semantic_review": {"assessment":"人工标注的合成题集关系和限定供回归用，不作为 Agent 语义能力基准。"},
             "contract_fields": {"research_question": "合成练习：如何拆解和回查本材料？"}}
    dump(draft_path, draft)
    options = ["--input", original, "--case", case_path, "--index", idx_path, "--draft", draft_path]
    print(run("export", *options, "--output", out / "valid"))
    print(run("check", *options, "--output", out / "valid"))
    rows = load(out / "valid" / "result.json")["nanopublications"]
    if len(rows) != len(keys):
        raise AssertionError("fixture did not produce all expected atomic claims")
    index_by_id = {b["id"]: b["text"] for b in load(idx_path)["blocks"]}
    for row in rows:
        if row["relation"] == "reports_no_difference":
            assert row["modality"] == "not_detected"
        for span in row["evidence"]:
            assert index_by_id[span["block_id"]][span["start"]:span["end"]] == span["quote"]
    if p.one:
        return
    dup, bad, bad_offset = (deepcopy(draft["candidates"][0]) for _ in range(3))
    bad["evidence"][0]["quote"] = "凭空替换 5 ms"
    bad_offset["evidence"][0]["start"] = 1
    draft["candidates"].extend([dup, bad, bad_offset])
    dump(draft_path, draft)
    print(run("export", *options, "--output", out / "negative"))
    report = load(out / "negative" / "review.json")
    assert report["status"] == "partial" and len(report["rejected"]) == 2 and len(report["deduplication"]) == 1
    assert report["accepted_count"] == 20
    draft["contract_fields"] = {}
    dump(draft_path, draft)
    print(run("export", *options, "--output", out / "bad-contract", want=3))
    assert load(out / "bad-contract" / "result.json")["research_question"] is None
    fn = original / "practice.json"
    untouched = fn.read_bytes()
    try:
        fn.write_bytes(untouched + b"\n")
        print(run("check", *options, "--output", out / "valid", want=2))
    finally:
        fn.write_bytes(untouched)
    dump(draft_path, {**draft, "candidates": drafts(keys, blocks),
                      "contract_fields": {"research_question":"合成练习：如何拆解和回查本材料？"}})
    print(run("check", *options, "--output", out / "valid"))


if __name__ == "__main__":
    main()
