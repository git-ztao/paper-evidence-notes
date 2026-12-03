# Paired no-Skill vs Skill benchmark protocol

## 1. Purpose and evidentiary boundary

Use this protocol to evaluate whether the introduction/related-work Skill improves real manuscript-drafting work under controlled conditions. The benchmark is paired: the same case and repetition number provide a no-Skill baseline run and a Skill run. Preserve all run-level observations; do not report only averages.

The runner measures process outcomes and aggregates semantic ratings supplied by blinded, independent assessors. It **does not infer writing quality from exit codes, validation gates, token counts, or its own text analysis**, and it does not create an official or composite quality score. Gate pass rate is explicitly a **non-circular process metric only**: it describes whether a declared artifact gate passed, not whether the introduction is good. Do not call a result an official score, certification, leaderboard result, or demonstrated quality gain unless the claim is supported by the real-case design and blinded semantic evidence below.

A synthetic harness test is a software test only. It can establish that commands execute, artifacts are captured, aggregation arithmetic works, and failure exits propagate. Even if synthetic Skill outputs receive higher numbers, that is **not actual quality-gain evidence**. Actual quality-gain evidence requires real cases, matched execution conditions, repeated paired runs, and independent blinded semantic assessment.

## 2. Preregister the comparison

Before running, freeze:

- the research question, target manuscript/task population, and inclusion/exclusion criteria for cases;
- the exact baseline and Skill prompts/instructions and the Skill version or commit;
- the primary criteria, assessor rubric, analysis plan, and treatment of failed or missing runs;
- the repetition count (three paired repetitions per case), output location, and config record;
- the ablation conditions and contrasts if an ablation is planned.

Do not tune prompts on the evaluation cases and then report the same cases as confirmatory evidence. Keep development/tuning cases separate from held-out evaluation cases. Record any deviations before unblinding assessments.

## 3. Hold inputs and execution conditions identical

Within each pair, the **only intended difference is the condition** (no-Skill versus Skill). Both conditions must receive:

1. identical case files and source/evidence inputs, with the same access permissions;
2. the same model and model version, endpoint/serving configuration where relevant, and decoding settings;
3. the same tools, tool versions, retrieval/index contents, network permissions, and environment, apart from Skill-specific instructions/artifacts;
4. the same token, time, request, retry, and cost budgets and stopping policy;
5. equivalent hardware/resource allocation and cache/warm-up policy.

Do not silently give the Skill condition extra retrieval, manual edits, retries, context, or time. If the Skill itself invokes a defined tool as part of the intervention, preregister that fact and apply the same tool availability and budgets to both conditions. The optional `--config` object records metadata; it does **not** verify or enforce equivalence. Record at least:

```json
{
  "model": "provider/model-name",
  "version": "dated-model-or-serving-version",
  "decoding": {"temperature": 0.0, "top_p": 1.0, "seed": 123},
  "tools": [{"name": "tool-name", "version": "version-or-digest"}],
  "budgets": {"max_requests": 10, "max_input_tokens": 100000, "max_output_tokens": 12000, "max_wall_seconds": 1800}
}
```

Also retain the exact command templates, Skill version, case digest/manifest, dependency environment, and relevant infrastructure details outside the assessor packet. If any matching requirement cannot be met, label the comparison exploratory and report the mismatch rather than making a causal claim.

## 4. Run three paired repetitions

Use three repetitions per condition for each case (`--runs 3`, the default). A repetition is a pair, not three runs total. Each condition executes in a separate clean directory with its own `work` and `output` directories. The case directory must be treated as read-only; outputs must not be written into it.

The runner alternates order: baseline then Skill in odd repetitions, Skill then baseline in even repetitions. With three repetitions, baseline-first occurs twice; report this unavoidable imbalance. Where practical across several cases, also counterbalance which cases receive each starting order and record scheduling, machine load, and cache state. Run IDs and slots do not reveal condition, but `benchmark.json` and command/log files do; keep those away from assessors.

Example:

