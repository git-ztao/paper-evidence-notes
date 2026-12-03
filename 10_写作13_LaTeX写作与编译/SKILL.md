---
name: latex-build-checker
description: 创建、迁移、检查并修复 LaTeX 论文工程。适用于按模板生成可编辑 .tex、处理公式/表格/图件/引用、定位多文件编译错误、自动修复可证明的语法错误并复检、核对改稿数值与编号、执行多轮真实编译并留存 PDF/日志/复现证据；无 TeX 时进行诚实的静态检查。普通 Markdown 学术写作且不涉及 LaTeX 工程时不使用。
---

# LaTeX 写作与编译：编译得通、改得对、交得可用、复现得了

LaTeX 的报错方式是它最大的缺陷：`! Missing $ inserted` 出现在第 118 行，而真正的错误
可能在第 40 行漏了一个 `}`；`-halt-on-error` 只给你第一条错误，后面十九条全被吞掉；
而"图 3"这种手写编号错了，编译器**一个警告都不会给**。

所以本技能做四件编译器不做的事：**结构性错误的根因定位**、**编号与引用的静态解析**、
**可证明错误的确定性修复**、**改稿差异的语义比对**。

## 在评测环境里怎么跑（优先）

```bash
# 原始工程预检；不要先把预检输出盖到最终 /app/output
python /skills/weekly-skill/scripts/harness_entry.py --input /input --out /app/work/precheck --static-only

# Agent 在 /app/work/project 修稿后，记录相对 /input 原工程的真实改动并复跑
python /skills/weekly-skill/scripts/harness_entry.py \
  --input /app/work/project --baseline /input --case /input/case.json \
  --main main.tex --require abstract,keywords --out /app/output
```

先读 `/input/task.md`、实际任务、`case.json`、`output_contract`、模板说明和现有源码；如提供 `environment/resources.yaml`，从其所在目录解析工具和资源。自然语言要求由 Agent 映射为 `--main`、`--require`、引擎及契约值，脚本不以关键词猜测修改意图。只改任务指定内容，保留官方 `.cls/.sty/.bst`，用模板实际文档类逐项核对公式、表格数值、图件、引用和必填项。若原工程位于 `/input` 子目录，`--baseline` 必须指向该子目录，避免把其他案例材料记作删除。多个主文件时按任务或构建配置指定 `--main`，不得按修改时间或文件大小选择版本。

执行顺序为：原始预检 → 工作副本最小编辑 → `--baseline` 对比 → 全文结构与资源检查 → 确定性修复与复检 → 多轮编译 → PDF/日志/版式核验。每批实质修改后重建；同一根因三次修复仍无进展时停止重复尝试，记录阻塞与所需信息。真实编译总引擎/后端预算默认 600 秒，可用 `--build-budget` 调整，给 Agent 与输出保留时间。

产物包含原样可编辑的 `project-NNN/`、修复后的 `repaired/`、保留路径和哈希的 `result.json`、诊断、全文引用映射、逐条可审的 `repair_plan.json` 与 `repair.md`、实际对比生成的 `changes.diff`，以及通过结构校验、独立 PDF 工具核验且收敛后才列出的 PDF、逐轮日志和可用时的首页 PNG。`change_log` 只把哈希真实不同的改动记为修改（`staged_project` / `repair_applied` / `modified`），复制工程不冒充修稿。复现报告记录实际命令、输入、版本和缺失证据。详见 [构建验证与上游参考](references/build-verification.md)。

## 路径与预算纪律（评测环境）

正式评测给的是一个 Agent 加 900 秒、64 次模型请求，三个固定案例各跑一遍：

```bash
# ① 先预检，产物落 /app/work，不要盖到 /app/output
python /skills/weekly-skill/scripts/harness_entry.py \
  --input /input --out /app/work/precheck --static-only

# ② 只有最后一次正式产物写 /app/output，并带上 case.json 的契约字段
python /skills/weekly-skill/scripts/harness_entry.py \
  --input /input --out /app/output --case /input/case.json --static-only
```

三条不要：

