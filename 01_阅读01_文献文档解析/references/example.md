# 输出样例（示例，非正式答案）

> **这是示例。** 下面的输入是本技能自测生成的演示 PDF，不是赛事正式案例，也不是
> 任何论文的解析结论。字段形状与真实输出一致，数值仅用于说明用法。

## 输入

`tests/selftest.py` 现场生成的 2 页双栏 PDF：左右两栏各 4 行，页眉
`Journal of Fixture Studies vol. 12 no. 3` 与 `2026`，页脚为页码，通栏标题
`Section 1: layout probe`。

## 命令

```bash
python scripts/extract.py --input demo.pdf --out out
python scripts/verify.py  --input demo.pdf --out out
```

## 输出（节选）

```json
{
  "case_id": "demo",
  "status": "success",
  "status_reason": [],
  "document": {
    "title": "Section 1: layout probe",
    "body_font_size": 10.0,
    "columns": {"two_column_pages": 2, "pages_inspected": 2, "layout": "two-column"},
    "chars": 666,
    "chars_per_page": 333.0
  },
  "sections": [
    {"id": "s1", "level": 1, "number": "1",
     "heading": "Section 2: layout probe", "page": 2,
     "paragraphs": [
       {"text": "LEFT2-1 alpha beta gamma delta. LEFT2-2 alpha beta gamma delta. …",
        "page": 2, "bbox": [60.0, 730.0, 215.0], "span": [443, 570]},
       {"text": "RIGHT2-1 epsilon zeta eta theta. RIGHT2-2 epsilon zeta eta theta. …",
        "page": 2, "bbox": [320.0, 730.0, 480.0], "span": [578, 706]}
     ]}
  ],
  "captions": [], "tables": [], "references": [],
  "removed_margins": [
    {"page": 1, "text": "1", "zone": "bottom"},
    {"page": 2, "text": "2", "zone": "bottom"}
  ],
  "unreadable_pages": [],
  "uncertainty": [
    {"kind": "references_not_found", "note": "未识别到参考文献条目，可能标题写法不同或为节选"},
    {"kind": "captions_not_found", "note": "未识别到图表题注，图表可能以图片形式存在"}
  ],
  "integrity": {"blocks": 12, "span_checked": 12, "issues": [],
                "full_text_sha1": "fafadb6f…", "full_text_chars": 714},
  "coverage": {"sections": 2, "captions": 0, "tables": 0, "references": 0}
}
```

`verify.py` 的对应输出：

```
verify: PASS  blocks=12
  [ok ] span_reslice       checked=12 failed=0
  [ok ] quote_hash         checked=12 failed=0
  [ok ] full_text_sha1     declared=fafadb6f… actual=fafadb6f…
  [ok ] page_membership    checked=9 failed=0
  [ok ] unreadable_declared
```

## 这份样例说明了什么

1. **左栏在右栏之前**：`LEFT2-*` 的 span 起点（443）小于 `RIGHT2-*`（578）。
   若两栏共用基线而被拼成一行，这里会看到 `delta. RIGHT2-1` 连在一起。
2. **页眉没有被当成正文**：`Journal of Fixture Studies…` 不在 `sections` 里。
3. **页脚被剔除但留痕**：`removed_margins` 保留了页码，误删时能查回来。
4. **每段可回查**：`span` 是 `full_text.md` 的字符区间，
   `full_text[443:570]` 与 `text` 完全相同——`verify.py` 就是这么验的。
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
