"""Render findings as a page a human reads, not a JSON blob they parse.

`diagnostics.json` exists for downstream tools. An author does not want to
open it, and a reviewer should not have to. This module writes the same
evidence as a document that answers, in order:

    1. what is broken (errors, worst first, with file:line);
    2. what is suspicious (warnings);
    3. what only you can decide (notes);
    4. what changed since the last version;
    5. what this run could not check.

Order matters more than formatting. An author fixes top-down, and a report
that leads with forty notes teaches them to close it.
"""

import io
import os

SEV_ORDER = {"error": 0, "warn": 1, "note": 2}
SEV_LABEL = {"error": "错误", "warn": "警告", "note": "提示"}
_CN_NUM = {1: "一", 2: "二", 3: "三", 4: "四", 5: "五", 6: "六", 7: "七"}


def _where(finding):
    file_name = finding.get("file") or "?"
    line = finding.get("line")
    col = finding.get("col")
    if line and col:
        return "`%s:%s:%s`" % (file_name, line, col)
    if line:
        return "`%s:%s`" % (file_name, line)
    return "`%s`" % file_name


def render(result, diagnostics):
    findings = sorted(diagnostics.get("findings", []),
                      key=lambda f: (SEV_ORDER.get(f["severity"], 3),
                                     f.get("line") or 0))
    chapter = [0]

    def heading(title):
        chapter[0] += 1
        add("## %s、%s" % (_CN_NUM[chapter[0]], title))

    errors = [f for f in findings if f["severity"] == "error"]
    warns = [f for f in findings if f["severity"] == "warn"]
    notes = [f for f in findings if f["severity"] == "note"]

    out = []
    add = out.append
    add("# LaTeX 检查报告")
    add("")
    add("**结论**：%s" % "；".join(result.get("status_reason") or ["—"]))
    add("")
    add("| 项 | 值 |")
    add("|-|-|")
    add("| 主文件 | `%s` |" % result["inputs"].get("main"))
    add("| 子文件 | %s |"
        % ("、".join("`%s`" % x for x in result["inputs"].get("included") or [])
           or "无"))
    add("| 错误 / 警告 / 提示 | %d / %d / %d |"
        % (len(errors), len(warns), len(notes)))
    build = result.get("build") or {}
    add("| 编译模式 | %s |" % ("真实编译" if build.get("mode") == "live"
                               else "静态推演（无引擎）"))
    add("| 预期轮次 | %s |" % build.get("planned_runs"))
    add("| 可复现性 | %s |"
        % ("已验证" if (result.get("repro") or {}).get("verified")
           else "**未验证**"))
    add("")

    if errors:
        heading("%d 处错误：会让编译失败或成品出错" % len(errors))
        add("")
        add("先修这一节。修完后重跑，很多后面的条目会自己消失——")
        add("它们的根因是这里的某一条。")
        add("")
        for finding in errors:
            _entry(add, finding)
    else:
        heading("错误")
        add("")
        add("无。源码结构完整，没有会让编译失败的问题。")
        add("")

    if warns:
        heading("%d 处警告：能编译，但成品可能不对" % len(warns))
        add("")
        for finding in warns:
            _entry(add, finding)

    if notes:
        heading("%d 条提示：需要你判断" % len(notes))
        add("")
        for finding in notes:
            add("- %s %s——%s" % (_where(finding), finding["message"],
                                 finding["fix"]))
        add("")

    diff = result.get("diff")
    if diff:
        heading("改稿对比")
        add("")
        add("`%s` → `%s`" % (diff.get("original"), diff.get("revised")))
        add("")
        add("| 类型 | 数量 |")
        add("|-|-|")
        for key, label in (("value_changes", "数值变动"),
                           ("value_removed", "数值所在句消失"),
                           ("ref_changes", "交叉引用改向"),
                           ("cite_changes", "文献引用变动"),
                           ("math_changes", "公式变动"),
                           ("section_changes", "小节标题变动"),
                           ("unannotated", "未注明原因的数值变动")):
            add("| %s | %s |" % (label, diff.get(key, 0)))
        add("")
        if diff.get("unannotated"):
            add("**有 %d 处数值变动没有说明。** 编译器不会提示这类改动，"
                "确认是有意更正还是重新生成时的漂移。" % diff["unannotated"])
            add("")

    uncertainty = result.get("uncertainty") or []
    if uncertainty:
        heading("本次没有验证的部分")
        add("")
        for item in uncertainty:
            add("- %s" % item["note"])
        add("")

    add("---")
    add("")
    add("完整机器可读结果见 `diagnostics.json`；复现步骤见 `reproduce.md`；")
    add("每个引用的推演编号见 `label_map.json`。")
    return "\n".join(out) + "\n"


def _entry(add, finding):
    add("### %s · %s" % (finding["code"], _where(finding)))
    add("")
    add(finding["message"])
    add("")
    if finding.get("snippet"):
        add("```latex")
        add(finding["snippet"])
        add("```")
        add("")
    add("- **为什么**：%s" % finding["root_cause"])
    add("- **怎么改**：%s" % finding["fix"])
    if finding.get("evidence"):
        add("- **依据**：%s" % finding["evidence"])
    add("")


def write(out_dir, result, diagnostics):
    path = os.path.join(out_dir, "diagnostics.md")
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(render(result, diagnostics))
    return "diagnostics.md"