```console
python -B scripts/benchmark.py run \
  --case-dir /data/cases/case-001 \
  --baseline-command 'agent --input "{case_dir}" --output "{output_dir}" --work "{work_dir}"' \
  --skill-command 'agent --skill ./skill --input "{case_dir}" --output "{output_dir}" --work "{work_dir}"' \
  --runs 3 \
  --config @benchmark-config.json \
  --output results/case-001
```

Supported placeholders are `{case_dir}`, `{output_dir}`, `{work_dir}`, and `{run_dir}`. Commands execute through the platform shell with `work_dir` as the current directory. Quote placeholders as needed for paths containing spaces. The output directory must be absent or empty; the runner does not delete or reuse a nonempty result directory.

Each command should write final artifacts under `output_dir`. It may additionally write:

- `output_dir/result.json`, with a top-level `status` and optional `validation.passed` boolean;
- `output_dir/usage.json`, with any of `model_requests`, `input_tokens`, `output_tokens`, `retries`, and `manual_corrections` as finite nonnegative numbers.

Example `result.json`:

```json
{"status": "success", "validation": {"passed": true}}
```

Example `usage.json`:

```json
{"model_requests": 4, "input_tokens": 52310, "output_tokens": 8200, "retries": 1, "manual_corrections": 0}
```

Missing usage fields remain missing and are never imputed as zero. Missing `result.json` does not automatically fail an otherwise zero-exit run. A present but malformed result, an unrecognized/non-success status, a launch error, or a nonzero exit makes the run unsuccessful. Validation pass rate uses all runs as its denominator, so missing/nonboolean gate values count as not passed; the report also gives the missing count. Setup errors exit with status 2. Execution failures are recorded, remaining pairs continue, outputs are written, and the process exits with status 1.

## 5. Capture process outcomes, failures, and variance

For every run, retain case/pair/repetition IDs, opaque run ID, condition, rendered command, timestamps, wall time, exit code, UTF-8 text stdout/stderr paths, parsed status/gate/usage, warnings, and success/failure. Keep failed and partial runs in the denominator according to the preregistered metric definitions; do not silently discard them.

For each condition report:

- execution success rate and all failure modes;
- gate pass rate, always labeled **non-circular process metric only**;
- wall-time mean, sample standard deviation, minimum, and maximum;
- request/token/retry/manual-correction means and totals with availability counts;
- blind criterion means, sample standard deviations, ranges, and observation counts.

Inspect pair-level Skill-minus-baseline differences alongside condition summaries. With only three repetitions, uncertainty is substantial: show raw pairs, variance, and failures, avoid overinterpreting small differences, and do not convert descriptive differences into unsupported significance claims. If inferential analysis is later preregistered, use a method appropriate to paired, clustered observations (cases and repeated assessors), and report assumptions and interval estimates.

The command returns structured JSON on stdout/stderr and writes `benchmark.json`. Without assessments it also writes `scorecard-template.json`; a template is not evidence.

## 6. Require blinded, independent semantic assessment

Use at least two independent assessors per evaluated run for claims intended as quality evidence. Assessors must not have executed the runs, must assess each artifact independently before discussion, and must be blinded to condition, run order, model usage, gate outcome, commands, logs, and other assessors' scores. Give them the same source materials and rubric, plus anonymized output artifacts only. Randomize artifact presentation order per assessor. Do not give them `benchmark.json`, condition-bearing paths, or stdout/stderr. Record assessor expertise and any unavoidable unblinding.

Score every criterion on the same preregistered 1–5 scale:

1. **seriously deficient**: pervasive errors or missing required substance;
2. **weak**: major problems requiring substantial rewriting;
3. **adequate**: usable but with important, identifiable weaknesses;
4. **strong**: minor problems only, with most claims and structure well handled;
5. **excellent**: consistently precise, complete, well supported, and publication-ready apart from copyediting.

Apply that scale independently to each dimension:

- **fidelity**: accurate representation of source papers and the manuscript's actual methods/results, without invented facts;
- **metadata**: correctness and completeness of bibliographic metadata and source identity;
- **gap_validity**: gaps follow from evidence, are specific, and are not straw-man or unsupported novelty claims;
- **contribution_support**: stated contributions are warranted by the manuscript and linked to the established gap;
- **organization**: coherent related-work synthesis, logical progression, transitions, and appropriate scope;
- **citation_coverage**: relevant and representative sources are covered without material omissions or irrelevant padding;
- **language_style**: clear, concise, scholarly prose with appropriate hedging and minimal repetition.

