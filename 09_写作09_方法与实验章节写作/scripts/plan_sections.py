"""Turn the fact base into an evidence-bound skeleton for the chapter.

The skeleton is not prose to submit; it is the spine the prose must follow.
Every fact is placed in the section that needs it, with a citation marker
`[文件名:行号]`, and everything the fact base cannot supply becomes an explicit
`待作者确认` marker instead of a sentence the model would have to make up.

    python scripts/plan_sections.py --facts out/facts.json --out out
"""

import argparse
import io
import json
import os
import sys

VERSION = "1.0.0"

SECTIONS = [
    ("3.1", "方法总体流程",
     "说明数据如何进入模型、经过哪些步骤、输出什么；本文件只给骨架，正文由作者写。",
     ["dataset", "command"]),
    ("3.2", "关键步骤",
     "每一步写清输入、操作、输出与判断条件；一步一行，不要把多步压成一句。",
     ["command"]),
    ("4.1", "数据与划分",
     "数据集名称、版本、规模、预处理、划分比例与随机方式。",
     ["dataset", "split", "version"]),
    ("4.2", "参数设置",
     "逐项列出参数、取值、单位、作用对象与来源；与参数表保持一一对应。",
     ["lr", "batch", "epoch", "optim", "seed"]),
    ("4.3", "环境与复现",
     "硬件、软件版本、随机种子、运行命令；他人照此可复现。",
     ["hw", "version", "seed", "command"]),
    ("5", "对照实验",
     "基线对象及其版本、是否同预算、评价指标与统计方式。",
     ["metric"]),
    ("6", "限制条件",
     "限制要落到具体失效场景（当…时/若…则不适用），不要写套话。",
     []),
]


def load(path):
    with io.open(path, encoding="utf-8") as fh:
        return json.load(fh)


def fmt_fact(fact):
    text = fact["raw"]
    source = fact["source"]
    where = "%s%s" % (source["file"], "#" + source["pointer"] if "pointer" in source else ":" + str(source["line"]))
    mark = "（作者确认）" if fact["status"] == "confirmed" else ""
    return "- %s = %s%s  `[%s]`" % (fact["key"], text, mark, where)


def build(payload):
    facts = payload["facts"]
    by_cat = {}
    for fact in facts:
        by_cat.setdefault(fact["category"], []).append(fact)

    lines = ["# 方法与实验章节（骨架，待写）", "",
             "> 本文件由 `plan_sections.py` 生成：事实按来源排好，缺的部分标为",
             "> `待作者确认`。正文请在此基础上撰写，**不要新增任何未在此出现的数值**。",
             ""]
    gaps = {g["category"]: g for g in payload.get("gaps", [])}
    outline = []

    for number, title, hint, cats in SECTIONS:
        lines.append("## %s %s" % (number, title))
        lines.append("")
        lines.append("<!-- %s -->" % hint)
        lines.append("")
        used = []
        for cat in cats:
            for fact in by_cat.get(cat, []):
                lines.append(fmt_fact(fact))
                used.append(fact["key"])
        for cat in cats:
            if cat not in by_cat:
                gap = gaps.get(cat, {})
                lines.append("> 待作者确认：%s（事实底稿中未找到，写作时不要补数）"
                             % gap.get("missing", cat))
        if not used and not cats:
            lines.append("> 待作者确认：限制条件的具体适用边界与失效场景。")
        lines.append("")
        lines.append("[[TODO: 撰写 %s 的正文段落，引用上方每条事实的 [文件:行号]]]"
                     % title)
        lines.append("")
        outline.append({"number": number, "title": title,
                        "facts": used, "hint": hint})

    other = [f for f in facts if f["category"] == "other"]
    if other:
        lines += ["## 附：其他事实（未分类，按需写入正文）", ""]
        lines += [fmt_fact(f) for f in other]
        lines.append("")
    return "\n".join(lines) + "\n", outline


def params_csv(facts):
    rows = [["参数", "取值", "单位", "类别", "来源文件", "来源行", "状态", "原文", "JSON Pointer", "列名"]]
    for fact in facts:
        if fact["value"] is None:
            continue
        rows.append([fact["key"], fact["raw"], fact["unit"], fact["category"],
                     fact["source"]["file"], fact["source"]["line"],
                     fact["status"], fact["quote"], fact["source"].get("pointer", ""),
                     fact["source"].get("column", "")])
    return rows


def main(argv=None):
    ap = argparse.ArgumentParser(description="write the chapter skeleton")
    ap.add_argument("--facts", default="facts.json")
    ap.add_argument("--out", default=".")
    args = ap.parse_args(argv)
    if not os.path.exists(args.facts):
        sys.stderr.write("facts not found: %s\n" % args.facts)
        return 2
    payload = load(args.facts)
    text, outline = build(payload)
    out = args.out
    if not os.path.isdir(out):
        os.makedirs(out)
    with io.open(os.path.join(out, "skeleton.md"), "w", encoding="utf-8",
                 newline="\n") as fh:
        fh.write(text)
    import csv
    with io.open(os.path.join(out, "params.csv"), "w", encoding="utf-8",
                 newline="") as fh:
        writer = csv.writer(fh)
        writer.writerows(params_csv(payload["facts"]))
    with io.open(os.path.join(out, "outline.json"), "w", encoding="utf-8",
                 newline="\n") as fh:
        json.dump({"sections": outline, "gaps": payload.get("gaps", [])},
                  fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print("skeleton: %d sections, %d facts placed, %d gaps"
          % (len(outline), sum(len(s["facts"]) for s in outline),
             len(payload.get("gaps", []))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
