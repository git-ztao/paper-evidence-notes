# latex-build-checker ｜ LaTeX 写作与编译

判断一份 `.tex` 能不能编译、错在哪一行、**把能证明的错直接改好**、改稿改对没有、别人能否复现——
并且**在没有装 TeX 的机器上也能给出其中大部分答案**。

版本 3.0.0。匹配附件第 10 题「写作13｜LaTeX 写作与编译」(`product-arena-07-865de7e4`)。

## 它解决什么

LaTeX 的错误报告方式和它的排版质量成反比：

```
! Missing $ inserted.
<inserted text>
                $
l.118 ...度提升了 30^ 个百分点
```

这段输出没说"你在文本模式用了 `^`"，也没说"往前 78 行有个 `{` 没闭合"。
更糟的是加 `-halt-on-error` 之后，第二条、第三条错误全部看不到。

本技能换一个方向：**先从源码建出带位置的状态，再基于状态判断**，所以每条结论都能落到
`文件:行:列`，并且附上根因和改法；能证明的错再往前一步——直接改好、复检、留 patch。

| 要求 | 本技能的做法 |
|-|-|
| 编译得通 | 26 类结构检查；有引擎时解析 `.log` 的**全部**错误（不加 `-halt-on-error`）；可证明的错误直接修好并复检 |
| 改得对 | 编号推演 + 手写编号核对 + `.bib` 字段校验 + 改稿数值变动清单 |
| 交得可用 | 交付源码、`repaired/` 修复工程与结构化报告，`label_map.json` 可回查每个引用的实际编号 |
| 复现得了 | 引擎/宏包/字体/命令/轮次/每个输入的 sha256，缺什么就写缺什么 |

## 快速开始

Python 3.9+ 标准库支持静态检查；实际编译需本地可用 TeX。Tectonic 在运行中仅使用缓存或指定的本地 bundle。

```bash
python scripts/harness_entry.py --input ./paper --out ./out
cat out/diagnostics.md      # 给人看的报告，先看这个
cat out/repair.md           # 改了什么、依据是什么、复检结果
cat out/result.json | head -40
cat out/reproduce.md
```

修复是默认行为，但只改规则能证明的错；`--no-repair` 退回纯诊断，
`--include-review` 才允许补文献表这类需要作者定样式的内容。

只看结构问题：

```bash
python scripts/texcheck.py paper.tex
```

## 编译和修改闭环

按 `/input/task.md` 和实际案例在工作副本修稿，用 `--main` 锁定入口，保留各文件原相对路径。修稿后用 `--baseline <原工程>` 生成真实变更记录；直接 TeX 引擎按实际 `.aux/.bcf` 与 `biblatex` 后端选择 BibTeX/BibTeX8/Biber，记录每轮命令、退出码、日志与辅助文件指纹。引擎和后端共享默认 600 秒预算。只有真实进程通过、辅助状态稳定、日志不要求重跑、源文件未变化且 PDF 通过结构检查及 `pdfinfo`/`pdftoppm` 独立核验后，才列出 PDF；可用时另生成首页 PNG，人工版式检查仍单列。首次构建可验证，不能据此宣称另一系统会生成字节完全相同的 PDF。

[构建验证、命令和 GitHub 同类 Skill](references/build-verification.md) 记录了运行边界、案例字段接入和借鉴点。

包内 `examples/` 五组示例，每条命令都对应下面这几行输出：

```bash
python scripts/harness_entry.py --input examples/ok       --out out-ok       --static-only
python scripts/harness_entry.py --input examples/fixable  --out out-fixable  --static-only
python scripts/harness_entry.py --input examples/bad      --out out-bad      --static-only
python scripts/harness_entry.py --input examples/revision --out out-revision --static-only
python scripts/harness_entry.py --input examples/split    --out out-split    --static-only

# 修稿闭环：original 是未编辑工程，work 是实际工作副本
python scripts/harness_entry.py --input work --baseline original --out out-repaired

# 离线自测与 Harbor 包体预检；驱动替身不冒充真实 TeX 编译
python scripts/selftest.py --report selftest-report.json
```

