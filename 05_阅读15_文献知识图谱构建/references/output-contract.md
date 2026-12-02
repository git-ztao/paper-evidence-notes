# 输出契约

## result.json（评测入口产物）

| 字段 | 含义 |
|-|-|
| `case_id` | 案例标识（来自 case.json；缺失时取文件名并说明） |
| `status` | `success` / `partial` / `error`，由校验结果推出 |
| `status_reason` | 人话理由；`partial` 时必读 |
| `input.documents[]` | 每份材料的块数与读取错误 |
| `graph` | 节点/边/合并/候选计数与 `graph.json` 路径 |
| `nodes` / `edges` | 全量实体与关系（含证据） |
| `queries` | 四条固定查询的真实返回（含 `answered` 与 `note`） |
| `validation` | 重校验结果：`ok`、`stats`、`problems` |
| `uncertainty` | 未合并的别名候选等 |
| `artifacts` | 导出文件清单 |

`status` 判定：

1. 抽不到任何实体 → `error`；
2. 有文件读不出、校验有问题、或没有任何 `direct` 边 → `partial`；
3. 其余 → `success`。

## graph.json

```json
{
  "nodes": [{"id":"n5","key":"yolov9","name":"YOLOv9","type":"method",
             "aliases":[],"mentions":3,"confidence":"high",
             "evidence":[{"doc":"paper_a.md","page":1,"offset":0,
                          "quote":"YOLOv9 在 COCO 数据集上达到 53.0 AP…"}]}],
  "edges": [{"id":"e2","src":"n5","dst":"n4","src_name":"YOLOv9",
             "dst_name":"YOLOv8","type":"outperforms","strength":"direct",
             "condition":"","evidence":[{...}]}],
  "alias_merges": [{"canonical":"可编程梯度信息","alias":"PGI",
                    "reason":"全称与缩写在同一句原文中并列出现","evidence":{...}}],
  "alias_candidates": [{"a":"YOLO","b":"YOLOv8","reason":"one name contains the other",
                        "doc":"paper_a.md","page":1}],
  "documents": [{"doc":"paper_a.md","blocks":5,"notes":[]}]
}
```

关键约束（`kg_validate.py` 强制）：

- `evidence.offset` 是**句在页内文本中的字符偏移**，校验时按 (doc, page, offset)
  取回原句，`quote` 必须以该句开头；
- `strength=direct` 的边，至少一条证据的 `quote` 同时含 `src_name` 与 `dst_name`，
  否则降级为 `coincident`；
- `alias_merges` 必须有 `evidence`，否则 `merge_no_evidence`；
- 边不得指向不存在的节点（`dangling_edge`）。

## graph.graphml / graph.md / graph.html

- GraphML：节点属性 `type`、`evidence`（doc p页码），边属性 `strength`、`quote`；
- Markdown：节点表 + 关系表，每行带 `doc p页码`，关系行下附引文；
- HTML：单文件、无外链、无需联网即可打开（评审可直接看）。
