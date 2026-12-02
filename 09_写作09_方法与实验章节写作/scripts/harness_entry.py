"""Harbor entry point: /input/case.json -> /app/output/result.json.

Order of work, which mirrors how the chapter should be written:

  1. collect the fact base from every config/log/table/note in the input;
  2. if the case supplies a draft, check it against that fact base;
     if not, generate the evidence-bound skeleton the author will fill in;
  3. report status, gaps, findings and the artifacts, with file:line sources.

Nothing is written into the chapter that the fact base does not contain; a
missing field becomes `待作者确认`, never a plausible number.
"""

import argparse
import csv
import glob
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import facts as fx                                      # noqa: E402
import plan_sections as pz                              # noqa: E402
import check_draft as ck                                # noqa: E402

FACT_EXT = (".yaml", ".yml", ".json", ".csv", ".tsv", ".log", ".txt", ".md",
            ".markdown", ".ini", ".cfg", ".toml")


def find_inputs(root, case):
    raw = json.dumps(case, ensure_ascii=False)
    named = []
    for token in raw.replace('"', " ").replace(",", " ").split():
        if token.lower().endswith(FACT_EXT):
            cand = token if os.path.isabs(token) else os.path.join(root, token)
            if not os.path.exists(cand):
                cand = os.path.join(root, os.path.basename(token))
            if os.path.exists(cand):
                named.append(cand)
    if not named:
        for ext in FACT_EXT:
            named.extend(glob.glob(os.path.join(root, "*" + ext)))
    # the case descriptor and prior outputs are not evidence
    skip = {"case.json", "result.json", "facts.json", "outline.json"}
    named = sorted({os.path.abspath(p) for p in named
                    if os.path.basename(p).lower() not in skip},
                   key=lambda p: os.path.basename(p).lower())
    drafts = [p for p in named if "draft" in os.path.basename(p).lower()
              or "草稿" in os.path.basename(p)]
    facts_files = [p for p in named if p not in drafts]
    return facts_files, drafts


def main(argv=None):
    ap = argparse.ArgumentParser(description="write/check a methods chapter")
    ap.add_argument("--input", default="/input")
    ap.add_argument("--out", default="/app/output")
    args = ap.parse_args(argv)
    case = {}
    case_path = os.path.join(args.input, "case.json")
    if os.path.exists(case_path):
        try:
            with io.open(case_path, encoding="utf-8-sig") as fh:
                case = json.load(fh)
        except Exception:                              # noqa: BLE001
            case = {}
    case_id = str(case.get("case_id") or case.get("id") or "methods-case")
    facts_files, drafts = find_inputs(args.input, case)

    if not facts_files:
        payload = {"case_id": case_id, "status": "error",
                   "status_reason": ["输入中没有可读的事实底稿（config/log/csv/notes）"],
                   "skill": {"name": "methods-section-writer",
                             "version": fx.VERSION},
                   "findings": [], "skeleton": None}
        fx_main = os.path.join(args.out, "result.json")
        d = os.path.dirname(fx_main)
        if d and not os.path.isdir(d):
            os.makedirs(d)
        with io.open(fx_main, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        sys.stderr.write("no fact base found under %s\n" % args.input)
        return 2

    collected, meta = fx.collect(facts_files)
    payload = {"skill": {"name": "methods-section-writer", "version": fx.VERSION},
               "facts": collected, "documents": meta, "gaps": fx.gaps(collected),
               "counts": {"facts": len(collected),
                          "numeric": sum(1 for f in collected
                                         if f["value"] is not None),
                          "confirmed": sum(1 for f in collected
                                           if f["status"] == "confirmed")}}
    out = args.out
    if not os.path.isdir(out):
        os.makedirs(out)
    with io.open(os.path.join(out, "facts.json"), "w", encoding="utf-8",
                 newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
        fh.write("\n")

    report = None
    drafted = None
    if drafts:
        drafted = os.path.abspath(drafts[0])
        report = ck.check(drafted, payload)
    else:
        text, outline = pz.build(payload)
        with io.open(os.path.join(out, "skeleton.md"), "w", encoding="utf-8",
                     newline="\n") as fh:
            fh.write(text)
        with io.open(os.path.join(out, "params.csv"), "w", encoding="utf-8",
                     newline="") as fh:
            writer = csv.writer(fh)
            writer.writerows(pz.params_csv(collected))
        with io.open(os.path.join(out, "outline.json"), "w", encoding="utf-8",
                     newline="\n") as fh:
            json.dump({"sections": outline, "gaps": payload["gaps"]}, fh,
                      ensure_ascii=False, indent=2)

    status = "success"
    reasons = []
    if not collected:
        status = "error"
        reasons.append("未从底稿中抽到任何事实，需人工确认文件内容")
    if report and not report["ok"]:
        status = "partial"
        reasons.append("草稿有 %d 处错误级问题，见 findings"
                       % report["counts"]["error"])
    unreadable = [m["file"] for m in meta if m.get("error")]
    if unreadable:
        status = "partial" if status == "success" else status
        reasons.append("以下文件无法读取：%s" % "、".join(unreadable))
    if payload["gaps"]:
        reasons.append("底稿缺少 %d 类字段，已在 gaps 中标为待作者确认"
                       % len(payload["gaps"]))

    result = {
        "case_id": case_id,
        "skill": payload["skill"],
        "question": case.get("question") or case.get("task"),
        "status": status,
        "status_reason": reasons or ["事实齐备，草稿通过校验"],
        "inputs": {"facts_files": [os.path.basename(p) for p in facts_files],
                   "draft": os.path.basename(drafted) if drafted else None},
        "facts": {"counts": payload["counts"], "by_category": _by_cat(collected),
                  "path": "facts.json"},
        "gaps": payload["gaps"],
        "findings": (report["findings"] if report else []),
        "checks": ({"numbers_checked": report["numbers_checked"],
                    "citations": report["citations"],
                    "errors": report["counts"]["error"],
                    "warns": report["counts"]["warn"]} if report else {}),
        "artifacts": (["facts.json", "skeleton.md", "params.csv", "outline.json"]
                      if not drafts else ["facts.json", "result.json"]),
        "uncertainty": ([{"kind": "missing_fields",
                          "note": "待作者确认：%s"
                                  % "、".join(g["missing"] for g in payload["gaps"])}]
                        if payload["gaps"] else []),
    }
    with io.open(os.path.join(out, "result.json"), "w", encoding="utf-8",
                 newline="\n") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    sys.stdout.write("harness: %s case=%s facts=%d %s\n"
                     % (status, case_id, len(collected),
                        "checked=%s" % os.path.basename(drafted) if drafted
                        else "skeleton generated"))
    return 0 if status in ("success", "partial") else 1


def _by_cat(collected):
    out = {}
    for fact in collected:
        out[fact["category"]] = out.get(fact["category"], 0) + 1
    return out


if __name__ == "__main__":
    sys.exit(main())
