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

`status` 判定：无事实 → `error`；有错误级 finding 或文件读不出 → `partial`；其余 `success`。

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

- `source.line` 为 1 起的行号；JSON/CSV 无行号时记 `0`。
- `status`：`confirmed` 表示原文出现"作者确认"等标记，否则 `from_file`。
- `gaps` 只表示"底稿里没有"，不代表可以省略——写作时必须显式标注。

## skeleton.md

每个小节下列出该小节需要的事实，形如：

```
- train.lr = 0.01  `[config.yaml:9]`
> 待作者确认：硬件（事实底稿中未找到，写作时不要补数）
[[TODO: 撰写 参数设置 的正文段落，引用上方每条事实的 [文件:行号]]]
```

`[[TODO]]` 与 `待作者确认` 都是"未完成"的显式标记，交付前必须清空。

## params.csv

`参数, 取值, 单位, 类别, 来源文件, 来源行, 状态, 原文`。正文的数值必须能在本表或
`facts.json` 中找到，反之亦然。
