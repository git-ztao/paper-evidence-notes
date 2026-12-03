# 端到端调用示例（合成，非正式案例结果）

> 本页所有材料、作者、数据、结论均为**编造的合成示例**，用于说明接口与流程。
> 不是官方案例输入、不是提交答案、不是分数、不是基准结果。

## 1. 合成输入

```
input/
  case.json   {"case_id":"SYNTHETIC-EXAMPLE","output_contract":{"main_result":""}}
  task.md     SYNTHETIC EXAMPLE ONLY. Write background, related work, gap, contributions.
  p1.md       Graph networks use message passing and are limited to small graphs under 100 nodes.
  p2.md       Transformer encoders scale to long sequences but require large labelled datasets.
  own.md      Our method evaluates condition X on Table 2 with 1,000-node graphs.
```

## 2. 调用方式

```bash
python -B scripts/pipeline.py inspect \
  --input input --work work --output output
# -> work/{manifest.json,source_blocks.json,task.md,case.json}
# -> output/result.json  (status=partial，诚实保底结果)

# 在 work/ 写入 related_work_matrix.json、gap_and_contribution_map.json、
#           evidence_map.json、introduction_draft.md
python -B scripts/specialist.py prewrite \
  --matrix work/related_work_matrix.json \
  --blocks work/source_blocks.json \
  --report work/gate_prewrite.json

python -B scripts/specialist.py postwrite \
  --matrix work/related_work_matrix.json \
  --gap-map work/gap_and_contribution_map.json \
  --evidence work/evidence_map.json \
  --draft work/introduction_draft.md \
  --blocks work/source_blocks.json \
  --report work/gate_postwrite.json

# 在 work/draft.json 放入 items 与 artifacts 后
python -B scripts/pipeline.py validate  --draft work/draft.json --work work --output output
python -B scripts/pipeline.py finalize  --draft work/draft.json --work work --output output
```

不想手工构造这些文件时，直接跑 `python -B scripts/pipeline.py demo`，它会在临时目录完成同样的全流程并附带负面注入。

## 3. 示意输出（合成）

```
output/
  result.json                      status=success, 保留 output_contract 原字段与 case_id
  introduction_draft.md            研究背景 / 相关工作 / 研究空白 / 本文贡献 四部分
  related_work_matrix.json         W1 (message passing) vs W2 (attention)，5 维度比较
  gap_and_contribution_map.json    共同限制 -> 空白 -> 本文动作；贡献 -> Table 2
  evidence_map.json                E1/E2/E3，短引逐字来自 p1.md / p2.md / own.md
  validation_report.json           本地 schema + 证据检查
  domain_report.json               postwrite 门控报告，blocking=[]
```

`result.json` 关键字段示意：

```json
{
  "case_id": "SYNTHETIC-EXAMPLE",
  "domain": "introduction-related-work",
  "status": "success",
  "main_result": "",
  "sources": [{"source_id": "p1.md", "paragraph_id": "p0001", "location": "p1.md:p0001"}],
  "uncertainty": ["SYNTHETIC EXAMPLE ONLY - no official case material was used."],
  "change_records": [{"step": "selftest", "action": "synthetic end-to-end walkthrough", "result": "success"}],
  "artifacts": ["introduction_draft.md", "related_work_matrix.json",
                "gap_and_contribution_map.json", "evidence_map.json", "result.json"],
  "validation": {"passed": true, "check_count": 60, "blocking": [],
                 "note": "Local check only; not an official score."},
  "output_contract": {"main_result": ""}
}
```

## 4. 负面注入示意

把 `evidence_map.json` 中 `E1.quote` 改成一句材料里不存在的话，重跑 `finalize`：

- `domain_report.json` 出现 `{"code": "claim_not_supported", ...}`
- `validation_report.json` 的 `passed=false`
- `result.json` 的 `status` 自动从 `success` 降级为 `partial`
- `uncertainty` 追加降级原因
- 进程退出码仍为 0，五份产物仍完整写出

同理，注入「In recent years this topic has attracted increasing attention」会触发 `generic_framing`；把 `gap_chain[0].supported_by` 缩到单个工作会触发 `gap_not_derived`。

这些演练只用于证明门控有效，不代表官方评分。
