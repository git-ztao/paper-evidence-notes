# 输出契约

入口：`scripts/harness_entry.py --input <dir> --out <dir>`。
有效工程有六个核心报告，并另附实际存在的 `project-NNN/`、`changes.diff`、运行日志和收敛后的 PDF。无法分析输入时先返回可读的 `result.json`。

| 文件 | 给谁看 | 内容 |
|-|-|-|
| `result.json` | 评测器 / 下游程序 | 判定与索引 |
| `diagnostics.json` | 下游程序 | 全部 findings，按严重度排序 |
| `diagnostics.md` | 人 | 同一批 findings 的可读报告，错误在前、提示在后 |
| `label_map.json` | 人 | 每个 `\label` 推演出的实际编号 |
| `reproduce.md` | 人 | 复现清单（照着做就能重跑） |
| `reproduce.json` | 下游程序 | 同上的机读版 |
| `run-record.json` | 严格契约场景 | `result.json` 禁止额外字段时保留完整审计 |

---

## result.json

```jsonc
{
  "case_id": "latex-case",          // 来自 case.json 的 case_id/id，缺省为 latex-case
  "skill": {"name": "latex-build-checker", "version": "2.0.0"},
  "question": null,                  // case.json 里的 question/task 原样透传
  "status": "success|partial|error",
  "status_reason": ["..."],          // 人类可读，至少一条
  "inputs": {
    "main": "paper.tex",             // 明确指定、唯一新版或唯一主文件
    "tex_files": ["paper.tex"],
    "included": ["chapter1.tex"],    // 经 \input/\include 引入
    "bib": ["refs.bib"],
    "support": ["myclass.cls"],      // .cls/.sty/.bst
    "original": "paper_original.tex",// 识别到的原稿，没有则 null
    "revised": "paper_revised.tex"
  },
  "build": {
    "mode": "live|static",           // static = 没有引擎，未真编译
    "engine": "pdflatex",            // 有引擎才有值
    "engine_version": "pdfTeX 3.141592653-2.6-1.40.25",
    "converged": true,               // static 模式下为 null，不是 false
    "runs": 3,
    "planned_runs": 4,
    "round_plan": [{"step": 1, "tool": "latex", "why": "..."}],
    "would_add": ["..."],            // static 模式记录真编译才能补充的证据
    "pdf": "build-.../paper.pdf",   // 仅真实收敛且结构校验有效时出现
    "preview": "build-.../paper-preview.png",
    "pass_logs": ["build-.../pass-01-pdflatex.stdout.log"],
    "pdf_validation": {"valid": true},
    "visual_check": {"rendered": true, "human_reviewed": false},
    "budget_seconds": 600
  },
  "checks": {
    "errors": 0, "warns": 0, "notes": 3,
    "stats": {"braces": 104, "environments": 12, "math_regions": 1,
              "commands": 61, "packages": 7, "comments": 0, "verbatim": 0}
  },
  "refs": {
    "stats": {"labels": 7, "external_labels": 0, "refs": 4,
              "undefined_refs": 0, "cites": 2, "bib_entries": 3,
              "hardcoded": 0},
    "counters": {"chapter": 0, "section": 3, "figure": 1,
                 "table": 1, "equation": 1},
    "documentclass": "article"
  },
  "diff": null,                      // 没有改稿时为 null
  "findings": [ /* 见下 */ ],
  "artifacts": ["result.json", "..."],
  "project": {"main": "project-001/paper.tex", "root": "project-001", "inputs": [], "skipped": []},
  "sources": [{"path": "paper.tex", "sha256": "..."}],
  "change_log": [{"action": "staged_project", "path": "project-001/paper.tex"}],
  "output_contract": null,
  "repro": {
    "verified": false,               // 没有 .log 就是 false，不允许是 true
    "evidence": "static|log",
    "path": "reproduce.md",
    "missing": ["引擎与版本", "..."]
  },
  "uncertainty": [{"kind": "no_engine", "note": "..."}]
}
```