- 不要反复重跑到超时：静态模式一次约 0.5 秒，加了引擎也只需 1–4 轮；
  同一根因三次没进展就停下来，把阻塞写进 `uncertainty`。
- 不要手工改 `/app/output/project-NNN/`：它是未改动证据，改了就过不了哈希复核。
  要改稿就改 `/app/work/` 下的工作副本，再用 `--baseline /input` 记录真实改动。
- 不要把 PDF、截图或片段当交付物：交付物是 `result.json` + `repaired/`（或
  `project-NNN/`）里的可编辑 `.tex`，PDF 只是产物证明。

`result.json` 必须保留 `case_id` 与 `case.json` 里 `output_contract` 要求的全部字段；
契约严格时其余审计信息自动转存 `run-record.json`，不需要人手动搬。

## 四个要求怎么落实

| 要求 | 脚本做什么 | 人做什么 |
|-|-|-|
| **编译得通** | 结构、资源与模板检查，定位到相对路径 file:line:col；真实构建解析日志中每次错误而非第一条；可证明的语法错误直接修好并复检 | 按根因修，不把报错行等同于犯错行 |
| **改得对** | 引用键与 `.bib` 一致性、编号推演（图/表/式实际会是几号）、手写编号核对、改稿数值变动清单 | 确认数值变动是否有意 |
| **交得可用** | 源码、模板和图件按相对目录交付；`repaired/` 可直接编译；真编译的 PDF 随附；`label_map.json` 是静态推演 | 打开真实 PDF，逐项检查公式、浮动体和模板 |
| **修得动** | 可证明的语法错误自动改在 `repaired/`，逐条给依据，改完复检（`examples/fixable`：4 error → 0） | 审 `changes.diff`，不同意就整份丢弃 |
| **复现得了** | 记录引擎版本、宏包清单、字体、命令、轮次、每个输入的 sha256 | 按 `reproduce.md` 逐步执行 |

## 修复：只改能被证明的错

默认开启。改写发生在输出目录的 `repaired/`，**输入工程一个字节都不动**（自带哈希复核）。

三个置信度层级，只有最低一层是自动的：

| 层级 | 含义 | 默认行为 |
|-|-|-|
| `safe` | 规则能证明原文在 TeX 里非法，改法是唯一解：文本模式 `_`/`^`/`&` 未转义、命令拼错且只差一个字符、`\toprule` 等命令所属宏包未加载、有 `\title` 无 `\maketitle`、`hyperref` 加载顺序、`\eqref` 指向非公式 | **自动应用** |
| `review` | 缺文献表这类补全，结构正确但样式需作者定 | 仅 `--include-review` 时应用 |
| `manual` | 列数与 `&` 数量不符、环境/括号不配对、断行位置 | **从不改写**，只在 `repair_plan.json` 报告 `skip_reason` |

改完立刻用同一套检查在 `repaired/` 上重跑一遍，把复检得到的 error/warn 原样写进
`repair.verification`。**没有复检的修复不算修复**：`--no-verify-repair` 只是给调试用。

```bash
python scripts/harness_entry.py --input ./paper --out ./out          # 检查 + 默认修复 + 复检
python scripts/harness_entry.py --input ./paper --out ./out --no-repair        # 只诊断
python scripts/harness_entry.py --input ./paper --out ./out --include-review   # 连文献表一起补
```

数值、符号、结论、表格内容、图件永不改写——那是作者的事，猜错的代价比不修更高。
详见 [修复手册](references/repair-playbook.md)。

## 三种工作模式

```bash
# 1. 只检查（最常用）
python scripts/harness_entry.py --input ./paper --out ./out

# 2. 检查 + 真编译（本机有 TeX 时）
python scripts/harness_entry.py --input ./paper --out ./out --engine xelatex

# 3. 改稿对比（目录里同时有原稿和改稿）
#    文件名含 original/原稿/初稿 与 revised/修订/改 即自动识别
python scripts/harness_entry.py --input ./revision --out ./out
```

分步调用：

```bash
python scripts/texscan.py  paper.tex          # 只做词法扫描，看状态
python scripts/texcheck.py paper.tex          # 结构检查，打印根因
```

