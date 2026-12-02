# TeX 报错对照表

查表用。左列是编译器原样打印的内容，右边是作者真正要改的地方。
顺序按"实际出现频率"排，不按字母。

**一条通则**：TeX 报的行号是**它发现**问题的位置，不是**造成**问题的位置。花括号漏了、
环境没闭合、`\newcommand` 参数个数不对，报错都会出现在几十行之后。往上找，别在原地改。

---

## 1. `! Undefined control sequence.`

```
! Undefined control sequence.
l.42 \toprule
```

**根因**只有三种：

| 情况 | 判据 | 改法 |
|-|-|-|
| 宏包没加载 | 命令名拼写正确 | `\usepackage{booktabs}` |
| 命令名拼错 | 与已知命令差一个字符 | `\texbf` → `\textbf` |
| 定义在使用之后 | `\newcommand` 写在 `\begin{document}` 后 | 移到导言区 |

**不要**去改报错行本身——那行通常是对的。

本技能的 `MISSING_PACKAGE` / `UNDEFINED_COMMAND` 就是在做这个区分。

---

## 2. `! Missing $ inserted.`

```
! Missing $ inserted.
<inserted text>
                $
l.118 ...度提升了 30^ 个百分点
```

**根因**：文本模式里出现了数学符号。`_` `^` `\sum` `\alpha` `\frac` 都属于这一类。

| 本意 | 改法 |
|-|-|
| 下划线（文件名、变量名） | `\_` |
| 上标 | `$30^{2}$` 或 `30\,\textsuperscript{2}` |
| 数学变量 | 整段包进 `$...$` |
| 数学里的中文 | `$\text{准确率} = 0.93$` |

反向的情况也存在：数学模式里直接写中文，报 `! Missing $ inserted` 的变体，
改法是 `\text{}`。

---

## 3. `! Missing } inserted.` / `Runaway argument?`

```
Runaway argument?
{\par \begin {document} \section {引言} ...
! File ended while scanning use of \@argdef.
```

**根因**：某个命令的参数一路吞到文件末尾——漏了一个 `}`。

**定位方法**：不要从报错行往下找，从报错行**往上**找最近的、缩进突然变浅的位置；
或者数一遍该段落里 `{` 与 `}` 的个数。

`Runaway argument` 后面紧跟的那段文字，是 TeX 开始"跑飞"的位置，往往就是缺口所在。

---

## 4. `! Extra }` / `! Too many }'s`

多了右括号。常见于：

```latex
\newcommand{\abs}[1]{\left|#1\right|}}   % 末尾多一个
\frac{a}{b}}                              % 手写公式时多打
```

---

## 5. `! Misplaced alignment tab character &.`

```
! Misplaced alignment tab character &.
l.25 方法 & 精度 & 时延 \\
```

`&` 是表格对齐符，只在本技能认得的这些环境里合法：`tabular` `tabularx` `longtable`
`array` `align` `aligned` `matrix` `cases` `split`。

三种情况：

1. 忘了 `\begin{tabular}` —— 补上；
2. 本意是数学里的"且" —— 用 `\land` 或 `\wedge`；
3. 本意是字面 `&` —— 用 `\&`。

---

## 6. `LaTeX Error: \begin{X} on input line N ended by \end{Y}.`

环境名不一致。多数是拼错（`itemize` / `enumerate`），少数是嵌套交叉：

```latex
\begin{itemize}
  \begin{enumerate}
  \item a
\end{itemize}          % ← 这里应该是 \end{enumerate}
\end{enumerate}
```

交叉嵌套时，TeX 只报最外层的那一对，中间的 `\begin{enumerate}` 变成"未闭合"，
后面所有内容都被当作列表项。

---

## 7. `LaTeX Error: Can be used only in preamble.`

`\usepackage` 写在了 `\begin{document}` 之后。

**为什么难查**：报错指向 `\usepackage` 那行，但作者通常以为自己写在了最上面——
多半是复制粘贴时把整段（含 usepackage）贴进了正文。

---

## 8. `LaTeX Error: Option clash for package X.`

同一个宏包被用不同选项加载了两次：

```latex
\usepackage[utf8]{inputenc}
...
\usepackage[latin1]{inputenc}   % ← 冲突
```

合并成一处。注意：**间接**加载也会冲突——某个 `.sty` 内部 `\usepackage[foo]{hyperref}`，
你自己又 `\usepackage[bar]{hyperref}`，同样报这一条。

---

## 9. `! LaTeX Error: No \title given.`

