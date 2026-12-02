"""Check a methods draft against the fact base, line by line.

The two failures that make a methods section useless are mechanical, so they
are checked mechanically:

  invented  a number in the draft that no fact contains       -> INVENTED_NUMBER
  missing   a fact the reader needs that the draft never says -> MISSING_PARAM

Around those sit the checks that catch a draft which is numerically clean but
still not reproducible: unit drift, a dataset version that changed on the way
from the config into prose, a reproduction list without a command, a limitation
paragraph made of boilerplate, and a comparison claim with no baseline.

    python scripts/check_draft.py --draft draft.md --facts facts.json

Exit 0 only when there is no error-level finding.
"""

import argparse
import io
import json
import os
import re
import sys

VERSION = "1.0.0"

SKIP_LINE = re.compile(r"^(#|\||>|\s*[-*]\s*\[|<!--|```)")
CITE = re.compile(r"`?\[([^\]\s]+:\d+)\]`?")
REF = re.compile(r"\b(p|pp|fig|figure|table|tab|eq|eqn|sec|section|算法|图|表|式)\.?\s*\d+",
                 re.I)
YEAR = re.compile(r"\b(19|20)\d{2}\b")
# A number glued to letters is part of a name, not a measurement: A100-80G,
# mAP50_95, v2017, COCO2017 must not be read as quantities.
NUMUNIT = re.compile(r"(?<![A-Za-z0-9_.:])"
                     r"([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
                     r"(?![A-Za-z0-9_])\s*"
                     r"(%|ms|s|min|h|GB|MB|fps|GFLOPs|M|K|B|mg/kg|mg/mL|mM|µM|uM|"
                     r"℃|°C|倍|×)?")
# versions that matter for reproduction: v2017, 2.1.0, torch2.1, 2024-05
VERSION_TOKEN = re.compile(r"\bv\d{4}\b|\b\d+\.\d+(?:\.\d+)?\b|"
                           r"\b[A-Za-z]+\s?\d+\.\d+(?:\.\d+)?\b|"
                           r"\b20\d\d-\d\d\b")
CLAIM = re.compile(r"(优于|好于|提升|提高|改善|显著|降低|outperform|improve|better)", re.I)
BASELINE = re.compile(r"(相比|对比|基线|相较于|versus|vs\.?|than|baseline)", re.I)
METRIC_WORD = re.compile(r"(mAP|AP\d*|IoU|F1|PSNR|SSIM|准确率|精度|召回|时延|FPS|"
                         r"accuracy|precision|recall|latency)", re.I)
CONDITION = re.compile(r"(当|若|如果|在.{0,12}时|除非|不适用|仅适用|when |if |unless|"
                       r"only applies)")
BOILER = re.compile(r"(由于时间|受限于时间|未来工作|有待进一步|条件有限|篇幅所限)")
REPRO = {
    "seed": re.compile(r"(seed|随机种子)", re.I),
    "env": re.compile(r"(torch|pytorch|cuda|python|版本|version|commit)", re.I),
    "command": re.compile(r"(python |bash |sh |命令|command|运行)", re.I),
    "data": re.compile(r"(数据集|dataset|下载|获取|split|划分)", re.I),
}
REQUIRED_CATS = {"seed": "随机种子", "split": "数据划分", "dataset": "数据集",
                 "version": "环境/版本", "command": "运行命令", "metric": "评价指标"}


def load_facts(path):
    with io.open(path, encoding="utf-8") as fh:
        return json.load(fh)


def numbers_in(text):
    out = []
    for m in NUMUNIT.finditer(text):
        out.append({"value": float(m.group(1)), "raw": m.group(1),
                    "unit": (m.group(2) or ""), "start": m.start()})
    return out


def known_values(facts):
    values = {}
    for fact in facts:
        if fact["value"] is None:
            continue
        values.setdefault(round(float(fact["value"]), 9), []).append(fact)
    return values


