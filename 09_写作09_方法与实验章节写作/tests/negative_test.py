"""Negative tests: bad inputs and bad citations must be reported, not absorbed.

A methods writer that silently accepts a wrong learning rate is worse than no
tool at all, so every case here is about *refusing*: refuse to read an unknown
format, refuse to check without a fact base, refuse a draft that cites a file
nobody read.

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


def run(script, *args):
    proc = subprocess.run([sys.executable, os.path.join(SCRIPTS, script)]
                          + list(args), capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def main():
    work = tempfile.mkdtemp(prefix="ms-neg-")
    checks = []

    def add(label, ok, detail=""):
        checks.append((label, ok, detail))

    out = os.path.join(work, "o")
    run("facts.py", "--input", os.path.join(FIX, "config.yaml"),
        os.path.join(FIX, "train.log"), "--out", out)
    facts = os.path.join(out, "facts.json")

    # 1 missing file
    code, _o, err = run("facts.py", "--input", os.path.join(work, "nope.yaml"),
                        "--out", out)
    add("missing facts input exits 1", code == 1, err.strip()[:50])
    add("missing input no traceback", "Traceback" not in err, "")

    # 2 unsupported format
    weird = os.path.join(work, "data.parquet")
    open(weird, "w").write("x")
    code, _o, err = run("facts.py", "--input", weird, "--out", out)
    add("unsupported format exits 1", code == 1, err.strip()[:50])
    add("unsupported format explains", "unsupported" in err.lower()
        or "Traceback" not in err, "")

    # 3 empty config
    empty = os.path.join(work, "empty.yaml")
    open(empty, "w").write("# nothing here\n")
    code, _o, _e = run("facts.py", "--input", empty, "--out", os.path.join(work, "o3"))
    add("empty config exits 1", code == 1, "code=%d" % code)

    # 4 checking without a fact base must refuse
    code, _o, err = run("check_draft.py", "--draft",
                        os.path.join(FIX, "draft_good.md"),
                        "--facts", os.path.join(work, "none.json"))
    add("check without facts exits 2", code == 2, err.strip()[:50])

    # 5 checking a missing draft must refuse
    code, _o, err = run("check_draft.py", "--draft",
                        os.path.join(work, "none.md"), "--facts", facts)
    add("check missing draft exits 2", code == 2, err.strip()[:50])

    # 6 a citation to a file nobody read is an error
    bad_cite = os.path.join(work, "cite.md")
    open(bad_cite, "w", encoding="utf-8").write(
        "# 4 环境\n\n学习率 0.01 `[notes.docx:12]`，seed 2024，"
        "PyTorch 2.1.0，命令 `python train.py --config config.yaml`，"
        "COCO v2017，验证集 mAP50 0.512。\n")
    code, stdout, _e = run("check_draft.py", "--draft", bad_cite,
                           "--facts", facts, "--json")
    codes = {f["code"] for f in json.loads(stdout)["findings"]}
    add("unknown cited file flagged", "CITE_UNKNOWN_FILE" in codes, sorted(codes))

    # 7 empty fact base turns every number into a finding (no silent pass)
    empty_facts = os.path.join(work, "empty_facts.json")
    json.dump({"skill": {}, "facts": [], "documents": [], "gaps": []},
              open(empty_facts, "w", encoding="utf-8"))
    code, stdout, _e = run("check_draft.py", "--draft",
                           os.path.join(FIX, "draft_good.md"),
                           "--facts", empty_facts, "--json")
    report = json.loads(stdout)
    add("empty fact base fails loudly", code == 1
        and report["counts"]["error"] > 0, report["counts"])

    # 8 harness without any input material
    bare = os.path.join(work, "bare")
    os.makedirs(os.path.join(bare, "in"), exist_ok=True)
    json.dump({"case_id": "x"}, open(os.path.join(bare, "in", "case.json"), "w"))
    code, _o, _e = run("harness_entry.py", "--input", os.path.join(bare, "in"),
                       "--out", os.path.join(bare, "out"))
    add("harness without material exits 2", code == 2, "code=%d" % code)
    result = json.load(open(os.path.join(bare, "out", "result.json"),
                            encoding="utf-8"))
    add("harness explains absence", result["status"] == "error"
        and bool(result["status_reason"]), result["status_reason"])

    total = len(checks)
    failed = sum(1 for _l, ok, _d in checks if not ok)
    for label, ok, detail in checks:
        print("  [%s] %-32s %s" % ("ok  " if ok else "FAIL", label, detail))
    print("-" * 62)
    print("negative: %d/%d passed" % (total - failed, total))
    shutil.rmtree(work, ignore_errors=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