调用了 `\maketitle` 但没有 `\title`。或者 `\title` 写在了 `\begin{document}` 之后。

---

## 10. `! Missing \begin{document}.`

`\begin{document}` 之前出现了正文内容。常见两种：

- 导言区里有个环境没闭合，TeX 以为还在导言区；
- 把摘要、关键词直接写在 `\begin{document}` 上面。

---

## 11. `! LaTeX Error: File 'xxx.sty' not found.`

```
! LaTeX Error: File `ctex.sty' not found.
```

缺宏包。三条路：

1. 装（`tlmgr install ctex`）；
2. 换（`ctexart` → `article` + `xeCJK`）；
3. 确认拼写（`geometry` 不是 `geometrie`）。

图片找不到报的是 `File 'fig/x.pdf' not found`，改法是 `\graphicspath{{fig/}}`
或把编译目录切到文件所在处。

---

## 12. `LaTeX Warning: Reference 'x' on page 1 undefined on input line N.`

**这不是错误，是"还要再编译一轮"**。第一轮写 `.aux`，第二轮才读得到。

只有**再跑一轮仍然报**，才是真的 `\label` 不存在或拼错。

同理：

- `LaTeX Warning: There were undefined references.`
- `LaTeX Warning: Label(s) may have changed. Rerun to get cross-references right.`
- `Package rerunfilecheck Warning: File ... has changed. Rerun.`

这三条都是"继续编译"的信号，不是"改代码"的信号。

---

## 13. `LaTeX Warning: Citation 'x' undefined.`

三种可能：

1. `bibtex` 没跑 —— 按 `latex → bibtex → latex → latex` 重来；
2. 键名大小写不匹配 —— `.bib` 里是 `Knuth84`，正文写 `knuth84`；
3. `.bib` 里真的没有。

---

## 14. `LaTeX Warning: Label 'x' multiply defined.`

同一个 `\label` 用了两次。**危险之处**：LaTeX **不报错**，只保留最后一次定义，
所以先前所有 `\ref` 都静默指向新位置，成品里数字全对、指向全错。

---

## 15. `! Missing \right. inserted.`

`\left` 与 `\right` 不配对。

```latex
$\left( \frac{a}{b}$          % ← 少了 \right)
```

只想单边伸缩时用空定界符：`\left.` 或 `\right.`。

---

## 16. `! Double superscript.` / `! Double subscript.`

```latex
$a^2^3$        % ← 错
$a^{2^3}$      % ← 对
```

---

## 17. `! Missing number, treated as zero.` / `! Illegal unit of measure`

长度参数为空或没写单位：

```latex
\vspace{10}          % ← 缺单位，TeX 当 10pt 但会警告
\vspace{10pt}        % ← 对
\includegraphics[width=]{fig}   % ← 空值
```

---

## 18. `Overfull \hbox (12.3pt too wide) in paragraph at lines 40--42`

**不阻断编译**，但成品里会出现黑色溢出框，或者文字探出页边。

三种改法，按优先级：

1. 改写那句话（去掉冗余词）；
2. 缩小图宽（`width=0.9\linewidth`）；
3. `\sloppy` 允许更大字间距（最后手段，会让整段变松）。

`Underfull \hbox` 一般可忽略。

---

## 19. `! TeX capacity exceeded, sorry [input stack size=5000].`

宏自我递归：

```latex
\newcommand{\abs}[1]{\abs{#1}}    % ← 自己调自己
```

或者表格/公式大到超出内存。拆开。

---

## 20. `! Emergency stop.`

这不是根因，是**上面某条错误的后果**。往上找第一条真正的 `!`，修它，这条会自己消失。

**这也是为什么不能只看第一条错误**：`Emergency stop` 常常是第一条，
真正的错因在它上面或下面几行，被 `-halt-on-error` 挡掉了。

---

## 附：怎么让 TeX 一次报全所有错误

```bash
pdflatex -interaction=nonstopmode -file-line-error -no-shell-escape paper.tex
```

- `-interaction=nonstopmode`：不等人输入，遇错继续，于是日志里会有**全部**错误；
- `-file-line-error`：错误变成 `paper.tex:42: 消息`，可直接跳转；
- **不要**加 `-halt-on-error`：那会让它在第一条错误处停住，正是题面批评的行为；
- `-no-shell-escape`：**必须**。`.tex` 里的 `\write18{...}` 会执行系统命令，
  编译来路不明的源码等于执行它。

本技能的 `scripts/texbuild.py` 用的就是这套参数，并在自测里断言这两点。
