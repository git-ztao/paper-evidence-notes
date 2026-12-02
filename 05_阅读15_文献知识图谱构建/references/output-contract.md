# 输出契约

## result.json（评测入口产物）

| 字段 | 含义 |
|-|-|
| `case_id` | 保留案例 ID 原值和类型；没有 ID 时不冒造组织方标识 |
| `status` | 默认 `success` / `partial` / `error`；可按案例枚举采用同义状态 |
| `status_reason` | 人话理由；`partial` 时必读 |
| `input.documents[]` | 每份材料的块数与读取错误 |
| `graph` | 节点/边/合并/候选计数与 `graph.json` 路径 |
| `nodes` / `edges` | 全量实体与关系（含证据） |
| `queries` | 真实查询返回（含 `answered` 与 `note`）。优先执行案例要求或 `--queries` 文件声明的查询；不足三类时执行后备查询。 |
| `validation` | 重校验结果：`ok`、`stats`、`problems` |
| `uncertainty` | 未解析的语料、未回答的查询、未合并的别名、契约缺字段等 |
| `sources` / `change_log` | 独立论文元数据、材料哈希和抽取、重放、查询记录 |
| `artifacts` | 导出文件清单 |

`status` 判定：

1. 抽不到任何实体 → `error`；
2. 有文件读不出、校验有问题、或没有任何 `direct` 边 → `partial`；
3. 案例明确要求的查询未能答出，或原始契约仍有字段未能填实 → `partial`；
4. 其余 → `success`。机械校验不自动证明科学语义。

读取真实 `output_contract`，脚本支持字段列表、裸字典、`fields` 或 JSON Schema 的 `properties`，检查常用类型与枚举。使用 `--contract-values /app/work/contract-values.json` 提供脚本无法推得且确有证据的案例字段（命令输入是对象）。保留每个声明的键；机器无法填实时记录 `output_contract_unresolved`。若需要严格嵌套或禁止附加字段，Agent 按契约最后复核 `result.json`，保留底层图谱及证据。不能以空字符串、伪造图表数值或无关问题假充任务结果。

## graph.json

```json
{
  "nodes": [{"id":"n5","key":"yolov9","name":"YOLOv9","type":"method",
             "aliases":[],"mentions":3,"confidence":"high",
             "evidence":[{"doc":"paper_a.md","source_id":"paper_a.md","line":5,"offset":120,
                          "quote":"YOLOv9 在 COCO 数据集上达到 53.0 AP…"}]}],
  "edges": [{"id":"e2","src":"n5","dst":"n4","src_name":"YOLOv9",
             "dst_name":"YOLOv8","type":"outperforms","strength":"direct",
             "condition":"","evidence":[{...}]}],
  "alias_merges": [{"canonical":"可编程梯度信息","alias":"PGI",
                    "reason":"全称与缩写在同一句原文中并列出现","evidence":{...}}],
  "alias_candidates": [{"a":"YOLO","b":"YOLOv8","reason":"one name contains the other",
                        "doc":"paper_a.md","line":5}],
  "documents": [{"doc":"paper_a.md","blocks":5,"notes":[]}]
}
```

关键约束（`kg_validate.py` 强制）：

- `evidence.offset` 是原 JATS 段落、PDF 物理页提取文或文本文件中的 **0 起字符偏移**；整条引文必须重放一致（空白可规范化）。JATS 证据还保存 `source_id`、`paragraph_id`、`asset`、`asset_sha256` 和 `json_pointer`，且不生成 `page`。清单里的原论文摘要注册为 `declared_source_sha256`，并与本次读入资产重算的 `assets` 摘要分开；不把不同原件的摘要互相当成校验值。
- `strength=direct` 的边每条引文都要核对两端词面、关系、方向、同源范围和归因，否则降级为 `coincident`，从事实查询排除；
- 局部别名必须有本篇的声明依据；跨篇同名对象使用保留各自 `scope_source_id` 的节点，并记录合并待核事项；
- 边不得指向不存在的节点（`dangling_edge`）。

## graph.graphml / graph.md / graph.html

- GraphML：节点属性 `type`、`evidence`（显示实际位置），边属性 `strength`、`quote`；
- Markdown：节点表 + 关系表，每行带 JATS 段落、PDF 物理页或文本行，关系行下附引文；
- HTML：单文件、无外链、无需联网即可打开（评审可直接看）。
