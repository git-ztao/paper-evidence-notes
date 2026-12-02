# 输出契约

`result.json` 是本技能唯一的主产物。字段不是装饰：每一项都对应"评委/合作者能否
复核"的一个具体问题。

## 顶层

| 字段 | 类型 | 回答什么问题 |
|-|-|-|
| `case_id` | str | 这是哪一份输入（默认取文件名去扩展名） |
| `skill` | obj | 技能名与版本，便于复现 |
| `input` | obj | 文件、类型、页数、是否加密、解析器备注 |
| `status` | str | `success` / `partial` / `error` |
| `status_reason` | list | 人话理由；`partial` 时必看 |
| `document` | obj | 标题、摘要、正文字号、栏数、字数、原文覆盖率 |
| `sections` | list | 章节树（扁平存放，靠 `level` 表示层级） |
| `captions` | list | 图表题注（带 `confidence`） |
| `tables` | list | 表格网格（带 `bbox` 与 `span`） |
| `references` | list | 参考文献条目（含 DOI/年份） |
| `removed_margins` | list | 被剔除的页眉页脚（复核误删） |
| `unreadable_pages` | list | 无文本层的页 |
| `uncertainty` | list | 不确定项与人工接管位置 |
| `integrity` | obj | 自检：块数、跨度校验、全文 SHA-1 |
| `coverage` | obj | 各类结构元素的计数 |

## 提得全怎么量化

`document` 里三个数放在一起看：

| 字段 | 含义 |
|-|-|
| `chars` | 成文字符数（含页内表格块） |
| `source_chars` | 原文字形字符数（去掉空白） |
| `margin_chars` | 被判定为页眉页脚、已剔除的字符数 |
| `text_ratio` | `成文非空白字符 ÷ (原文字形字符 − margin_chars)` |

`text_ratio` 的分子不包含 Markdown 格线。抽取器不认识的字形不在分母里，
相近的比率也可能掩盖丢失或重复，必须回看关键原页。
**低于 0.9 会直接把 status 降为 `partial`** 并在 `status_reason` 里写明——
这是"漏行、丢段"的自动报警，而不是靠人眼发现。

## status 怎么来的

不是写的，是算的：

1. 页数为 0 → `error`；
2. 平均每页可读字符 < 40 → `partial`（多半没有文本层）；
3. 有无文本层的页或达到页数上限 → `partial`，区分已检查无字与尚未处理；
4. 跨度自检有不一致 → `partial`；
5. 其余 → `success`。

所以看到 `success` 才能对"没读到"下断言；看到 `partial` 必须把
`unreadable_pages` 写进回答。

## sections 与段落

```json
{
  "id": "s5", "level": 2, "number": "3.2",
  "heading": "3.2 YOLOv9：可编程梯度信息与 GELAN",
  "page": 2,
  "paragraphs": [
    {"kind": "body", "text": "……", "page": 2,
     "bbox": [62.7, 118.4, 533.2], "span": [7079, 7260]}
  ]
}
```

- `number` 用**原文编号**，不重新计数；无编号的标题为空串。
- `bbox` 是 `[x0, y, x1]`，y 为 PDF 坐标（原点左下，向上为正），用于 `inspect_page.py` 定位。
- `span` 是在 `full_text.md` 里的字符区间：`full_text[span[0]:span[1]] == text`，
  `verify.py` 会逐块重切验证。

## tables

```json
{"page": 7, "n_rows": 5, "n_cols": 6, "confidence": "high",
 "bbox": [64.7, 673.2, 526.3, 135.2],
 "rows": [["YOLOv9", "2024-02", "失与梯度不可靠", "AN（CSP-ELAN）", "16%、计算−27%、AP +1.7", "预印本"]],
 "span": [7079, 7626]}
```

`method=vector_rules` 使用闭合矢量边界，`method=text_corridors` 是无边线的几何候选。
`cells[]` 含 `row` / `column`（从 1 开始）、`rowspan` / `colspan`、`text`、
`bbox = [left,top,right,bottom]`（原点左下，y 向上）、`ink_bbox` 和 `source_runs[]`。
合并格只在格子的左上角存值，覆到的位置在 `rows` 中为空。完整锚点为原文件
SHA-256、物理页、表格坐标和行列。段落另带每行 `baselines`。

Harbor 多源写入 `documents/001/` 等子目录，避免同名材料相互覆盖。入口把可映射字段
写到顶层；无法仅靠解析完成的契约字段显式标未完成，Agent 须从实物补齐。
封闭契约优先保留声明字段；按实际需要在允许的侧车保留调试结构。

## uncertainty

```json
[{"kind": "no_text_layer", "pages": [4, 29],
  "note": "这些页没有可用文本层，须人工或 OCR 复核"}]
```

`kind` 取值：`no_text_layer`、`references_not_found`、`captions_not_found`、
`integrity`、`parse_error`、`none`。**`none` 也是一个诚实的答案**，表示没有
需要标注的不确定项。
