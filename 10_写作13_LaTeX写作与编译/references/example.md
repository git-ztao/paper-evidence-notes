# 示例（示例数据，非正式答案）

包内 `examples/` 下五组稿件都是**虚构**的，用来展示输出长什么样、怎么读。
下面的每段输出都是对该目录实跑的结果，可以逐条复现。

```
examples/ok/        paper_ok.tex + refs.bib                  一份干净稿
examples/bad/       paper_bad.tex                            一份有多处真错的稿
examples/fixable/   paper_fixable.tex                        错都能被规则证明的稿
examples/revision/  paper_original.tex, paper_revised.tex    改稿前后
examples/split/     main.tex + chapter1.tex + chapter2.tex   分文件稿
```

---

## 一、有错的稿：`examples/bad`

```bash
python scripts/harness_entry.py --input examples/bad --out out
```

```
harness: partial case=latex-case mode=static errors=8 warns=3 labels=2
```

`result.json` 摘要：

```jsonc
{
  "status": "partial",
  "status_reason": [
    "检出 8 处会导致编译失败或成品错误的问题",
    "未检测到 TeX 引擎，编译仅做静态推演（evidence=static）"
  ],
  "checks": {"errors": 8, "warns": 3, "notes": 2}
}
```

### findings（按严重度排序，原文照抄）

| 级别 | 码 | 行 | 说明 |
|-|-|-|-|
| error | `TITLE_NOT_PRINTED` | 6 | 定义了 `\title` 但没有调用 `\maketitle` |
| error | `CARET_IN_TEXT` | 10 | 文本模式下出现未转义的 `^` |
| error | `UNDERSCORE_IN_TEXT` | 10 | 文本模式下出现未转义的 `_` |
| error | `MISSING_PACKAGE` | 20 | 3 个命令（`\toprule`、`\midrule`、`\bottomrule`）属于宏包 booktabs，导言区没有加载它 |
| error | `TABULAR_COL_MISMATCH` | 24 | 该行列数为 4，与列格式声明的 3 列不符 |
| error | `CITE_WITHOUT_BIBLIOGRAPHY` | 29 | 有 1 处 `\cite`，但没有任何参考文献列表命令 |
| error | `UNDEFINED_REF` | 29 | `\ref{fig:missing}` 没有对应的 `\label` |
| error | `DUPLICATE_LABEL` | 30 | 标签 `tab:r` 重复定义（第 18 行已定义） |
| warn | `HYPERREF_ORDER` | 1 | hyperref 在 geometry 之前加载 |
| warn | `HARDCODED_REF_STALE` | 14 | 正文手写"式 5"，但全文只有 1 个公式 |
| warn | `HARDCODED_REF_STALE` | 14 | 正文手写"图 4"，但全文没有任何图 |
| note | `NO_TEX_ENGINE` | — | 本机未检测到 TeX 发行版，本次为源码级静态检查 |
| note | `UNUSED_LABEL` | 11 | 1 个标签定义了但正文没有引用：`eq:a` |

单条完整形态（`diagnostics.json` 里每条都是这个结构）：

```jsonc
{
  "code": "UNDERSCORE_IN_TEXT",
  "severity": "error",
  "file": "paper_bad.tex",
  "line": 10,
  "col": 21,
  "snippet": "We evaluate on COCO_val and report 53.1 AP with a 30^ gain.",
  "message": "文本模式下出现未转义的下划线 _",
  "root_cause": "TeX 把 _ 当作数学下标，报 Missing $ inserted；真正的错因是此处不在数学模式",
  "fix": "改成 \\_（文件名、变量名常见）；若本意是下标，用 $x_{1}$ 包起来",
  "evidence": "该位置不属于任何 $...$、\\(...\\) 或 equation 环境"
}
```

注意 `MISSING_PACKAGE` 把三个命令压成**一条**：同一个宏包缺一次说一次就够，
刷三遍只会让人以为有三处错。`HARDCODED_REF_STALE` 则按对象拆开——"式 5" 与
"图 4" 是两件独立的事，改法不同。

### 人读报告

`out/diagnostics.md` 按"错误 → 警告 → 提示"分节，每条给「为什么 / 怎么改 / 依据」：

```markdown
## 一、8 处错误：会让编译失败或成品出错

先修这一节。修完后重跑，很多后面的条目会自己消失——
它们的根因是这里的某一条。

### TITLE_NOT_PRINTED · `paper_bad.tex:6:1`

定义了 \title 但没有调用 \maketitle

- **为什么**：标题不会出现在成品里，模板必填项形同缺失
- **怎么改**：在 \begin{document} 之后补 \maketitle
- **依据**：全文只有 title 没有 maketitle
```

---

## 二、可修复的稿：`examples/fixable`

```bash
python scripts/harness_entry.py --input examples/fixable --out out --static-only
```

```
harness: success case=latex-case mode=static errors=4 warns=1 labels=0
```

输入检出 4 个 error，全部落在"可以证明"的一侧，于是被修好并复检：

```jsonc
"repair": {
  "planned": 5, "applied": 5, "skipped": 0, "files_changed": 1,
  "rules_applied": ["CARET_IN_TEXT", "HYPERREF_ORDER", "MISSING_PACKAGE",
                    "TITLE_NOT_PRINTED", "UNDERSCORE_IN_TEXT"],
  "confidence": {"safe": 5, "review": 0, "manual": 0},
  "verification": {"mode": "static", "clean": true, "errors": 0, "warns": 0,
                   "notes": 1, "remaining": []}
}
```

