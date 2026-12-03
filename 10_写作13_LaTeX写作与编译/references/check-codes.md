# 检查码

`error` = 编译会失败或成品一定错；`warn` = 能编译但成品可能错或脆弱；
`note` = 值得知道，但需要作者判断。

每条 finding 的形状固定：`file` `line` `col` `snippet` `message` `root_cause`
`fix` `evidence`。`root_cause` 是**为什么**，`fix` 是**改哪里**，两者都不许写"请检查"。

哪些码会被自动修好、哪些只报告，见文末[修复层级总表](#九修复层级总表)与
[修复手册](repair-playbook.md)。

---

## 一、状态类（来自词法扫描）

| 码 | 级别 | 判据 | 改法 |
|-|-|-|-|
| `UNCLOSED_MATH` | error | 数学区间到文件末尾未闭合 | 补 `$` / `$$` / `\)` / `\]` |
| `NESTED_MATH` | error | 数学区间内又出现开区间 | 美元符号用 `\$`，切回文本用 `\text{}` |
| `STRAY_MATH_CLOSE` | error | 无对应开区间的关闭符 | 删掉，或检查开区间是否被注释吃掉 |
| `UNCLOSED_ENV` | error | `\begin{x}` 到文件末尾没有 `\end{x}` | 补 `\end{x}` |
| `ENV_MISMATCH` | error | `\end{a}` 关的是 `\begin{b}` | 把名字改成一致，或在中间补 `\end{b}` |
| `UNCLOSED_VERBATIM` | error | verbatim 类环境未闭合 | 补 `\end{...}` |
| `UNCLOSED_VERB` | error | `\verb` 分隔符没配对 | 补结束分隔符 |
| `VERB_BAD_DELIM` | error | `\verb` 后紧跟字母 | 换非字母分隔符，如 `\verb\|...\|` |
| `UNBALANCED_BRACE` | error | `{` 未闭合 | 在对应位置补 `}` |
| `EXTRA_BRACE` | error | 多余的 `}` | 删除，或补上缺失的 `{` |

**为什么要单独一类**：这九种错误会让 TeX 进入"跑飞"状态，后续几十条报错都是它们的后果。
本技能在 `findings` 里把它们排在前面，就是为了让你先修这一层。

---

## 二、符号位置类

| 码 | 级别 | 判据 | 改法 |
|-|-|-|-|
| `UNDERSCORE_IN_TEXT` | error | 文本模式下的裸 `_` | `\_`（文件名/变量名），或包进 `$...$` |
| `CARET_IN_TEXT` | error | 文本模式下的裸 `^` | `\^{}`，或包进 `$...$` |
| `MISPLACED_ALIGN` | error | `&` 出现在对齐环境之外 | `\&`，或确认外层有 `tabular`/`align` |
| `LEFT_RIGHT_UNBALANCED` | error | 同一数学区间内 `\left` 与 `\right` 数量不等 | 配对补齐，或用 `\left.` / `\right.` |
| `TEXT_CMD_OUTSIDE_MATH` | error | `\text{}` 用在文本模式 | 直接用普通文字，或 `\emph{}` |

**判据的关键**：不是"这行有没有 `_`"，而是"这个 `_` 在不在数学模式里"。
所以 `$a_b$`、`\verb|a_b|`、verbatim 里的 `&` 都不报，`COCO_val` 必报。
这一条决定了整个技能可不可用。

---

## 三、表格类

| 码 | 级别 | 判据 | 改法 |
|-|-|-|-|
| `TABULAR_COL_MISMATCH` | error | 某行 `&` 数 + 1 + `\multicolumn` 增量 ≠ 列格式列数 | 补/删 `&`，或改 `\multicolumn{n}` 的 n |
| `TABULAR_NO_COLSPEC` | error | `\begin{tabular}` 后没有 `{...}` | 补列格式，如 `{lcr}` |

列格式的解析支持 `lcrX`、`p{..}` `m{..}` `b{..}`、`*{n}{..}` 展开、
`@{..}` `!{..}` `>{..}` `<{..}` 计 0 列。规则行（`\hline` `\toprule` `\midrule`
`\bottomrule` `\cmidrule{..}`）不计入。

---

## 四、导言区类

| 码 | 级别 | 判据 | 改法 |
|-|-|-|-|
| `MISSING_DOCUMENTCLASS` | error | 全文无 `\documentclass` | 加一行 |
| `MISSING_BEGIN_DOCUMENT` | error | 无 `\begin{document}` | 补上 |
| `PACKAGE_AFTER_BEGIN_DOCUMENT` | error | `\usepackage` 在正文里 | 移到导言区 |
| `OPTION_CLASH` | error | 同一宏包两次加载且选项不同 | 合并成一处 |
| `HYPERREF_ORDER` | warn | `hyperref` 先于 geometry/longtable/caption 等加载 | 把 hyperref 挪到最后 |
| `TITLE_NOT_PRINTED` | error | 有 `\title` 无 `\maketitle` | 补 `\maketitle` |
| `MAKETITLE_WITHOUT_TITLE` | error | 有 `\maketitle` 无 `\title` | 补 `\title{}` |
| `REQUIRED_FIELD_MISSING` | error | `--require` 指定的模板字段缺失 | 按提示补 |
| `CITE_WITHOUT_BIBLIOGRAPHY` | error | 有 `\cite` 无文献表命令 | 补 `\bibliography{}` 或 `\printbibliography` |
| `BIBLIOGRAPHY_WITHOUT_CITE` | warn | 有文献表无 `\cite` | 确认是否需要 `\nocite{*}` |

`--require` 支持 `abstract`（检查 `abstract` 环境）、`keywords`（检查 `\keywords{}`、
`keywords` 环境，或 `关键词：` 这类行）、以及任意命令名（检查该命令是否出现）。

---

## 五、命令类

| 码 | 级别 | 判据 | 改法 |
|-|-|-|-|
| `MISSING_PACKAGE` | error | 用了只在某宏包中存在的命令，且未加载 | `\usepackage{该宏包}` |
| `UNDEFINED_COMMAND` | error | 命令不在词表，且与已知命令差一个字符 | 改成候选名 |
| `UNKNOWN_COMMAND` | note | 命令不在词表，也不像拼错 | 可能是自定义 `.sty`；编译报错再查 |

`MISSING_PACKAGE` **按宏包聚合**：三个 booktabs 规则命令只报一条，
因为它们是同一个错误。`UNDEFINED_COMMAND` 的判据是编辑距离为 1 且长度 ≥4，
这条线上误报率极低——`\texbf` 会报，`\myvec` 不会。

---

## 六、引用与编号类

| 码 | 级别 | 判据 | 改法 |
|-|-|-|-|
| `UNDEFINED_REF` | error | `\ref{k}` 找不到 `\label{k}` | 查拼写/是否存在/是否在 `\caption` 之后 |
| `DUPLICATE_LABEL` | error | 同一键定义两次 | 改成唯一键名 |
| `REF_KIND_MISMATCH` | warn | `\eqref` 指向的不是公式 | 换 `\ref`，或把 `\label` 移进公式 |
| `UNUSED_LABEL` | note | 定义了但没人引用（聚合为一条） | 确认是否漏引 |
| `HARDCODED_REF_STALE` | warn | 手写"图 7"但全文只有 5 个图 | 改用 `\ref` |
| `UNDEFINED_CITE` | error | `\cite{k}` 的 k 不在 `.bib` | 核对键名（区分大小写） |
| `BIB_MISSING_FIELD` | warn | 条目缺该类型的必填字段 | 补齐 |
| `UNCITED_BIB_ENTRY` | note | `.bib` 有但正文未引用 | 补 `\cite`，或删除条目 |
| `BIB_DUPLICATE_KEY` | warn | `.bib` 里键重复 | 改名 |
| `BIB_EMPTY_ENTRY` | warn | 条目解析不出字段 | 检查括号是否配对 |
| `BIB_NO_ENTRIES` | warn | `.bib` 非空但一条都没解析出来 | 检查 `@type{key,` 格式 |
| `BIB_UNCLOSED_ENTRY` | warn | 条目外层括号未闭合 | 补齐条目括号并重跑文献后端 |

**`HARDCODED_REF_STALE` 是本技能最独特的一条**：编号由计数器推演，
所以"图 7 但只有 5 个图"是**可证伪**的；而"图 3 存在但指向错对象"不可证伪，
因此不报——只在 `uncertainty` 里说明有几处手写编号无法核对。

---

## 七、编译类（有引擎时）

| 码 | 级别 | 来源 | 说明 |
|-|-|-|-|
| `ASSET_NOT_FOUND` | error | 图片、页面或代码资源按相对路径与常见扩展名均不存在 | 补齐真实资源或修正路径，不虚构替代件 |
| `ASSET_UNRESOLVED` | warn | 资源路径含宏或参数 | 结合真实日志和 `.fls` 核对 |
| `INPUT_NOT_FOUND` | error | 实际执行路径上的 `\input/\include` 字面目标不存在 | 恢复文件或修正路径 |
| `INPUT_UNRESOLVED` | warn | 动态包含或超出展开上限 | 用真实日志与 `.fls` 补充目标、引用和编号证据 |
| `COMPILE_ERROR` | error | `.log` 中每次 `!` 或 `file:line:` | 保留每次发生及路径，不按相同消息吞并 |
| `COMPILE_WARNING` | warn | `.log` 中的 `Warning:` | 附带根因表映射 |
| `OVERFULL_BOX` | warn | `.log` 中 `Overfull/Underfull` | 带磅数与行区间，按对象调整，避免整体缩放遮丑 |
| `INVALID_PDF` | error | PDF 缺失、结构无效、零页或 `pdfinfo`/`pdftoppm` 拒绝读取 | 修复真实构建，不交付旧文件或截断文件 |

---

## 八、改稿对比类

| 码 | 级别 | 判据 |
|-|-|-|
| `VALUE_CHANGED` | warn / note | 同一句上下文里数值变了；附近有注释则降为 note |
| `VALUE_REMOVED` | note | 原文某处数值所在的句子在改稿中消失 |
| `REF_RETARGETED` | warn | `\ref{a}` 改成 `\ref{b}` |
| `CITE_CHANGED` | warn | 引用键变了 |
| `MATH_CHANGED` | warn | 同一位置的公式内容变了 |
| `SECTION_RENAMED` | warn | 小节标题变了 |

`*_ADDED` / `*_REMOVED` 是上表的增删变体，级别均为 note。

数值匹配的键是**上下文 + 出现序号**，且上下文里的命令名与花括号组按等长空格抹掉——
否则改一个标题就会让同一句后面所有数值的上下文都变，把一次改动报成"删了一段又加了一段"。

---

## 九、修复层级总表

`severity` 说"有多严重"，`confidence` 说"能不能机器改"。两者独立：列数不符是 error
但属 manual，hyperref 顺序只是 warn 却属 safe。

| 码 | severity | confidence | 自动改法 |
|-|-|-|-|
| `UNDERSCORE_IN_TEXT` | error | `safe` | `_` → `\_` |
| `CARET_IN_TEXT` | error | `safe` | `^` → `\^{}` |
| `MISPLACED_ALIGN` | error | `safe` | `&` → `\&` |
| `UNDEFINED_COMMAND` | error | `safe` | 仅当与已知命令差一个字符时替换 |
| `MISSING_PACKAGE` | error | `safe` | 在最后一个 `\usepackage` 后插入 `\usepackage{pkg}` |
| `TITLE_NOT_PRINTED` | error | `safe` | `\begin{document}` 后插入 `\maketitle` |
| `HYPERREF_ORDER` | warn | `safe` | 整行移到 `\begin{document}` 前（内容不变） |
| `REF_KIND_MISMATCH` | warn | `safe` | `\eqref` → `\ref` |
| `CITE_WITHOUT_BIBLIOGRAPHY` | error | `review` | 按唯一 `.bib` 补 `\bibliographystyle` + `\bibliography` |
| `LEFT_RIGHT_UNBALANCED` | error | `review` | 补 `\right.`（需确认断点位置，故不默认） |
| `TABULAR_COL_MISMATCH` | error | `manual` | 不改：删单元格还是加列格式只能由作者定 |
| `UNCLOSED_ENV` / `ENV_MISMATCH` | error | `manual` | 不改：补在哪个位置会改变文档结构 |
| `UNBALANCED_BRACE` / `EXTRA_BRACE` | error | `manual` | 不改：`}` 可能该补在几十行之前 |
| 其余全部 | — | `none` | 只报告 |

三条边界：

1. 表里没有的码一律 `none`——**默认不改**是设计选择，不是遗漏；
2. `safe` 的每一条都必须能在 `changes.diff` 里看到前后文本，且 `rationale` 说清为什么唯一；
3. 同一文件多条修复按"先替换后插入、都从后往前走"应用，锚点按内容匹配而非行号。
