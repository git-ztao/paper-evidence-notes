# 最小调用示例

这是使用接口和核验命令的虚构示例。材料专为演示撰写，所有数值仅用于演示。

## 输入

将下面的 UTF-8 文本保存为 `demo.md`，保留空行以复现行号。

```markdown
# Toy comparison

## Methods

Two simulated groups of 10 runs each were observed for 30 seconds.

## Results

Mean latency was 18 ms in the comparison group and 21 ms in the reference group.

## Limitations

These observations apply only to the simulated setting.
```

向加载了本技能的 Agent 发送下方提示。

> 用 $paper-evidence-notes 阅读 demo.md。按原章节整理模拟规模、对照均值和局限。保留原文短摘和行号，输出 `notes.json`，会话 ID 为 `demo-local`。

以下命令从 Skill 根目录运行，输入和输出路径按实际工作区替换。Agent 读原文并创建 `notes.json`。

```sh
python scripts/index_source.py demo.md --id D1 --out demo-index
python scripts/audit_notes.py notes.json --index demo-index --report demo-audit.json
python scripts/reuse_notes.py export notes.json --audit demo-audit.json --out demo-export
python scripts/reuse_notes.py query notes.json --audit demo-audit.json --field result --term "mean latency"
```

## 示意输出 notes.json

```json
{
  "schema_version": "1.0",
  "case_id": "demo-local",
  "status": "success",
  "sources": [{"source_id": "D1", "path": "demo.md", "format": "markdown"}],
  "sections": [
    {"id": "s1", "source_id": "D1", "heading": "Methods", "order": 1},
    {"id": "s2", "source_id": "D1", "heading": "Results", "order": 2},
    {"id": "s3", "source_id": "D1", "heading": "Limitations", "order": 3}
  ],
  "notes": [
    {
      "id": "n1", "section_id": "s1", "field": "data", "state": "supported",
      "statement": "模拟比较含两组，每组 10 次运行，观测 30 秒。",
      "evidence": [{"source_id": "D1", "anchor_id": "D1-t0005", "locator": {"line_start": 5, "line_end": 5}, "quote": "Two simulated groups of 10 runs each were observed for 30 seconds."}]
    },
    {
      "id": "n2", "section_id": "s2", "field": "result", "state": "supported",
      "statement": "比较组平均延迟为 18 ms，参考组为 21 ms。",
      "conditions": ["模拟环境", "每组 10 次运行", "30 秒观测期"],
      "terms": ["平均延迟", "mean latency"],
      "evidence": [
        {"source_id": "D1", "anchor_id": "D1-t0009", "locator": {"line_start": 9, "line_end": 9}, "quote": "Mean latency was 18 ms in the comparison group and 21 ms in the reference group.", "role": "support"},
        {"source_id": "D1", "anchor_id": "D1-t0005", "locator": {"line_start": 5, "line_end": 5}, "quote": "Two simulated groups of 10 runs each were observed for 30 seconds.", "role": "condition"}
      ]
    },
    {
      "id": "n3", "section_id": "s3", "field": "limitation", "state": "supported",
      "statement": "观察结果的适用范围是本模拟环境。",
      "evidence": [{"source_id": "D1", "anchor_id": "D1-t0013", "locator": {"line_start": 13, "line_end": 13}, "quote": "These observations apply only to the simulated setting."}]
    }
  ],
  "uncertainties": [],
  "change_log": [{"step": "initial-notes", "detail": "从演示输入提取字段，并核对段落和行号。", "affected": ["n1", "n2", "n3"]}]
}
```

复核从 `D1-t0009` 回查第 9 行，再对照第 5 行的实验设定。示意输出的四条证据都能由脚本匹配。比较句描述该演示材料中的均值，结论范围应保留模拟条件。

**示意检索结果**：仅命中 `n2`，返回两个证据锚点，且条件仍保留。此演示仅要求三个指定字段，未按整篇做六类覆盖。正式模式的严格字段见 [笔记字段](notes-schema.md)，已有 1.0 笔记仍可按上方命令运行普通复核。