def add(findings, code, severity, message, line=0, hint="", quote=""):
    findings.append({"code": code, "severity": severity, "line": line,
                     "message": message, "hint": hint, "quote": quote[:160]})


def check(draft_path, facts_payload):
    facts = facts_payload["facts"]
    with io.open(draft_path, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    text = "\n".join(lines)
    findings = []
    values = known_values(facts)

    # ---- C1 invented numbers -----------------------------------------
    checked = 0
    section = ""
    for no, line in enumerate(lines, 1):
        if line.startswith("#"):
            section = line.lstrip("# ").strip()
            continue
        if SKIP_LINE.match(line):
            continue
        in_limits = any(k in section for k in ("限制", "局限", "limitation"))
        cleaned = CITE.sub(" ", line)
        cleaned = REF.sub(" ", cleaned)
        cleaned = re.sub(r"\bv?\d+(?:\.\d+){2,}\b", " ", cleaned)
        cleaned = YEAR.sub(" ", cleaned)
        for num in numbers_in(cleaned):
            checked += 1
            key = round(num["value"], 9)
            candidates = values.get(key, [])
            if not candidates:
                if num["value"].is_integer() and 1 <= num["value"] <= 12 \
                        and re.search(r"(步骤|第\s*%d|Step)" % num["value"], cleaned):
                    continue
                if in_limits:
                    # a limitation often states the author's own boundary,
                    # which no config can contain; surface it, do not block
                    add(findings, "LIMIT_BOUNDARY_UNSOURCED", "warn",
                        "限制条件中的边界 %s%s 没有底稿来源" % (num["raw"], num["unit"]),
                        no, "确认这是作者设定的边界，并在正文写明依据", line.strip())
                else:
                    add(findings, "INVENTED_NUMBER", "error",
                        "数值 %s%s 不在事实底稿中" % (num["raw"], num["unit"]),
                        no, "核对配置文件/日志；没有依据就删除或写“未报告”",
                        line.strip())
                continue
            units = {f["unit"] for f in candidates if f["unit"]}
            if num["unit"] and units and num["unit"] not in units:
                add(findings, "UNIT_MISMATCH", "error",
                    "数值 %s 的单位写成 %s，底稿为 %s"
                    % (num["raw"], num["unit"], "/".join(sorted(units))),
                    no, "单位必须与配置文件/日志一致", line.strip())

    # ---- C2 missing required parameters ------------------------------
    body = text.replace("待作者确认", " ")
    for cat, label in REQUIRED_CATS.items():
        if cat not in {f["category"] for f in facts}:
            continue
        mentioned = any(f["key"].lower() in body.lower()
                        or f["raw"].lower() in body.lower()
                        or (f["value"] is not None
                            and re.search(r"(?<![\d.])%s(?![\d.])"
                                          % re.escape("%g" % f["value"]), body))
                        for f in facts if f["category"] == cat)
        if not mentioned:
            add(findings, "MISSING_PARAM", "error",
                "底稿里有「%s」，正文没有写到" % label, 0,
                "补进对应小节；读者复现需要这一项")

    # ---- C3 dataset / environment version drift ----------------------
    versioned = [f for f in facts
                 if f["category"] in ("dataset", "version")
                 and VERSION_TOKEN.search(f["raw"])]
    for fact in versioned:
        for token in VERSION_TOKEN.findall(fact["raw"]):
            token = token if isinstance(token, str) else "".join(token)
            if not token:
                continue
            if token in text:
                continue
            similar = VERSION_TOKEN.findall(text)
            add(findings, "VERSION_DRIFT", "error",
                "底稿中的版本 %s（%s）没有出现在正文" % (token, fact["key"]), 0,
                "正文出现的相近版本：%s" % (", ".join(similar[:4]) or "无"))

    # ---- C4 reproduction list completeness ---------------------------
    for key, pattern in REPRO.items():
        if not pattern.search(text):
            add(findings, "REPRO_INCOMPLETE", "error",
                "复现清单缺少「%s」" % {"seed": "随机种子", "env": "环境版本",
                                       "command": "运行命令", "data": "数据获取"}[key],
                0, "在实验设置或附录中补上")

    # ---- C5 limitation quality ---------------------------------------
    lim = _section(lines, ("限制", "局限", "limitation"))
    if lim is None:
        add(findings, "LIMIT_MISSING", "error", "没有「限制条件」小节", 0,
            "限制条件要指向具体失效场景")
    else:
        start, body_lines = lim
        body_text = "\n".join(body_lines)
        if BOILER.search(body_text) and not CONDITION.search(body_text):
            add(findings, "LIMIT_VAGUE", "warn",
                "限制条件像套话（出现“由于时间/未来工作”等），没有具体失效条件",
                start, "改写为“当<条件>时，该方法不适用，因为<原因>”")
        if not CONDITION.search(body_text):
            add(findings, "LIMIT_UNCONDITIONED", "warn",
                "限制条件没有给出适用/失效条件", start,
                "补上“当…时/若…则不适用”的边界")

    # ---- C6 claims without baseline or metric ------------------------
    for no, line in enumerate(lines, 1):
        if SKIP_LINE.match(line) or not CLAIM.search(line):
            continue
        if not METRIC_WORD.search(line) or not BASELINE.search(line):
            add(findings, "CLAIM_UNSUPPORTED", "error",
                "比较性表述缺少%s" % ("指标" if not METRIC_WORD.search(line)
                                      else "基线/对照"),
                no, "写成“相比 <基线>，<指标> 从 A 变为 B（来源）]", line.strip())

    # ---- C7 citation markers must name a file that exists -------------
    known_files = {os.path.basename(d.get("file", "")) for d in
                   facts_payload.get("documents", [])}
    cited = len(CITE.findall(text))
    for no, line in enumerate(lines, 1):
        for ref in CITE.findall(line):
            fname = ref.rsplit(":", 1)[0]
            if known_files and fname not in known_files:
                add(findings, "CITE_UNKNOWN_FILE", "error",
                    "引用了底稿里不存在的文件 %s" % fname, no,
                    "来源标记必须指向实际读过的文件；不要凭印象写文件名")
    if facts and cited == 0:
        add(findings, "NO_SOURCE_MARKER", "warn",
            "正文没有任何 [文件:行号] 形式的来源标记", 0,
            "至少关键数值要带来源，便于作者与审稿人回查")

    errors = [f for f in findings if f["severity"] == "error"]
    return {"ok": not errors, "findings": findings, "numbers_checked": checked,
            "citations": cited,
            "counts": {"error": len(errors),
                       "warn": len(findings) - len(errors)}}


def _section(lines, keywords):
    for i, line in enumerate(lines):
        if line.startswith("#") and any(k in line.lower() or k in line
                                        for k in keywords):
            body = []
            for nxt in lines[i + 1:]:
                if nxt.startswith("#"):
                    break
                body.append(nxt)
            return i + 1, body
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description="check a draft against the facts")
    ap.add_argument("--draft", required=True)
    ap.add_argument("--facts", default="facts.json")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    if not os.path.exists(args.draft):
        sys.stderr.write("draft not found: %s\n" % args.draft)
        return 2
    if not os.path.exists(args.facts):
        sys.stderr.write("facts not found: %s\n" % args.facts)
        return 2
    report = check(args.draft, load_facts(args.facts))
    if args.json:
        sys.stdout.write(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    else:
        sys.stdout.write("check: %s  numbers=%d citations=%d errors=%d warns=%d\n"
                         % ("PASS" if report["ok"] else "FAIL",
                            report["numbers_checked"], report["citations"],
                            report["counts"]["error"], report["counts"]["warn"]))
        for f in report["findings"][:14]:
            sys.stdout.write("  [%s] %-20s L%-3s %s\n"
                             % ("ERR" if f["severity"] == "error" else "warn",
                                f["code"], f["line"] or "-", f["message"]))
            if f["hint"]:
                sys.stdout.write("         → %s\n" % f["hint"])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
