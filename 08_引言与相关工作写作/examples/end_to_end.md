# 端到端合成示例

本页材料、作者、论文、结论和数值均为接口演示所用的虚构内容，不是官方案例、提交答案、基准结果或评分。

## 1. 一键物化完整示例

在 Skill 目录运行：

```bash
python -B scripts/pipeline.py demo \
  --work /tmp/intro-demo/work \
  --output /tmp/intro-demo/output
```

Windows 可换成 `--work .\demo-work --output .\demo-output`。命令会：

1. 创建两篇相关论文和一份本文稿件的合成输入；
2. 执行真实 `inspect`，生成五个来源块和保底 `result.json`；
3. 写入完整比较矩阵、空白—贡献图、正文句级证据图和审计稿；
4. 执行与正式流程相同的 `postwrite`、引用渲染、合同填充、文件写入和哈希复核；
5. 将产物实际写入指定 `output`，并额外运行领域门控正负回归。

## 2. 正式运行的等价步骤

```bash
python -B scripts/pipeline.py inspect --input input --work work --output output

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

python -B scripts/pipeline.py finalize --work work --output output
```

`demo` 使用内置的完整合成 fixture；正式案例必须由 Agent 阅读实际材料后生成四份规范工作文件，不得复制 fixture。

## 3. 合成输入内容

`p1.md`：

```text
A. Author and B. Author. Message Passing at Scale. NeurIPS 2024.

Graph networks use neighborhood aggregation; on graphs under 100 nodes, accuracy is preserved, but larger graphs are not evaluated.
```

`p2.md`：

```text
C. Author. Attention for Graphs. ICLR 2025.

Graph transformers use global attention; experiments on graphs under 100 nodes show stable accuracy, but larger graphs are not evaluated.
```

`own.md`：

```text
Section 3 describes our evaluation. Table 2 reports condition X on 1,000-node graphs; no other conditions are tested.
```

两项工作的限制相同，因而合成空白“所给研究未覆盖 100 节点以上的图评估”有共同证据；本文贡献只声称在条件 X 下评估 1,000 节点图，不推广到其他条件。

## 4. 示意最终稿

```markdown
## 研究背景 Background

Message-passing graph models have not been evaluated beyond 100-node graphs, leaving their scaling behavior unresolved. [1]

## 相关工作 Related Work

Message passing preserves accuracy on graphs under 100 nodes but omits larger graphs. [1]
Global attention shows stable accuracy at the same small scale and also omits larger graphs. [2]

## 研究空白 Research Gap

Taken together, these two studies support the author inference that graph-learning evaluation beyond 100 nodes remains uncovered. [1, 2]

## 本文贡献 Contributions

We evaluate condition X on 1,000-node graphs in Table 2; this result is limited to condition X.
```

内部 `[E#]`、`[R#]`、`[C#]` 已删除，`[W1]`、`[W2]` 已转换为数字引用。`references.md` 为：

```text
[1] A. Author and B. Author. Message Passing at Scale. NeurIPS, 2024.

[2] C. Author. Attention for Graphs. ICLR, 2025.
```

`result.json` 的关键状态示意为：

```json
{
  "case_id": "SYNTHETIC-EXAMPLE",
  "status": "success",
  "main_result": "populated with the rendered four-section draft",
  "output_contract": {"main_result": "", "draft": ""},
  "validation": {"passed": true, "blocking": []}
}
```

这里只展示字段含义；实际文件还包含真实来源位置、产物清单、变更记录和检查计数。

## 5. 负面注入与可复核行为

将 `E1.source_id` 和 `location` 改为 `p2.md`，但保留来自 `p1.md` 的短引，再运行 `finalize`：

- `domain_report.json` 出现 `claim_not_supported`；
- `validation_report.json.passed=false`；
- `result.json.status=partial`，而不是以真实短引存在为由通过；
- 命令退出码为 2，已有产物和错误原因仍保留。

其他回归注入包括：空语料、错误元数据年份、重复空白支持者、非本文贡献证据、把 1,000 改成 2,000、删除空白推导理由、只有标题没有正文、实质论断无锚点。详细覆盖可由 `python -B scripts/specialist.py --selftest` 直接复核。

## 6. 引用和语言变体

将矩阵的 `citation_style` 改为 `author-year` 或 `latex`，最终稿分别使用著者—年份或 `\cite{W#}`；LaTeX 模式另生成 `references.bib`。其他输出语言在 `evidence_map.section_headings` 中声明实际四个标题即可，审计锚点与原文短引不需要翻译。
