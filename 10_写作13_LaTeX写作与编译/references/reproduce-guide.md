# 复现清单该记什么

题面原话："他人按记录中的模板版本、宏包与字体版本、编译命令与轮次，能否得到同一份产物。"

这句话把复现拆成了**五项可以逐一核对的事实**。少一项，复现就退化成"你再试试"。

---

## 一、引擎与版本

同一个 `.tex`，pdfTeX 与 XeLaTeX 出的 PDF 不一样，XeLaTeX 2020 与 2024 也不一样。
所以必须记到**具体版本号**，不是"我用的 XeLaTeX"。

```bash
pdflatex --version | head -1
# pdfTeX 3.141592653-2.6-1.40.25 (TeX Live 2023)
```

`reproduce.json` 的 `toolchain.engine` / `toolchain.version` 就是这一行。
无引擎时这两项为 `null`，并且出现在 `missing` 里——**不填比填错好**。

---

## 二、模板版本

`\documentclass{article}` 不等于"article 类"。发行版自带的 `article.cls`
每隔几年会改，`\maketitle` 的默认间距、`\section` 的字号都可能不同。

三件事要记：

1. 类名与选项（`article` + `11pt,a4paper`）；
2. 声明位置（`document.declared_at`，即第几行）；
3. 如果模板是自带的 `.cls`，记它的 **sha256**。

第三条最关键：期刊/会议模板经常在投稿系统里悄悄更新，`\documentclass{MyJournal}`
在不同时间拿到的是不同文件。哈希一对，就知道是不是同一份。

---

## 三、宏包与字体版本

TeX 只在 `.log` 里写这些，而且**只有加了 `\listfiles` 才写全**：

```latex
\listfiles          % 放在 \documentclass 之后
```

然后 `.log` 里会出现：

```
 *geometry.sty    2020/01/02 v5.9 Page Geometry
 *booktabs.sty    2020/01/30 v3.1.1 Publication quality tables
 *hyperref.sty    2023-11-26 v7.01h Hypertext links for LaTeX
```

`reproduce.md` 的宏包表就是解析这段得到的。`package_source` 字段说明这张表来自
`log` 还是 `source`——来自 `source` 时只有宏包名，没有版本，因为源码里没有版本信息。

字体同理：

```
LaTeX Font Info:    External font `cmr10' loaded for size
```

`fonts` 为空且 `evidence == "log"` 时，说明日志里没有字体记录（可能用了
pdfTeX 的 bitmap 字体映射），这时 `missing` 会列出来，而不是留空让人误以为"没有特殊字体"。

---

## 四、编译命令与轮次

### 命令

必须逐字记下来，因为参数会改变产物：

```bash
pdflatex -interaction=nonstopmode -file-line-error \
         -no-shell-escape -output-directory out paper.tex
```

- `-no-shell-escape` **不是可选项**：`.tex` 里的 `\write18{rm -rf ~}` 会真的执行。
  编译别人的源码等于执行它，所以这个技能的默认值就是关。
- 不加 `-halt-on-error`：那会停在第一条错误，正是要避免的行为。

### 轮次

轮次不是"跑三次保险"，而是**由文档结构决定的**：

| 文档特征 | 需要的轮次 | 原因 |
|-|-|-|
| 无引用、无目录、无文献 | 1 | 一轮就够 |
| 有 `\ref` / `\tableofcontents` | 2 | 第一轮写 `.aux`，第二轮才读得到 |
| 用 BibTeX | 4 | latex → bibtex → latex → latex |
| 用 biblatex + biber | 4 | latex → biber → latex → latex |
| 含 `longtable` | +1 | 列宽跨轮才稳定 |

### 怎么判断"够了"

不看轮数，看**信号**：

1. 连续两轮的 `.aux` 内容相同（`reproduce.json` 里每轮的 `aux` 指纹就是干这个的）；
2. 日志里不再出现 `Rerun to get cross-references right` /
   `Label(s) may have changed` / `rerunfilecheck Warning`。

`build.converged` 只有在真编译且 `.aux` 稳定时才是 `true`；
静态模式下它是 `null` 而不是 `false`——"没测"和"没通过"是两件事。

---

## 五、产物

对 `.pdf` 和 `.aux` 计算 sha256。相同输入、引擎和轮次是复核前提；只有排除了时间戳、随机数、环境路径和其他非确定因素后，才把字节级相等作为有效判据。语义与版式一致不能由 PDF 哈希相等替代检查。

`reproduce.json` 的 `outputs[].sha256` 就是这一项。无引擎时为空数组。

---

## 怎么用这份清单

1. 打开 `reproduce.md`，按"轮次"一节的命令顺序执行；
2. 第一轮结束后看 `.aux` 有没有生成——没有就说明前面有致命错误；
3. 最后一轮结束后，对 `.pdf` 算 sha256，与清单里的比对；
4. 不一致时，从**最靠前**的差异往回查：引擎版本 → 宏包版本 → 输入哈希。
   输入哈希不一致，说明源码本身就不是同一份，后面都不用比了。

---

## 一个诚实的边界

没有 TeX 的机器上，本技能**不会**填这些字段。`reproduce.md` 开头会写：

> 本清单由脚本从源码静态生成（无编译引擎）。**未经过真实编译验证**，
> 下列 missing 项需补齐后才可称为可复现。

这句话必须在。一份声称"可复现"却没有日志、没有哈希、没有版本号的清单，
比没有清单更糟——它把不确定包装成了确定。
