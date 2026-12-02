"""Self-test: a good draft passes, a bad draft is caught for every reason.

The fixtures are a config, a log and two drafts written for this test. The bad
draft fails in six independent ways, so each check has a witness:
an invented learning rate, a missing seed, a changed dataset version, a
reproduction list without a command, a comparison with no baseline, and a
limitation made of boilerplate.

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


def run(script, *args):
    proc = subprocess.run([sys.executable, os.path.join(SCRIPTS, script)]
                          + list(args), capture_output=True, text=True)
    return proc.returncode, proc.stdout, proc.stderr


def main():
    work = tempfile.mkdtemp(prefix="ms-selftest-")
    out = os.path.join(work, "out")
    checks = []

    def add(label, ok, detail=""):
        checks.append((label, ok, detail))

    config = os.path.join(FIX, "config.yaml")
    log = os.path.join(FIX, "train.log")
    code, stdout, err = run("facts.py", "--input", config, log, "--out", out)
    add("facts collected", code == 0, (stdout or err).strip().splitlines()[:1])
    facts_path = os.path.join(out, "facts.json")
    payload = json.load(open(facts_path, encoding="utf-8"))
    add("numeric facts found", payload["counts"]["numeric"] >= 10,
        payload["counts"])
    keys = {f["key_norm"] for f in payload["facts"]}
    add("seed captured", "seed" in keys, sorted(keys)[:8])
    add("split captured", any("split" in k for k in keys), "split")
    add("source line recorded",
        all(isinstance(f["source"]["line"], int) for f in payload["facts"]), "")

    code, stdout, _e = run("plan_sections.py", "--facts", facts_path, "--out", out)
    add("skeleton generated", code == 0, stdout.strip().splitlines()[:1])
    skeleton = open(os.path.join(out, "skeleton.md"), encoding="utf-8").read()
    add("skeleton cites file:line", "[config.yaml:" in skeleton, "")
    add("skeleton marks gaps",
        "待作者确认" in skeleton or "TODO" in skeleton, "")
    params = open(os.path.join(out, "params.csv"), encoding="utf-8").read()
    add("params table written", params.count("\n") >= 6, params.count("\n"))

    good = os.path.join(FIX, "draft_good.md")
    code, stdout, _e = run("check_draft.py", "--draft", good, "--facts", facts_path)
    add("good draft passes", code == 0, stdout.strip().splitlines()[:1])

    bad = os.path.join(FIX, "draft_bad.md")
    code, stdout, _e = run("check_draft.py", "--draft", bad, "--facts", facts_path,
                           "--json")
    report = json.loads(stdout)
    codes = {f["code"] for f in report["findings"]}
    add("bad draft fails", code == 1, report["counts"])
    for code_name in ("INVENTED_NUMBER", "MISSING_PARAM", "VERSION_DRIFT",
                      "REPRO_INCOMPLETE", "LIMIT_VAGUE", "CLAIM_UNSUPPORTED",
                      "NO_SOURCE_MARKER"):
        add("detects %s" % code_name, code_name in codes, sorted(codes))

    # a unit change must be caught even though the number itself is real
    unit_draft = os.path.join(work, "draft_unit.md")
    open(unit_draft, "w", encoding="utf-8").write(
        "# 4 环境\n\n峰值显存 38.4 MB，PyTorch 2.1.0，seed 2024，"
        "命令 `python train.py --config config.yaml`，COCO v2017，mAP50 0.512。\n")
    _c, stdout, _e = run("check_draft.py", "--draft", unit_draft,
                         "--facts", facts_path, "--json")
    codes = {f["code"] for f in json.loads(stdout)["findings"]}
    add("unit drift detected", "UNIT_MISMATCH" in codes, sorted(codes))

    # reproducibility: same inputs, same facts, byte for byte
    out2 = os.path.join(work, "out2")
    run("facts.py", "--input", config, log, "--out", out2)
    a = open(facts_path, "rb").read()
    b = open(os.path.join(out2, "facts.json"), "rb").read()
    add("facts reproducible", a == b, "")

    # harness: with a draft in the box it checks; without one it writes a skeleton
    h1 = os.path.join(work, "h1")
    os.makedirs(os.path.join(h1, "in"), exist_ok=True)
    for name in ("config.yaml", "train.log"):
        shutil.copy(os.path.join(FIX, name), os.path.join(h1, "in", name))
    json.dump({"case_id": "ms-1"}, open(os.path.join(h1, "in", "case.json"), "w"))
    code, stdout, _e = run("harness_entry.py", "--input", os.path.join(h1, "in"),
                           "--out", os.path.join(h1, "out"))
    add("harness builds skeleton", code == 0, stdout.strip().splitlines()[:1])
    add("skeleton artifact exists",
        os.path.exists(os.path.join(h1, "out", "skeleton.md")), "")

    h2 = os.path.join(work, "h2")
    os.makedirs(os.path.join(h2, "in"), exist_ok=True)
    for name in ("config.yaml", "train.log", "draft_good.md"):
        shutil.copy(os.path.join(FIX, name), os.path.join(h2, "in", name))
    json.dump({"case_id": "ms-2"}, open(os.path.join(h2, "in", "case.json"), "w"))
    code, _o, _e = run("harness_entry.py", "--input", os.path.join(h2, "in"),
                       "--out", os.path.join(h2, "out"))
    result = json.load(open(os.path.join(h2, "out", "result.json"),
                            encoding="utf-8"))
    add("harness checks draft", result["status"] in ("success", "partial"),
        result["status"])
    add("harness reports findings list", isinstance(result["findings"], list), "")

    total = len(checks)
    failed = sum(1 for _l, ok, _d in checks if not ok)
    for label, ok, detail in checks:
        print("  [%s] %-28s %s" % ("ok  " if ok else "FAIL", label, detail))
    print("-" * 62)
    print("selftest: %d/%d passed" % (total - failed, total))
    shutil.rmtree(work, ignore_errors=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
