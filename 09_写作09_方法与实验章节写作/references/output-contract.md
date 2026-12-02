# 输出契约

## result.json

| 字段 | 含义 |
|-|-|
| `case_id` | 案例标识（`case.json` 的 `case_id`/`id`，缺省 `methods-case`） |
| `status` | `success` / `partial` / `error` |
| `status_reason` | 人话理由；`partial` 必读 |
| `inputs` | 读到的底稿文件与草稿名 |
| `facts.counts` | 事实数、数值事实数、作者确认数 |
| `facts.by_category` | 各类别事实数量（seed/lr/split/…） |
| `gaps` | 底稿缺失的字段清单（写作时标"待作者确认"） |
| `findings` | 检查结果，每条含 `code`/`severity`/`line`/`message`/`hint` |
| `checks` | 校验统计：数值数、引用数、错误数、警告数 |
| `artifacts` | 产出文件 |
| `uncertainty` | 需人工确认的事项 |
| `sources`, `change_log` | 底稿文件标识、SHA-256 及实际处理动作；不把提供的实验命令说成已经执行。 |
| `chapter`, `evidence_map` | 实际生成的可编辑 Markdown 和逐行证据附表路径；仅准备时为 null。依原案例需要核对适配。 |

`status` 判定：无有效底稿与依据 → `error`；只有骨架、旧版粗审、证据校验错误或有未决材料/契约字段 → `partial`；生成实际稿件并按证据计划通过 → `success`。契约如允许自定义枚举，映射对应实际状态。遇封闭 JSON Schema，保留原必要字段和正确形状，其余信息须依授权输出附表；工具不会把类型合适的猜测当正式语义验证。

## facts.json

```json
{"facts": [{"key": "train.lr", "key_norm": "train.lr", "category": "lr",
            "raw": "0.01", "value": 0.01, "unit": "", "text": "",
            "source": {"file": "config.yaml", "line": 9},
            "quote": "  lr: 0.01", "status": "from_file"}],
 "documents": [{"file": "config.yaml", "facts": 12}],
 "gaps": [{"missing": "硬件", "category": "hw", "note": "…"}],
 "counts": {"facts": 19, "numeric": 14, "confirmed": 0}}
```

- `source.line` 为 1 起的行号；结构化 JSON 保留 RFC 6901 `pointer`，不用伪造物理行号。文档以文件 SHA-256 识别。CSV 有记录末物理行及列名；原始短摘仍需逐字回读原件。
- `status`：`confirmed` 表示原文出现"作者确认"等标记，否则 `from_file`。
- `gaps` 只表示"底稿里没有"，不代表可以省略——写作时必须显式标注。

## skeleton.md

每个小节下列出该小节需要的事实，形如：

```
- train.lr = 0.01  `[config.yaml:9]`
> 待作者确认：硬件（事实底稿中未找到，写作时不要补数）
[在实际章节中补写这部分并保留引文定位]
```

骨架是写作输入，不是成稿。缺口若无法解决，保留在 `uncertainty` 并交付边界清楚的部分结果。

## params.csv

`参数, 取值, 单位, 类别, 来源文件, 来源行, 状态, 原文, JSON Pointer, 列名`。这是候选值索引；正文量值最终与对应阶段、参数和实际原件引文一致，不因表中存在同一数值就成立。