Criterion scores are descriptive semantic measurements, not outputs of the validation gate. Do not replace assessor judgment with string similarity, citation counts, an LLM judging its own unblinded output, or an unvalidated automatic metric. If LLM-assisted assessment is used, preregister and validate it, keep it blinded and independent, and disclose it as a limitation.

`--blind-assessments` accepts a JSON list. Scores may be nested under `scores` (preferred) or placed at the top level. One object represents one assessor's assessment of one run; duplicate run/assessor pairs and unknown run IDs are rejected.

```json
[
  {
    "run_id": "run-001-a",
    "assessor": "assessor-A",
    "scores": {
      "fidelity": 4,
      "metadata": 5,
      "gap_validity": 3,
      "contribution_support": 4,
      "organization": 4,
      "citation_coverage": 3,
      "language_style": 4
    },
    "notes": "Gap is plausible but too broad in paragraph three."
  }
]
```

Generate the blank template first, duplicate entries for all assessors, and collect completed assessments without revealing condition. Only after assessment is locked should the coordinator join scores to condition using run IDs. For the normal post-hoc workflow, run `python -B scripts/benchmark.py aggregate --benchmark results/case-001/benchmark.json --blind-assessments locked-assessments.json`; this updates the existing report's condition and pair aggregates **without rerunning either command** and preserves the original run records. `run --blind-assessments` is also available when a locked assessment list legitimately belongs to the planned execution, but never rerun agents merely to attach scores from earlier artifacts. The report retains criterion-level means and pair-level same-assessor Skill-minus-baseline deltas; it deliberately computes no composite score. Report inter-assessor disagreement and missing assessments rather than hiding them in a mean.

## 7. Ablation design

Run a four-condition ablation with the same case set, matched model/tools/budgets, three paired repetitions, clean directories, counterbalancing, and blinded assessment:

| Condition | Enabled intervention | Purpose |
|---|---|---|
| **no-Skill** | Baseline instructions/workflow; no evidence matrix, gap module, or evidence graph | Reference condition |
| **matrix-only** | Evidence/source matrix only; no explicit gap reasoning and no evidence graph | Tests structured source extraction/synthesis alone |
| **matrix+gap** | Evidence matrix plus explicit gap identification/validation; no evidence graph | Tests the incremental value of gap reasoning |
| **full evidence graph** | Complete Skill: matrix, validated gap, and full evidence graph | Tests the complete intervention |

Keep total budgets and tools matched across all four conditions; an ablation may not consume extra retries or tokens merely because it has more modules. Use the same frozen instructions except for the module(s) being ablated. Run every condition on every case/repetition, counterbalance execution order across the four conditions where practical, and blind assessors to all condition labels. Extend the same raw-record schema rather than treating the two-condition CLI output as a four-arm inferential analysis.

Preregister the incremental contrasts: matrix-only minus no-Skill, matrix+gap minus matrix-only, and full evidence graph minus matrix+gap; also report full evidence graph minus no-Skill. Show criterion-level pair differences, failures, wall time, and resource use for each contrast. Do not attribute an effect to the evidence graph if the matrix+gap and full conditions differ in prompts, tools, budgets, or inputs beyond the graph module.

## 8. Claims checklist

Before reporting, verify:

- [ ] Real held-out cases are distinguished from synthetic harness tests.
- [ ] Inputs, model/version/decoding, tools, and budgets were identical within pairs.
- [ ] Three repetitions per condition and execution-order balance/imbalance are reported.
- [ ] All failures, missing usage, missing assessments, and variance are visible.
- [ ] Semantic ratings came from independent assessors blinded to condition and process outcomes.
- [ ] Gate pass rate is labeled only as a non-circular process metric.
- [ ] Raw paired records and criterion-level results accompany means.
- [ ] No official, composite, or automatically fabricated quality score is claimed.
- [ ] Ablation contrasts, if reported, follow the four-condition design above.
- [ ] Conclusions are limited to the tested cases, models, budgets, and assessors.