### findings 单条

```jsonc
{
  "code": "UNDERSCORE_IN_TEXT",
  "severity": "error|warn|note",
  "file": "paper.tex",
  "line": 118,                       // 能定位就必须给
  "col": 21,
  "snippet": "该行原文（截断到 90 字符）",
  "message": "文本模式下出现未转义的下划线 _",
  "root_cause": "TeX 把 _ 当作数学下标，报 Missing $ inserted；真正的错因是此处不在数学模式",
  "fix": "改成 \\_ ；若本意是下标，用 $x_{1}$ 包起来",
  "evidence": "该位置不属于任何 $...$、\\(...\\) 或 equation 环境"
}
```

约束（评测时可断言）：

1. `severity` 只能是三值之一；
2. `line` 为 `null` 当且仅当问题不在某一行（如"缺引擎""全文字段缺失"）；
3. `root_cause` 与 `message` 不同——前者是**为什么**，不是把后者换个说法；
4. `fix` 必须可执行，不能是"请检查"。

### status 的判定

| 条件 | status |
|-|-|
| 没有 `.tex`，或没有任何文件含 `\documentclass` | `error` |
| 存在 `severity == "error"` 的 finding | `partial` |
| 无引擎（`build.mode == "static"`） | `partial` |
| 真编译未收敛、PDF 没生成、独立 PDF 工具缺失或拒绝读取、契约字段未落实 | `partial` |
| 真编译收敛且无未完成项 | `success` |

注意：**无引擎一定是 `partial`**。这是有意的——静态检查做得再好，也没验证过产物。
`status_reason` 会写明是哪一种 `partial`。最终写盘前会再次按 `output_contract` 绑定字段；严格 `additionalProperties: false` 时只把允许字段写入 `result.json`，完整审计转存 `run-record.json`。契约降级同步更新状态与原因，终端摘要采用投影后的最终状态。

---

## diff

有原稿与改稿，或以 `--baseline` 对比原工程与工作稿时才有值：

```jsonc
{
  "original": "paper_original.tex",
  "revised": "paper_revised.tex",
  "value_changes": 2,        // 同一句里数值变了
  "value_removed": 0,        // 该句在改稿里消失
  "ref_changes": 1,
  "cite_changes": 0,
  "math_changes": 0,
  "section_changes": 1,
  "unannotated": 0,          // 数值变动中未注明原因的条数
  "numbers_compared": 12
}
```

原稿/改稿的识别：文件名含 `original|orig|before|old|初稿|原稿` 与
`revised|revision|fixed|new|draft|改|修订|修改|v2|v3`。
也可传 `--original` 和 `--revised`。存在多个独立主文件又无法确定最终稿时传 `--main`；修改时间不用于选择版本。

---

## label_map.json

```jsonc
{
  "counters": {"section": 3, "figure": 1, "table": 1, "equation": 1},
  "labels": [{"key": "fig:pipeline", "kind": "figure", "number": "1",
              "file": "paper.tex", "line": 41}],
  "refs":   [{"key": "fig:pipeline", "cmd": "ref", "line": 33}],
  "hardcoded": [{"kind": "figure", "prefix": "图", "number": "4",
                 "max": 1, "line": 14}]
}
```

`number` 是**推演值**：按字面 `\input/\include` 的出现位置展开全文，再依 `\chapter`/`\section`/`\caption`/编号公式环境计算，处理章节重置、附录字母和显式计数器。`\includeonly` 与 `\iffalse...\fi` 不参与未执行分支的展开。它用于核对交叉引用，不替代真实编译；动态宏包含记录为不确定性，不猜测目标。所有可定位标签保留原工程相对路径和行号。

---

## 退出码

| 码 | 含义 |
|-|-|
| 0 | `success` 或 `partial`（有结果可看） |
| 2 | 输入无法分析、入口不明确或 CLI 参数错误 |