## 关于"没有 TeX 引擎"

本技能**不会假装编译过**。没检测到引擎时：

- `build.mode = "static"`，`repro.verified = false`；
- `uncertainty` 里明确写出缺什么（宏包版本、字体、产物哈希、收敛证据）；
- `reproduce.md` 仍然给出轮次推演与命令序列，但标注"未经真实编译验证"；
- 若静态检查已把问题修到 0 error，`status` 仍可给 `success`，但 `verification.level = 3`
  会在理由里写明"无引擎、未产出 PDF，该限制记在 uncertainty"。

静态检查能覆盖的：括号/环境/数学模式不配对、表格列数不符、宏包未加载、命令拼错、
`&` 与 `_` 用错位置、引用不存在、文献缺字段、编号错位。静态检查不证明实际编译通过；宏包版本冲突、字体缺失和真实排版溢出只能由实际工具链确认。

## 输出的 `status` 怎么读

`status` 由 `verification.level` 决定，level 说明"到底证明了什么"，不是"做了多少事"：

| level | 标签 | 依据 | status |
|-|-|-|-|
| 4 | `compiled` | 引擎真实编译收敛，PDF 通过结构有效性检查 | `success` |
| 3 | `repaired-and-rechecked` | 交付 `repaired/`，同一套检查复检 0 error | `success` |
| 2 | `static-clean` | 静态检查无阻断问题，但没有任何产物 | `partial`（`--allow-static-success` 或 `case.json: allow_static_success` 可升为 `success`） |
| 1 | `problems-remain` | 仍有会阻断编译或污染成品的问题 | `partial` |
| — | — | 输入不是可分析的 LaTeX（无 `.tex`、无 `\documentclass`） | `error` |

`output_contract` 在最终写盘前递归绑定和校验。`additionalProperties: false` 时，`result.json` 只含允许字段，完整来源、不确定性和变更审计另存 `run-record.json`；未满足字段会把状态降为 `partial` 并同步写入原因。输出目录不得位于输入工程或 `--baseline` 内。

## 明确不做的事

- 不猜编译结果：没有引擎就说没有，不写"编译通过"。
- 不猜作者意图：列数不符、环境不配对只报告不代改；数值与结论永不重写。
- 不把 `\input` 子文件当独立文档检查（它没有 `\documentclass`，那不是错误）。
- 不对"编号在范围内但指向错误对象"下判断——猜错的代价比不报高。
- 不开 `\write18`：`-no-shell-escape` 是默认值，`.tex` 是程序，编译别人的源码等于执行它。

## 文件清单

```
scripts/texscan.py       词法扫描：注释/数学/verbatim/环境状态，带行列号
scripts/known.py         命令词表：区分"拼错"与"宏包没加载"
scripts/texcheck.py      26 类结构检查
scripts/texrefs.py       引用解析 + 编号推演 + .bib 校验
scripts/texbuild.py      编译驱动（真编译/轮次推演）+ .log 解析
scripts/texdiff.py       改稿对比：数值/引用/公式/标题
scripts/repair.py        确定性修复：置信度分级、两阶段应用、unified diff
scripts/texrep.py        复现清单
scripts/report.py        人读报告（diagnostics.md）
scripts/harness_entry.py 评测入口（扫描→检查→修复→复检→编译→对比→清单）
scripts/selftest.py      54 项离线回归、故障注入与 Harbor 包体预检
examples/                最小示例：可编译稿、有错稿、可修复稿、改稿前后、分文件稿 + refs.bib
```

## 参考

- `references/error-atlas.md` — TeX 报错原文 → 根因 → 改法（查表用）
- `references/check-codes.md` — 结构、资源、引用与编译检查码的判据、改法与修复层级
- `references/repair-playbook.md` — 哪些错可以机器改、怎么审、怎么否决
- `references/benchmark.md` — 加不加修复的实测对照（可复跑）
- `references/reproduce-guide.md` — 复现清单该记什么、为什么
- `references/output-contract.md` — `result.json` 字段说明
- `references/example.md` — 好/坏文档的对照（示例，非正式答案）
