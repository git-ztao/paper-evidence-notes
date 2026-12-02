# 输出样例（示例，非正式答案）

> **这是示例。** 下面的输入由 `examples/make_sample.py` 现场生成（两页双栏演示 PDF），
> 不是赛事正式案例，也不是任何论文的解析结论。字段形状与真实输出一致，
> 数值可由文中的三条命令完整复现。

## 输入

```bash
python examples/make_sample.py --out examples/demo.pdf
```

生成的两页双栏 PDF：左右两栏各 4 行，页眉 `Journal of Fixture Studies vol. 12 no. 3`
与 `2026`，页脚为页码，每页一个通栏标题（`Section 1/2: layout probe`），
左栏首行带一个上标引注 `[7]`。

## 命令

```bash
python scripts/extract.py --input examples/demo.pdf --out out
python scripts/verify.py  --input examples/demo.pdf --out out
```

## 输出（节选，取自实际运行）

```json
{
  "case_id": "demo",
  "status": "success",
  "status_reason": [],
  "input": {"path": "demo.pdf", "kind": "pdf", "pages": 2, "encrypted": false},
  "document": {
    "title": "Section 1: layout probe",
    "abstract": "",
    "body_font_size": 10.0,
    "columns": {"two_column_pages": 2, "pages_inspected": 2, "layout": "two-column"},
    "chars": 657,
    "source_chars": 562,
    "text_ratio": 1.0,
    "chars_per_page": 328.5
  },
  "sections": [
    {"id": "s0", "level": 0, "heading": "", "number": "", "page": 1,
     "paragraphs": [
       {"kind": "body", "page": 1, "bbox": [60.0, 730.0, 241.0], "span": [86, 217],
        "text": "LEFT1-1 alpha beta gamma delta. [7] LEFT1-2 alpha beta gamma delta. …"},
       {"kind": "body", "page": 1, "bbox": [320.0, 730.0, 480.0], "span": [219, 350],
        "text": "RIGHT1-1 epsilon zeta eta theta. RIGHT1-2 epsilon zeta eta theta. …"}
     ]},
    {"id": "s1", "level": 1, "heading": "Section 2: layout probe", "number": "",
     "page": 2,
     "paragraphs": [
       {"kind": "body", "page": 2, "bbox": [60.0, 730.0, 241.0], "span": [438, 569],
        "text": "LEFT2-1 alpha beta gamma delta. [7] LEFT2-2 alpha beta gamma delta. …"},
       {"kind": "body", "page": 2, "bbox": [320.0, 730.0, 480.0], "span": [571, 702],
        "text": "RIGHT2-1 epsilon zeta eta theta. RIGHT2-2 epsilon zeta eta theta. …"}
     ]}
  ],
  "removed_margins": [
    {"page": 1, "text": "2026", "zone": "top"},
    {"page": 1, "text": "1", "zone": "bottom"},
    {"page": 2, "text": "2026", "zone": "top"},
    {"page": 2, "text": "2", "zone": "bottom"}
  ],
  "unreadable_pages": [],
  "uncertainty": [
    {"kind": "references_not_found", "note": "未识别到参考文献条目，可能标题写法不同或为节选"},
    {"kind": "captions_not_found", "note": "未识别到图表题注，图表可能以图片形式存在"}
  ],
  "integrity": {"blocks": 8, "span_checked": 8, "issues": [],
                "full_text_sha1": "af9b545e…", "full_text_chars": 704},
  "coverage": {"sections": 2, "captions": 0, "tables": 0, "references": 0, "footnotes": 2}
}
```

`verify.py` 的对应输出（原文照抄）：

```
verify: PASS  blocks=8
  [ok ] source_bytes
  [ok ] span_reslice       checked=6 failed=0
  [ok ] quote_hash         checked=6 failed=0
  [ok ] full_text_sha1     declared=af9b545e8c04bfeed38d5fae004c29336ed63ddc actual=af9b545e8c04bfeed38d5fae004c29336ed63ddc
  [ok ] source_replayed_text
  [ok ] block_ledger_replay
  [ok ] page_membership    checked=6 failed=0
  [ok ] unreadable_declared 
```

## 这份样例说明了什么

1. **左栏在右栏之前**：第 2 页 `LEFT2-*` 的 span 起点（438）小于 `RIGHT2-*`（571）。
   若两栏共用基线而被拼成一行，这里会看到 `delta. RIGHT2-1` 连在一起。
2. **页眉没有被当成正文**：`Journal of Fixture Studies…` 落在 `footnotes` 角色里
   （小字号、位于版心外），不被并进正文段；页眉右侧的 `2026` 与页脚页码一起
   被当作版心外的版记号剔除，但留在 `removed_margins` 里可查。
3. **首页标题成为文档标题**：第 1 页的通栏标题被识别为 `title`，该页正文因此归入
   无标题的前言节 `s0`；第 2 页的同类标题才是 `heading`，成为 `s1`。
4. **每段可回查**：`span` 是 `full_text.md` 的字符区间，
   `full_text[438:569]` 与 `text` 完全相同——`verify.py` 就是这么验的。
5. **不确定项照实写**：这份演示 PDF 没有参考文献和题注，结果就写明"未识别到"，
   而不是编一个空表糊过去。

## 怎么用在自己的材料上

把引用写进回答：

```
该文把改进归为四条线索，其中"信息与梯度"一条从信息瓶颈原理出发
（p2, §2）。表 1 列出各版本的机制与代表结果（p7, 表 1）。
第 4 页为扫描页，无文本层，其内容未纳入上述判断。
```

最后一句是必须的：`unreadable_pages` 非空时，不写这句就等于把"没读到"当成了
"没有"。
