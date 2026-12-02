---
name: paper-knowledge-graph
description: 从科研文献及给定的多篇 JSON/JATS 语料建立有据可查的知识图谱；分离每篇论文的实体、样本和测试条件，核对别名和证据，执行比较、邻居、指标及路径查询。证据保留原论文段落、真实 PDF 物理页或文本行。
---

# 文献知识图谱：抽得准、连得对、对得齐、回得去

图谱的价值不在画得好看，而在**每条边都能被原文顶住**。所以这个技能的默认动作是
拒绝：没有同句原文的两端不建边，没有声明依据的别名不合并，查不到就回答查不到。

## 在评测环境里怎么跑（优先）

```bash
python scripts/harness_entry.py            # --input /input --out /app/output
```

先读 `/input/case.json`、实际 `task.md`、如有的 `environment/resources.yaml`，按实际题目、来源和必要的输出字段开工。脚本识别两篇语料的 `corpus-manifest.json` 和独立论文 JSON；否则按 `case.json` 与实际文件选择 PDF/Markdown/TXT/DOCX，忽略题面文件。先建图再用原始文件重校验，之后导出 GraphML/Markdown/HTML、执行查询并写 `result.json`。对于正式路径，用 `python /skills/weekly-skill/scripts/harness_entry.py --input /input --out /app/output`；中间文件及 Agent 创建的查询计划放 `/app/work`。

两篇语料使用独立 `source_id` 与原 JATS `paragraph_id`；不要把汇总根论文元数据传递给第二篇，不重复计入同篇不同格式。不把相同方法/材料名称当成同一物理样品或同一实验。对于 OCR、失去格式的公式或没有图像的地方，使用实际给定的出版者 XML 核对可见信息，把缺失的图像和原始数据写进不确定性，不做读图估值。

运行后先核对来源清单、别名候选、方向和条件，再按 [查询接口](references/query-guide.md) 组织至少三条与实际案例相关的查询；对可执行部分用 `--queries`，不能解析的自然语言先转成明确的节点/关系查询。逐条语义复核关键边、对照对象、引用归因及指标主语；`direct` 仅表示规则识别与机械重放通过。未被脚本识别的但需回答的事项，从实际段落给可复核答复或明确缺口，再按 [输出契约](references/output-contract.md) 填原字段；不要用无关的默认查询代替题目查询。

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
| 抽得准 | 只抽原文出现的名字及陈述；正则命中后用证据约束 | 每个节点带原文件及原文位置 |
| 连得对 | 关系要求原文同时有两端和线索；否定、假设与转述不进入肯定关系查询 | `validate` 重放全文证据和词序，语义由 Agent 核查 |
| 对得齐 | 只做安全拼写归一和当前论文中明示的全称/缩写；同篇冲突或跨篇同名另记候选 | 记录合并、未合并依据及证据 |
| 回得去 | 结构化语料用源 ID、段落 ID、JSON Pointer 及偏移；文本用行，PDF 用物理页 | `kg_validate.py --corpus …` 重新加载实物核验 |

## 四类查询（都带证据）

```bash
kg_query.py neighbors --node YOLOv9      # 邻居子图 + 每条边的引文
kg_query.py metrics   --node YOLOv10     # 该对象的指标数值（区分主语值/同句上下文）
kg_query.py conflicts                    # 方向相反的结论，并列两段原文
kg_query.py path --from A --to B         # 有证据支持的路径（≤3 步）
kg_query.py ask --query "谁优于 YOLOv9"   # 术语不全时回答 answered=false 并列出缺哪些词
```

回答里引用关系时写：`A —outperforms→ B（source-A，JATS p13：“…原文…”；限定：…）`；只有实际 PDF 时使用物理页。`strength=coincident` 只是候选/否定/转述的共现上下文，不是肯定事实；跨篇反向是待核对的候选，并不自动证明条件可比。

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
examples/                最小示例语料：两份结论相反的虚构短文
```

## 参考

- `references/extraction-rules.md` — 实体类型、关系判定、别名合并的规则与阈值
- `references/query-guide.md` — 四类查询的用法与引用写法
- `references/output-contract.md` — result.json / graph.json 字段
- `references/example.md` — 输出样例（示例，非正式答案）
- `references/github-comparison.md` — 借鉴的同类技能、实际改进和范围
