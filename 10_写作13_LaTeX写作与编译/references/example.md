# 示例（示例数据，非正式答案）

以下是一份**虚构**的稿件与它的检查结果，用来展示输出长什么样、怎么读。
所有文件名、数值、结论均为示例，不代表任何真实论文。

---

## 输入

`sample.tex`（节选，行号即原文行号）：

```latex
1  \documentclass{article}
2  \usepackage{amsmath}
3  \usepackage{hyperref}
4  \usepackage{geometry}
5
6  \title{A Lightweight Detector}
7
8  \begin{document}
9  We evaluate on COCO_val and report 53.1 AP with a 30^ gain.
10 \begin{equation}\label{eq:loss}
11   L = \sum_i (y_i - \hat y_i)^2
12 \end{equation}
13 由式 (5) 可知，结果见图 4。
```

## 运行

```bash
python scripts/harness_entry.py --input ./sample --out ./out
```

## 输出（摘）

```jsonc
{
  "status": "partial",
  "status_reason": [
    "检出 6 处会导致编译失败或成品错误的问题",
    "未检测到 TeX 引擎，编译仅做静态推演（evidence=static）"
  ],
  "checks": {"errors": 6, "warns": 2, "notes": 1}
}
```

### findings（按严重度排序）

| 级别 | 码 | 行 | 说明 |
|-|-|-|-|
| error | `UNDERSCORE_IN_TEXT` | 9 | 文本模式下出现未转义的下划线 `_`（`COCO_val`） |
| error | `CARET_IN_TEXT` | 9 | 文本模式下出现未转义的 `^`（`30^`） |
| error | `TITLE_NOT_PRINTED` | 6 | 定义了 `\title` 但没有 `\maketitle` |
| error | `MISSING_PACKAGE` | 10 | 3 个命令（`\toprule`/`\midrule`/`\bottomrule`）需要 booktabs |
| error | `TABULAR_COL_MISMATCH` | 24 | 该行 4 列，列格式声明 3 列 |
| error | `CITE_WITHOUT_BIBLIOGRAPHY` | 29 | 有 `\cite` 但无文献表命令 |
| warn | `HYPERREF_ORDER` | 1 | hyperref 在 geometry 之前加载 |
| warn | `HARDCODED_REF_STALE` | 13 | 手写"图 4"，但全文只有 0 个图 |

单条完整形态：

```jsonc
{
  "code": "UNDERSCORE_IN_TEXT",
  "severity": "error",
  "file": "sample.tex",
  "line": 9,
  "col": 21,
  "snippet": "We evaluate on COCO_val and report 53.1 AP with a 30^ gain.",
  "message": "文本模式下出现未转义的下划线 _",
  "root_cause": "TeX 把 _ 当作数学下标，报 Missing $ inserted；真正的错因是此处不在数学模式",
  "fix": "改成 \\_（文件名、变量名常见）；若本意是下标，用 $x_{1}$ 包起来",
  "evidence": "该位置不属于任何 $...$、\\(...\\) 或 equation 环境"
}
```

### 改法

```diff
- \title{A Lightweight Detector}
+ \title{A Lightweight Detector}
+ \author{A. Author}
  \begin{document}
+ \maketitle

- We evaluate on COCO_val and report 53.1 AP with a 30^ gain.
+ We evaluate on COCO\_val and report 53.1\,AP with a 30\% speed-up.

- 由式 (5) 可知，结果见图 4。
+ 由式~\eqref{eq:loss} 可知，结果见图~\ref{fig:pipeline}。
```

改完再跑一次：

```
harness: partial case=sample mode=static errors=0 warns=0 labels=3
```

`errors` 归零，`warns` 归零，剩下的 `NO_TEX_ENGINE` / `UNCITED_BIB_ENTRY` 是 `note`。
`status` 仍是 `partial`，因为**没有真编译** —— 这是设计如此，见 `output-contract.md`。

---

## 第二个示例：改稿对比

### 原稿 `paper_original.tex`

```latex
\section{Results}\label{sec:res}
Our method reaches 53.1 AP at 11.4 ms, a 3.7 point gain.
The gain is concentrated in small objects, as Table~\ref{tab:a} shows.
```

### 改稿 `paper_revised.tex`

```latex
\section{Experimental Results}\label{sec:res}
Our method reaches 53.4 AP at 11.4 ms, a 3.7 point gain. % 修正：取三次运行中位数
The gain is concentrated in small objects, as Table~\ref{tab:b} shows.
```

### 输出

| 级别 | 码 | 行 | 说明 |
|-|-|-|-|
| warn | `SECTION_RENAMED` | 7 | 小节标题由 Results 改为 Experimental Results |
| warn | `REF_RETARGETED` | 9 | `\ref{tab:a}` 改为 `\ref{tab:b}` |
| note | `VALUE_CHANGED` | 8 | 数值由 53.1 变为 53.4（**附近有注释说明**） |

`VALUE_CHANGED` 是 `note` 而不是 `warn`，因为改稿里写了 `% 修正：取三次运行中位数`。
把注释删掉，同一条会变成 `warn`，`diff.unannotated` 变成 1。

**为什么值得单独做这件事**：编译器对"53.1 改成 53.4"一个字都不会说。
如果这是重新生成表格时的意外漂移，摘要、结论、图注里的数字就全对不上了。

### 一个反例（本技能不报）

改稿把 53.1 改成 53.4，但**表格里仍是 53.1**。这种情况本技能只报两次变动，
不会报"正文与表格不一致"——因为判断哪一处是权威值需要作者意图。
这条写进了 `uncertainty`，不写在 `findings` 里。

---

## 第三个示例：没有意义的输入

```bash
$ python scripts/harness_entry.py --input ./empty --out ./out
no .tex found under /path/to/empty
$ echo $?
2
```

`result.json` 里 `status: "error"`，`status_reason` 是"输入目录中没有 .tex 文件"。
**不会**退化成"检查通过"——空输入不是干净的输入。
