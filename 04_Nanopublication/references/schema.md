# 字段字典与核验规则（v1.0.0）

输入纸面材料优先，只有与给定资料对应的元数据可以进入确定性来源链。正文内引用到他人论文但材料未提供原著时，断言归因写成“该论文转述”，只能证明提供的论文如此表述。元数据 JSON 的作者数组（字符串或原记录）、年份、源版本、数据源及标识照录，来源字段带 JSON Pointer/XML 路径；未知值不会合成。同行评议状态若有明确记录可作为版本限定，未给版本不自动标“正式版”。

## Agent 草拟输入

```json
{
  "status": "success",
  "status_reason": "可选；根据本案的实质完成度说明原因",
  "candidates": [
    {
      "statement": "一条含足够限定的自然语言断言",
      "subject": "主体",
      "relation": "compares_lower",
      "object": "明确比较对象",
      "polarity": "affirmed",
      "modality": "qualified",
      "attribution": "authors_result",
      "support": "direct",
      "qualifiers": {"metric": "测量量", "population": "原文人群"},
      "evidence": [
        {"block": "从索引取得的位置 ID", "quote": "本块原文精确连续子串", "role": "direct"}
      ],
      "confidence": {
        "level": "high",
        "rationale": "原文哪些词分别对应主体、关系、止于什么条件，为什么足够"
      }
    }
  ],
  "scope_coverage": [
    {"target": "具体任务范围和原文位置", "status": "covered", "detail": "覆盖的主题或产物"}
  ],
  "semantic_review": {"assessment": "本案实际完成的逐条、删减及反例审读", "reviewed_count": 1},
  "uncertainty": [],
  "contract_fields": {},
  "status_labels": {}
}
```

| 字段 | 约束与判据 |
| --- | --- |
| `subject/relation/object` | 一项可判真假的关系。关系和方向见 `relations.json`；`other_reported` 额外要求 `relation_label`。别用“该方法”“该值”作脱离语境的实体。 |
| `polarity` | `affirmed` 或 `negated`。例如 `reports_no_difference` 自身已表达未检出差异，通常为 `affirmed`、`not_detected`。 |
| `modality` | `stated`（原文明确）、`qualified`（原文明确但受限定）、`hypothesized`（作者假设）、`not_detected`（未检出）、`inferred`（衍生推断）。 |
| `attribution` | `authors_result`、`authors_interpretation`、`cited_work` 或 `skill_inference`。后二者不得写成作者直接实验结果。 |
| `qualifiers` | 自定义键→原文口径字符串。保留能改变真假判断的条件：样品、地点、时间、基线、单位、编组、分母、效应区间、数据划分等。 |
| `support / evidence.role` | `direct` 首选。证据角色为 `direct`、`qualifier`、`context`、`inference`、`counterevidence`。`inference` 型必须写推理依据，`mixed` 需两类支持；推断置信最高只能是 `medium`。允许用多条短证据共同支持一条，但每段都必须定位，归并不能拼成假引文。 |
| `evidence.start` | 可省略；子串在同一块内重复时必填 Unicode 码点下标，从 0 起。不确定时在索引中查看全文，不能自动选第一次。 |
| `confidence` | `high`：原文直接、同一命题范围、关系方向和限定都可逐词对上；`medium`：需联合证据或归因复核但有明确支持；`low`：条件公开标出的解释性推断。不足以形成结论的材料进 `uncertainty`，不能仅打低分后当事实输出。 |
| `scope_coverage` | 一行一个用户目标范围；`covered`、`partial`、`unresolved`、`missing`。后三种进入输出不确定性。 |
| `uncertainty` | 按 `kind`、`detail`、`location`（可得时）说明未报告、冲突、推断、解析失败或需人工核验；区分源中没有和工具无法读取。 |

导出的 `assertions` 保留所有规范化断言。每份证据包含块 ID、原句、原始文件及 SHA-256、原文定位、开始/结束字符坐标（前闭后开）及来源字段位置。断言 ID 对主体、关系、客体、极性、模态、归因、范围和实质来源稳定。论文不同资产/版本分别保留。严格等同的断言归并且记录理由；同义改写、跨版本、相互冲突需 Agent 审查，不能按词相似度自动合并。每个纳米发表 ID 另对有效载荷作 SHA-256，可检查同一输出是否稳定，此 ID 不是国际 Trusty URI。

`result.json` 始终提供可重复审读的状态、来源、边界及变更记录。`case.output_contract` 可以是原字段列表、字段字典、`fields` 或 JSON Schema `properties`；脚本会检查字段保留、声明的基本 JSON 类型和枚举，不替代组织方嵌套 schema。常见字段 `nanopublications`、`claims`、`evidence`、`changes`、`change_records` 和 `output_files` 在出现于原契约时可自动生成。若要求具体结构，由 Agent 在 `contract_fields` 指定这些字段；若需要格式不同的 `sources`、`uncertainty`、`change_log` 等保留字段，使用 `export_field_overrides`，本工具的原始内容会同时保留到 `verified_context`。状态枚举不同时，写 `status_labels` 如 `{"success":"completed","partial":"partial","unable_to_determine":"undetermined"}`。每个案例以原契约定义为准，额外字段可拆为侧车时在符合契约的前提下保留。退出码 3 说明仍有必交项缺口，须查看 `review.json` 并修复，不能标记成功。

RDF 有四个命名图：Head 链接 assertion、provenance、publication info。Assertion 保存语言断言和限定字段，provenance 以 `prov:wasDerivedFrom` 串联证据和原始材料，publication info 记录本地产物生成工具及版本。局部关系使用自带词表和技能命名空间，不把未经对齐的文本冒充外部本体实体。正文提取结果的论文作者不会写成技能产物的创作者。
