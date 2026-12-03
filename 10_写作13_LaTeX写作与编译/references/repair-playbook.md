# 修复手册：机器能改什么，人必须改什么

这份文档划一条线：**左边是可以证明的错，右边是需要作者意图的错**。跨过这条线的
自动修改不是帮忙，是把作者的观点换成工具的观点。

## 一条标准

能被自动改的条件同时满足三条：

1. **原本在 TeX 里非法**——不是"风格不好"，是会报错或产出错的东西；
2. **正确写法唯一**——不需要知道作者想说什么；
3. **改动可逆且可定位**——能给出 `文件:行:列` 与前后文本，人能一眼否掉。

只用两条就会误改，例如"表格列数不符"满足 1 和 3，但不满足 2：作者想删单元格还是加列格式，
工具无从判断。

## 三类置信度

| 层级 | 判据 | 默认行为 | 对应规则 |
|-|-|-|-|
| `safe` | 违反 1/2/3 全部三条 | 自动应用 | `UNDERSCORE_IN_TEXT`、`CARET_IN_TEXT`、`MISPLACED_ALIGN`、`UNDEFINED_COMMAND`（仅单字符之差）、`MISSING_PACKAGE`、`TITLE_NOT_PRINTED`、`HYPERREF_ORDER`、`REF_KIND_MISMATCH` |
| `review` | 结构对，样式需作者定 | `--include-review` 时应用 | `CITE_WITHOUT_BIBLIOGRAPHY`（补 `\bibliographystyle` + `\bibliography`）、`LEFT_RIGHT_UNBALANCED` |
| `manual` | 需要作者意图 | 永不改写 | `TABULAR_COL_MISMATCH`、`UNCLOSED_ENV`、`ENV_MISMATCH`、`UNBALANCED_BRACE`、`EXTRA_BRACE` |

`manual` 不是"以后会做"，是**设计上不做**。它仍然出现在 `repair_plan.json` 里，
带 `applied: false` 与 `skip_reason`，让人知道工具看见了这个错、并明确选择不动它。

## 每条规则的具体改法

### 文本模式的裸特殊字符（`safe`）

```diff
-We evaluate on COCO_val and report 53.1 AP with 30^ of extra speedup.
+We evaluate on COCO\_val and report 53.1 AP with 30\^{} of extra speedup.
```

`_` 与 `^` 在文本模式会被当成上下标，TeX 报 `Missing $ inserted` 并切进数学模式，
后续几十行跟着崩。转义是唯一解，所以可以改。

`^` 改成 `\^{}` 而不是 `\^`：`\^` 是重音符命令，后面直接跟空格或标点会吃掉它。

**不改**的情况：字符在数学模式里（`$x_1$` 合法）、已在 `verbatim` 里、已经是 `\_`。

### 命令单字符拼错（`safe`，有门槛）

```diff
-\texbf{Result}
+\textbf{Result}
```

只有"与已知命令恰好差一个字符"才升级为 `safe` 并自动改；差得多的只报 `note`。
一条命令可能同时接近两个真命令（`\cite` / `\citet`），此时不猜，留 `manual`。

### 命令所属宏包未加载（`safe`）

```diff
 \usepackage{amsmath}
 \usepackage{geometry}
+\usepackage{booktabs}
```

插入位置按**内容锚点**而不是行号决定：紧跟最后一个 `\usepackage` 行之后。
同一批修复里前面可能已经插过行，用行号会插错地方——这条在实现里踩过。

**不改**的情况：宏包名无法从 finding 里确定；宏包已加载（错因在别处）；`documentclass`
自带（如 `amsmath` 之于 `revtex`）。

### 有 `\title` 没有 `\maketitle`（`safe`）

```diff
 \begin{document}
+\maketitle
```

标题不在成品里是"编译通过但交得不可用"的典型。插入点锚在 `\begin{document}` 之后。

**不改**的情况：文档类自带标题机制（`\maketitle` 由模板内部调用）、或 `\title` 出现在
`\begin{document}` 之后（那是另一类错误）。

### `hyperref` 加载顺序（`safe`）

把 `hyperref` 整行**移动**到 `\begin{document}` 之前、其他宏包之后，内容不变。
这是少数"改动=移动"的规则，`changes.diff` 里会显示成一次删除加一次插入，`kind` 记为
`move_line`，`repair.md` 里写明"整行移到第 N 行之前（内容不变）"。

### `\eqref` 指向非公式（`safe`）

```diff
-see Eq.~\eqref{tab:main}
+see Eq.~\ref{tab:main}
```

`\eqref` 会强行加上括号并假定目标是公式。目标标签的实际类型由全文标签映射确定，
所以这条可以证明。**不改**的情况：标签未定义（那是 `UNDEFINED_REF`，另一条规则）。

### 补文献表（`review`）

```diff
 \end{document}
```
```diff
+\bibliographystyle{plain}
+\bibliography{refs}
```

只有"有 `\cite`、没有文献表命令、工程里恰好只有一个 `.bib`"时才提出。样式（plain /
unsrt / IEEEtran）是期刊要求，工具不替作者选，因此归 `review`，要 `--include-review`。

## 应用顺序为什么重要

同一文件的多条修复不能随便排：

1. **先改不增删行的**（字符替换、整行移动），按行号**从大到小**——这样每条 finding 记的
   1-based 行号在整个批次里始终指向原始内容；
2. **再插入行**，按锚点**从大到小**，且锚点按内容匹配。

反过来的话，先插入的行会把后面所有行号推后，字符替换就落到错的偏移上。
这个 bug 在本项目里真实出现过一次：`\maketitle` 被插到 `\begin{document}` 之前，
`COCO_val` 没被替换，8 个 error 只降到 6 个。

## 复检：没有复检的修复不算修复

`repaired/` 落盘后，同一套检查会在它上面**完整重跑一遍**（有引擎时连编译一起），
结果写进 `repair.verification`：

```jsonc
{"mode": "static", "clean": true, "errors": 0, "warns": 0, "notes": 1, "remaining": []}
```

`clean == true` 才能把 `verification.level` 提到 3；否则 `status` 仍是 `partial`，
`remaining` 列出还没解决的规则码。`--no-verify-repair` 只用于调试，产出的报告里
`verification` 为 `null`，此时不得声称修复有效。

## 人怎么审

1. 先看 `repair.md` 的"已应用的修复"表：每条都有规则码、位置、改动、依据；
2. 再看 `changes.diff`：hunk 行数与 `files_changed` 应对得上；
3. 要看细节就查 `repair_plan.json` 的 `evidence`——它带着 finding 的原文证据；
4. 不同意任何一条，直接丢弃整个 `repaired/` 重新用 `--no-repair` 跑，输入目录始终是原样；
5. 想保留改动但去掉某一类，用 `--repair-project` 换目录名重跑，不要手改 `repaired/`——
   下次运行会覆盖它。

## 明确不碰的东西

- **数值、单位、结论、图表内容**：改一个数字就是改结论，不是修语法。
- **断行、间距、字号**：属于版式偏好，`overfull` 的改法依赖具体对象。
- **`\cite` 键名、文献条目内容**：需要看清作者引的是哪一篇。
- **注释掉的代码**：不参与编译，改了也没有收益。
- **`.cls` / `.sty` / `.bst` 模板文件**：改模板等于改比赛规则，一律只读。
