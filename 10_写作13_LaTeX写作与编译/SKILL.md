---
name: latex-build-checker
description: 检查并修复 LaTeX 论文源码：在不装 TeX 的机器上也能定位会导致编译失败的结构问题（括号/环境/数学模式/表格列数/宏包缺失），解析交叉引用与文献，推演编译轮次，对比改稿的数值与引用变动，并生成可复现清单。当需要判断"这份 .tex 能不能编译、哪里错了、改稿改对没有、别人能否复现"时使用。
---

# LaTeX 写作与编译：编译得通、改得对、交得可用、复现得了

LaTeX 的报错方式是它最大的缺陷：`! Missing $ inserted` 出现在第 118 行，而真正的错误
可能在第 40 行漏了一个 `}`；`-halt-on-error` 只给你第一条错误，后面十九条全被吞掉；
而"图 3"这种手写编号错了，编译器**一个警告都不会给**。

所以本技能做三件编译器不做的事：**结构性错误的根因定位**、**编号与引用的静态解析**、
**改稿差异的语义比对**。

## 在评测环境里怎么跑（优先）

```bash
python /skills/weekly-skill/scripts/harness_entry.py --input /input --out /app/output
python /skills/weekly-skill/scripts/harness_entry.py --require abstract,keywords
```

流程：扫描 → 结构检查 → 引用解析 → 编译（有引擎则真编译，无引擎则推演）→
改稿对比（若同时给了原稿与改稿）→ 复现清单。

先读实际任务、`case.json`、`output_contract`、模板要求和现有源码；如提供 `environment/resources.yaml`，从其所在目录解析工具和资源。在 `/app/work` 中改稿：只改任务指定内容，用模板实际文档类，逐项检查公式、表格数值、引用和必填项，再用 `--input /app/work/工程 --case /input/case.json` 回跑。多个主文件且无明确改稿名时用 `--main`；主动对比可指定 `--original` 和 `--revised`。禁止从改稿时间或文件大小判定哪个版本是最终稿。

产物包含可编辑的 `project-NNN/`、保留真实路径和哈希的 `result.json`、诊断、静态引用映射、实际有改稿才生成的 `changes.diff`，以及真实通过且收敛后才正式列出的 PDF 和日志。复现报告记录实际命令和输入；更新后须据案例核对原字段、状态与所需产物。工作副本修复、复跑、保真核对由 Agent 执行，静态报告本身不等于修改完成。运行记录未证实的事项保留不确定性。详见 [构建验证与上游参考](references/build-verification.md)。

## 四个要求怎么落实

| 要求 | 脚本做什么 | 人做什么 |
|-|-|-|
| **编译得通** | 26 类结构检查，每条给出 file:line:col + 根因 + 改法；有引擎时解析 `.log` 的**全部**错误而非第一条 | 按 `fix` 改，别按报错行号猜 |
| **改得对** | 引用键与 `.bib` 一致性、编号推演（图/表/式实际会是几号）、手写编号核对、改稿数值变动清单 | 确认数值变动是否有意 |
| **交得可用** | 源码、模板和图件按相对目录交付；真编译的 PDF 随附；`label_map.json` 是静态推演 | 打开真实 PDF，逐项检查公式、浮动体和模板 |
| **复现得了** | 记录引擎版本、宏包清单、字体、命令、轮次、每个输入的 sha256 | 按 `reproduce.md` 逐步执行 |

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
- `reproduce.md` 仍然给出轮次推演与命令序列，但标注"未经真实编译验证"。

静态检查能覆盖的：括号/环境/数学模式不配对、表格列数不符、宏包未加载、命令拼错、
`&` 与 `_` 用错位置、引用不存在、文献缺字段、编号错位。这些**占了实际编译失败的绝大多数**。
静态检查覆盖不到的：宏包版本冲突、字体缺失、真正的排版溢出磅数。

## 输出的 `status` 怎么读

| status | 含义 |
|-|-|
| `success` | 无阻断错误、真实编译收敛、输出有效 PDF、契约字段已落实 |
| `partial` | 检出了问题，**或**没有引擎只能静态推演 —— 看 `status_reason` 区分 |
| `error` | 输入不是可分析的 LaTeX（没有 `.tex`、没有 `\documentclass`） |

## 明确不做的事

- 不猜编译结果：没有引擎就说没有，不写"编译通过"。
- 不把 `\input` 子文件当独立文档检查（它没有 `\documentclass`，那不是错误）。
- 不对"编号在范围内但指向错误对象"下判断——那需要作者意图，猜错的代价比不报高。
- 不开 `\write18`：`-no-shell-escape` 是默认值，`.tex` 是程序，编译别人的源码等于执行它。

## 文件清单

```
scripts/texscan.py       词法扫描：注释/数学/verbatim/环境状态，带行列号
scripts/known.py         命令词表：区分"拼错"与"宏包没加载"
scripts/texcheck.py      26 类结构检查
scripts/texrefs.py       引用解析 + 编号推演 + .bib 校验
scripts/texbuild.py      编译驱动（真编译/轮次推演）+ .log 解析
scripts/texdiff.py       改稿对比：数值/引用/公式/标题
scripts/texrep.py        复现清单
scripts/report.py        人读报告（diagnostics.md）
scripts/harness_entry.py 评测入口
examples/                最小示例：可编译稿、有错稿、改稿前后、分文件稿 + refs.bib
```

## 参考

- `references/error-atlas.md` — TeX 报错原文 → 根因 → 改法（查表用）
- `references/check-codes.md` — 26 个检查码的判据与改法
- `references/reproduce-guide.md` — 复现清单该记什么、为什么
- `references/output-contract.md` — `result.json` 字段说明
- `references/example.md` — 好/坏文档的对照（示例，非正式答案）