`status_reason` 三句话把话说全：

```
交付修复工程 repaired/：应用 5 处确定性修复，复检 0 error / 0 warn
输入原有 4 处 error，均已在交付工程中消除
本机无 TeX 引擎，未产出 PDF；该限制记在 uncertainty，不代表源码仍有问题
```

`changes.diff` 逐行可核：

```diff
 \usepackage{amsmath}
-\usepackage{hyperref}
 \usepackage{geometry}
+\usepackage{booktabs}
+\usepackage{hyperref}
 \begin{document}
+\maketitle
-We evaluate on COCO_val and report 53.1 AP with 30^ of extra speedup.
+We evaluate on COCO\_val and report 53.1 AP with 30\^{} of extra speedup.
```

四个细节值得看：

1. `booktabs` 插在 `geometry` 之后而不是导言区末尾——锚点跟的是最后一个 `\usepackage`；
2. `hyperref` 是"移动"不是"重写"，内容一个字符没变；
3. `\maketitle` 落在 `\begin{document}` 之后，而不是被前面的插入挤到之前；
4. 数值 53.1、11.4、句子本身一个字没动——工具不碰结论。

对照 `examples/bad`：同一批规则在那里只能修掉 8 个 error 中的 4 个，剩下的是
`TABULAR_COL_MISMATCH`（列数不符）和缺失的 `\label`，都属于"需要作者意图"，只报告不改。

---

## 三、干净的稿：`examples/ok`

```bash
python scripts/harness_entry.py --input examples/ok --out out
```

```
harness: partial case=latex-case mode=static errors=0 warns=0 labels=7
```

`status` 仍是 `partial`，但原因只有一个：**没有真编译**。三条 `note` 分别是
`NO_TEX_ENGINE`、`UNCITED_BIB_ENTRY`（`.bib` 里 `uncited2020` 没被引用）、
`UNUSED_LABEL`（3 个标签没被引用）。它们不断言"稿子有问题"，只陈述事实。

0 error 不等于"编译一定过"，这一点写进 `uncertainty`，见 `output-contract.md`。

---

## 四、改稿对比：`examples/revision`

```bash
python scripts/harness_entry.py --input examples/revision --out out
```

```
harness: partial case=latex-case mode=static errors=0 warns=2 labels=2
```

`diff` 字段：

```jsonc
{"value_changes": 2, "value_removed": 0, "ref_changes": 1, "cite_changes": 0,
 "math_changes": 0, "section_changes": 1, "unannotated": 0, "numbers_compared": 7,
 "original": "paper_original.tex", "revised": "paper_revised.tex"}
```

| 级别 | 码 | 行 | 说明 |
|-|-|-|-|
| warn | `SECTION_RENAMED` | 7 | 小节标题由 Results 改为 Experimental Results |
| warn | `REF_RETARGETED` | 9 | 交叉引用由 `\ref{tab:a}` 改为 `\ref{tab:b}` |
| note | `VALUE_CHANGED` | 8 | 同一句里的数值由 53.1 变为 53.4（附近有注释说明） |
| note | `VALUE_CHANGED` | 12 | 同一句里的数值由 53.1 变为 53.4（附近有注释说明） |

改稿里写了 `% 修正：取三次运行中位数`，所以 `VALUE_CHANGED` 是 `note` 而不是
`warn`，`diff.unannotated` = 0。把那条注释删掉，同一条会变成 `warn`，
`unannotated` 变成 2。

**为什么值得单独做这件事**：编译器对"53.1 改成 53.4"一个字都不会说。
如果这是重新生成表格时的意外漂移，摘要、结论、图注里的数字就全对不上了。

### 一个反例（本技能不报）

改稿把正文的 53.1 改成 53.4，但**表格里仍是 53.1**。这种情况只报两次数值变动，
不报"正文与表格不一致"——判断哪一处是权威值需要作者意图。这条写进
`uncertainty`，不写进 `findings`。

---

## 五、分文件稿：`examples/split`

```bash
python scripts/harness_entry.py --input examples/split --out out
```

```
harness: partial case=latex-case mode=static errors=3 warns=0 labels=4
```

主文件 `main.tex` 用 `\input{chapter1}` 与 `\input{chapter2.tex}` 各引一个子文件
——一个带 `.tex`、一个不带，两种写法都得认。子文件没有 `\documentclass`，
**不会**被当成独立文档报错；它们的问题归到各自文件的行号上。

3 条错误包括 `chapter1.tex` 的 `UNDERSCORE_IN_TEXT`，以及 `chapter2.tex` 的
`TABULAR_COL_MISMATCH`、`UNDEFINED_REF`。子文件标签按实际输入顺序参与全文编号，
所以 `sec:two` 推演为第 2 节、`eq:one` 为公式 1、`tab:two` 为表 1。若把子文件单独作为完整工程输入，才会因没有 `\documentclass` 而无法确定主文件。

---

## 六、没有意义的输入

```bash
$ python scripts/harness_entry.py --input ./empty --out ./out
no .tex found under /path/to/empty
$ echo $?
2
```

`result.json` 里 `status: "error"`，`status_reason` 是"输入目录中没有 .tex 文件"。
**不会**退化成"检查通过"——空输入不是干净的输入。
