# 排查手册

按现象找原因。每条都给出可执行的下一步。

## status=error 或解析直接失败

| 现象 | 原因 | 处置 |
|-|-|-|
| `输入文件无可用页面` | 文件不是 PDF / 已损坏 | `ls -l` 看大小；用阅读器打开确认 |
| `旧版 .doc 需先另存为` | 二进制 .doc | 另存为 .docx 或 PDF |
| `unsupported input: .xyz` | 扩展名不支持 | 转成 .pdf/.docx/.md |
| 整份 0 字符且 `input.encrypted=true` | 需要打开口令 | 报告"需要口令"，不要尝试破解 |

## status=partial

1. 看 `unreadable_pages`：这些页没有文本层（扫描件/整页图）。
2. 只有个别页缺失时，其余内容照常引用，并在回答里注明"第 N 页读不出"。
3. 若整份都缺，说明这是扫描件：本技能不做 OCR，转人工或 OCR 后重跑。

## 阅读顺序不对

先看 `document.columns.layout`：

- 报 `single-column` 但其实有两栏：栏间距太窄或跨栏行太多。用
  `inspect_page.py --page N` 看 `gutter:` 是否 `none`；如果是，检查该页是否有
  图注/表格把中间填满了。
- 报 `two-column` 但其实是单栏：页内有大幅缩进或居中的公式行。同样用 inspect 看
  走廊位置是否落在正文中间。

## 段落被拆得太碎 / 粘得太长

- 太碎：多为行右端没顶到栏右边界（两端对齐的行差 1–2pt 很常见）。看
  `layout-rules.md` 第 4 节，必要时把 `1.6 * size` 放宽到 `2.2 * size`。
- 太长：说明行间空白被当成了段落内行距。检查该文档的行距是否 > 2.1 倍字号。

## 表格串行

`inspect_page.py --page N --tables` 看行列。三种常见情况：

1. 列数比人眼多 → 单元格内有较大空白，`tables._near_bands` 的 tol 太小；
2. 行数比人眼多 → 该表没有整列行标签，退化为按文本行分行；
3. 单元格里混入邻格文字 → 行带边界落在两行文字之间，`medium` 置信，需人工。

## 题注/参考文献没识别出来

- 题注：只有"图/表/Figure/Table + 编号"开头才算；`confidence=low` 的不会被收。
- 参考文献：需要 `参考文献`/`References` 标题，或条目以 `[1]`、`1.` 开头且含
  年份或 DOI。若都没有（例如只有尾注），`uncertainty` 会写
  `references_not_found`——这时把该节原文整段引用给用户，不要自己编条目。

## verify.py 报 FAIL

| 检查项 | 含义 | 处置 |
|-|-|-|
| `span_reslice` | `result.json` 里的段落与 `full_text.md` 对不上 | 有人改过产物；重跑 `extract.py` |
| `quote_hash` | 引文被改写过 | 同上 |
| `full_text_sha1` | 全文被编辑过 | 同上 |
| `page_membership` | 某段在声明的页上找不到 | 多半是串栏或页序错；`inspect_page.py` 定位 |
| `unreadable_declared` | 有空页但结果没声明 | 重跑；若仍如此是 bug，报给维护者 |

## 性能

单页解析在 10 ms 量级；30 页加密 PDF 约 0.6 s；1000 页以上建议先
`--max-pages 200` 试读，确认版式后再全量。