## 修复闭环：4 个 error → 0 个 error

`examples/fixable` 是一份"只错在可以证明的地方"的稿子：有 title 命令但没有 maketitle、
`COCO_val` 的下划线没转义、`30^` 用了上标符、`\toprule` 但没加载 booktabs、
hyperref 加载在 geometry 之前。一条命令跑完：

```text
harness: success case=latex-case mode=static errors=4 warns=1 labels=0
```

```text
verification: {"level": 3, "label": "repaired-and-rechecked",
               "proved": "已交付修复后的工程，且复检 0 error"}
repair:       {"planned": 5, "applied": 5, "skipped": 0,
               "verification": {"errors": 0, "warns": 0, "clean": true}}
```

`changes.diff` 里每一行都能对上一条规则和一句依据：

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

输入目录前后逐字节一致（`reproduce.json: source_bytes_preserved = true`）；
`examples/bad` 里"表格列数与 `&` 数量不符"这类需要作者判断的问题只报告、不改写，
在 `repair_plan.json` 里能看到 `skip_reason`。

实测对照见 [references/benchmark.md](references/benchmark.md)：同一输入、同一套检查，
加不加修复只差 0.05–0.10 秒，`fixable` 从 4 个 error 降到 0，`bad` 从 8 降到 4。

## 能力边界（写清楚，不含糊）

**静态模式能查到**（无 TeX 时）：

- 括号/环境/数学模式不配对，verbatim 未闭合，`\left` 与 `\right` 数量不等
- 表格列数与列格式不符，`&` 出现在表格外，文本模式下的裸 `_` 与 `^`
- 宏包未加载（`\toprule` 但没有 booktabs）、命令拼错（`\texbf`）、`\usepackage` 写在正文里、选项冲突
- `\ref` 无对应 `\label`、`\label` 重复、`\eqref` 指向非公式
- 手写编号超出实际范围（"图 7"但全文只有 5 个图）
- `.bib` 缺必填字段、引用了不存在的键

**静态模式查不到**（必须真编译）：

- 宏包之间的版本冲突与加载顺序导致的深层重定义
- 字体缺失、字体替换
- 真实的 overfull/underfull 磅数
- 最终编号是否收敛（需要比对两轮 `.aux`）

这些都会写进 `uncertainty`，不会假装知道。

## 已知取舍

- **不猜"编号正确但指向错对象"**：图 3 确实存在、但正文想指的是图 4 —— 这需要作者意图，
  猜错的代价比不报高，因此只报"编号超出范围"这种可以确证的情况。
- **只自动改能证明的错**：文本模式裸 `_ ^ &`、命令单字符拼错、命令所属宏包未加载、
  有 title 无 maketitle、hyperref 顺序、`\eqref` 指向非公式。列数不符、环境/括号不配对、
  断行位置一律只报告——改错比不改更难查。
- **`\input` 子文件不当独立文档**：子文件没有 `\documentclass` 本来就不是错误；结构问题按各自相对路径报告，字面 `\input/\include` 按出现位置展开后推演全文标签编号，并尊重 `\includeonly` 和 `\iffalse...\fi`。同名子文件保留相对路径；含宏的动态包含显式记为未解析，仍以真实构建为准。
- **`tikzpicture` 里的 `&`** 会被当作错位对齐符报出（tikz 矩阵之外确实是错误，
  矩阵之内则是误报）。中文论文里 tikz 用得少，这个取舍已在 `check-codes.md` 记录。
- **命令词表不可能穷尽**：不在表里的命令只报 `note` 级；只有与已知命令相差一个字符时才升级为
  `error`。漏一条的代价是少一条提示，误报一条的代价是失去信任，权衡偏向前者。
- **静态模式的 success 需要授权**：只有"检查干净但没有任何产物"时 `status` 才是 `partial`；
  想让它算 `success` 得显式加 `--allow-static-success` 或写 `case.json: {"allow_static_success": true}`，
  因为"没编译过"这件事不该被默认抹掉。

## 许可

脚本与文档为本次参赛原创。
