---
name: paper-knowledge-graph
description: 从科研文献构建可回查的知识图谱：抽取方法、数据集、指标、任务与结论等实体，只在同一句原文里建立关系，保守合并别名，并把每个节点与每条边绑回文献的具体页码与原文片段。当任务需要"从几篇论文里建图谱/回答跨文献比较/找相互矛盾的结论/导出可读图谱"时使用。
---

# 文献知识图谱：抽得准、连得对、对得齐、回得去

图谱的价值不在画得好看，而在**每条边都能被原文顶住**。所以这个技能的默认动作是
拒绝：没有同句原文的两端不建边，没有声明依据的别名不合并，查不到就回答查不到。

## 在评测环境里怎么跑（优先）

```bash
python scripts/harness_entry.py            # --input /input --out /app/output
```

它读 `/input/case.json`（`case_id`/`question`）→ 找齐材料（`case.json` 提到的或
同目录的 pdf/md/txt/docx）→ 建图 → 用**原文重新校验** → 导出 GraphML/Markdown/HTML
→ 跑四条固定查询（冲突、邻居、数值、路径）→ 写 `/app/output/result.json`。

跑完先看 `status`：`success` 才可对外引用；`partial` 时必须读 `status_reason` 与
`validation.problems`，把"哪条关系不可信"写进回答。

## 本地分步

```bash
python scripts/kg_extract.py  --input a.pdf b.md --out out   # 抽实体与关系
python scripts/kg_validate.py --graph out/graph.json --input a.pdf b.md
python scripts/kg_query.py    --graph out/graph.json conflicts
python scripts/kg_export.py   --graph out/graph.json --out out
```

`out/` 产出：`graph.json`（主产物）、`nodes.jsonl`、`edges.jsonl`、`graph.graphml`、
`graph.md`、`graph.html`。

## 四个要求怎么落实

| 要求 | 做法 | 可验证点 |
|-|-|-|
| 抽得准 | 只抽原文出现的字面串；正则命中才建节点 | 每个节点带≥1条 `evidence`（doc/page/offset/quote） |
| 连得对 | 关系必须有**同句**原文同时含两端；主语按线索词左右就近判定，主语不是数据集/指标 | `strength=direct` 的边，`validate` 会验证引文含两端名 |
| 对得齐 | 只合并大小写/连字符/空格/复数差异与原文声明的"全称（缩写）" | 合并留 `reason` 与 `evidence`；其余进 `alias_candidates` 待人工 |
| 回得去 | 节点与边都存页码与字符偏移 | `kg_validate.py` 重读原文逐条比对，改一个字就 FAIL |

## 四类查询（都带证据）

```bash
kg_query.py neighbors --node YOLOv9      # 邻居子图 + 每条边的引文
kg_query.py metrics   --node YOLOv10     # 该对象的指标数值（区分主语值/同句上下文）
kg_query.py conflicts                    # 方向相反的结论，并列两段原文
kg_query.py path --from A --to B         # 有证据支持的路径（≤3 步）
kg_query.py ask --query "谁优于 YOLOv9"   # 术语不全时回答 answered=false 并列出缺哪些词
```

回答里引用关系时写：`A —outperforms→ B（paper_a.pdf p3：“…原文…”）`。
`strength=coincident` 的边只能作"同段提及"，不能说成结论。

## 明确不做的事

- 不合并 `YOLO` 与 `YOLOv8`：同名不同物，`validate` 会以 `ambiguous_bare_name` 提醒。
- 不把共现当关系，不把综述转述当作者结论（`strength` 只到 `direct` 或 `coincident`）。
- 不从领域常识补实体：抽不到就是空，`status_reason` 会写"未抽到实体"。
- 不做实体消歧的大模型猜测；`alias_candidates` 交给人拍板。

## 文件清单

```
scripts/material.py      多格式载入为可引用块（PDF 用 pdfread+layout）
scripts/kg_extract.py    实体/关系/别名抽取，证据绑定
scripts/kg_validate.py   用原文重校验（引文、端点、合并依据、同名冲突）
scripts/kg_query.py      四类查询，含"查不到"的诚实回答
scripts/kg_export.py     GraphML / Markdown / 自包含 HTML
scripts/harness_entry.py 评测环境入口
scripts/pdfread.py       PDF 词法/对象/字体/内容流（含 AES 解密）
scripts/layout.py        行、分栏、页眉页脚、段落
tests/                   自测（含冲突语料）+ 负向测试（篡改必被抓）
```

## 参考

- `references/extraction-rules.md` — 实体类型、关系判定、别名合并的规则与阈值
- `references/query-guide.md` — 四类查询的用法与引用写法
- `references/output-contract.md` — result.json / graph.json 字段
- `references/example.md` — 输出样例（示例，非正式答案）
