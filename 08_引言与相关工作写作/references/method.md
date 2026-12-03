# 引言与相关工作写作 — 领域方法与 schema

> 本文是 `SKILL.md` 的展开，供 Agent 在建立矩阵与草稿时按需加载。全部规则均可由 `scripts/specialist.py` 判定，不依赖主观打分。

## 1. 官方要求映射

| 四关注点 | 判定口径 | 对应检查 |
|-|-|-|
| 立得住 | 背景指向具体未解决问题；断言有锚点或明标作者判断；不出现空泛铺垫 | `draft.section.background`、`draft.no_generic_framing`、`draft.has_anchors` |
| 分得清 | 按问题/方法/技术路线分组，在同一维度比较结论、适用条件与局限；不是逐篇摘要拼接 | `matrix.grouping_basis`、`matrix.common_dimensions`、`work[*].*` |
| 说得实 | 空白由至少两项已引工作的共同限制推出，并说明本文如何填补 | `gap[*].supported_by_known`、`gap[*].limitation_traced`、`gap[*].addressed` |
| 对得上 | 贡献逐条对应方法/图表/结果；引用覆盖与元数据逐条可核；论断与所引文献一致 | `contribution[*].evidence_locator`、`anchor[*].quote_in_source`、`draft.anchors_resolve` |

**五要素**：主要方法路线、关键工作、近期进展、作者、年份、来源。前三项体现在 `route` 与 `works` 覆盖，后三项是每行的必填字段。

## 2. `related_work_matrix.json`

```json
{
  "grouping_basis": "method route: message-passing vs attention",
  "works": [
    {
      "work_id": "W1",
      "authors": "A. Author et al.",
      "year": "2024",
      "venue_source": "NeurIPS 2024",
      "route": "message passing",
      "problem": "large-graph scalability",
      "method": "neighbourhood aggregation",
      "data_or_setting": "graphs < 100 nodes",
      "conclusion": "accuracy holds at small scale",
      "limitation": "limited to small graphs under 100 nodes",
      "source_id": "p1.md",
      "quote": "Graph networks use message passing and are limited to small graphs under 100 nodes."
    }
  ]
}
```

约束：

- `grouping_basis` 必须写明分组所依据的维度，且该维度在多数行上有值。
- `works` 至少 2 行；`problem`、`method`、`data_or_setting`、`conclusion`、`limitation` 五个维度中至少 3 个在 ≥2 行上有值，否则视为摘要列表而非比较矩阵。
- `quote` 必须是材料中出现的原文短引（归一化空白后逐字比对），不能改写、拼凑或翻译后冒充原文。
- `authors` / `year` / `venue_source` 查不到时写 `unknown` 并把该行 `status` 标为 `unverified`，**不得猜测**。
- `limitation` 必须是该工作自己声明或材料明确记载的限制，不能由写作者替它推演。

## 3. `gap_and_contribution_map.json`

```json
{
  "gap_chain": [
    {
      "observed_limitation": "limited to small graphs under 100 nodes",
      "supported_by": ["W1", "W2"],
      "inferred_gap": "no evaluation on 1,000-node graphs without large labels",
      "addressed_by": "we evaluate condition X on 1,000-node graphs"
    }
  ],
  "contributions": [
    {
      "claim": "we evaluate 1,000-node graphs",
      "evidence_location": "Table 2",
      "source_id": "own.md",
      "scope_limit": "only condition X",
      "status": "reported"
    }
  ]
}
```

约束：

- 每条空白的 `supported_by` 至少 2 个已存在的 `work_id`；单个工作推不出「共同限制」。
- `observed_limitation` 必须能在被引用工作的 `limitation` 文本中追溯到，防止凭空造空白。
- `addressed_by` 必须说明本文的哪个动作填补该空白，不能只重复空白本身。
- 每条贡献的 `evidence_location` 必须指向具体方法、表、图、公式或结果位置；`scope_limit` 必须写明结论不适用的范围，防止夸大。
- `status` 为 `unverified` / `blocked` 的贡献可豁免证据硬要求，但必须同时出现在 `uncertainty` 中。

## 4. `evidence_map.json`

```json
{
  "anchors": [
    {
      "anchor_id": "E1",
      "claim": "graph methods are limited to small graphs",
      "source_id": "p1.md",
      "paragraph_id": "p0001",
      "location": "p1.md:p0001",
      "quote": "Graph networks use message passing and are limited to small graphs under 100 nodes.",
      "status": "reported"
    }
  ]
}
```

约束：

- 至少 3 条锚点，覆盖背景、相关工作、贡献三类论断。
- `status` 允许 `reported` / `inferred` / `not_reported` / `conflict` / `unverified` / `partial` / `success` / `blocked`。
- `inferred` 必须在文本中显式为作者判断，不能冒充原文结论。
- 草稿里的 `[W#]` 指向矩阵行，`[E#]` 指向锚点；任何未解析的标记都按 `anchorless` 阻断。

## 5. `introduction_draft.md`

必须包含四个带标题的部分，顺序为：

1. **研究背景** — 领域脉络 → 具体未解决问题 → 为什么现在值得做
2. **相关工作** — 按 `grouping_basis` 分组比较，同一维度对照，指出各组结论与适用条件
3. **研究空白** — 复述 `gap_chain`，说明由哪些工作的哪些限制推出
4. **本文贡献** — 逐条对应 `contributions`，每条给出证据位置与适用范围

写作禁令：

- 禁止「近年来受到广泛关注」「具有重要意义」等空转铺垫。
- 禁止无证据的「首次」「首创」「显著优于」「全面超越」；若确需使用，必须紧邻 `[W#]`/`[E#]` 锚点并给出可核证据。
- 禁止把「引用存在」当成「引用支持该论断」——这是高星学术 Skill 反复强调的 L3 缺口。
- 禁止改写数值、单位、否定词、条件范围；引语必须逐字保留。

## 6. 阻断码字典

| code | 触发条件 | 应回到哪一步 |
|-|-|-|
| `incomplete_schema` | 矩阵行、空白链、贡献或锚点缺任一必填字段 | 第 3/4/6 步 补齐字段 |
| `anchorless` | 论断无锚点，或草稿里的 `[W#]`/`[E#]` 无法解析 | 第 6 步 证据回链 |
| `claim_not_supported` | 短引不在真实材料里，或短引不能支撑论断 | 第 3/6 步 重读原文 |
| `fabricated_reference` | `source_id` / `work_id` 在材料里找不到 | 第 3 步 矩阵 |
| `gap_not_derived` | 空白未由 ≥2 项已引工作的限制推出 | 第 4 步 空白链 |
| `contribution_unbacked` | 贡献无证据位置、无适用范围、或无证据的夸大 | 第 4/5 步 |
| `generic_framing` | 空泛铺垫或无证据夸大词 | 第 5 步 草稿 |
| `metadata_mismatch` | 作者/年份/来源缺失或与材料不符且未标 `unverified` | 第 3 步 矩阵 |
| `missing_section` | 四部分缺一 | 第 5 步 草稿 |

## 7. 已知限制

- 脚本是确定性校验器，不代替 Agent 的科研阅读与写作判断。
- PDF 文字层依赖平台预装的 PyMuPDF / `pdftotext`；扫描件需平台 OCR，否则相关块标 `unverified`。
- 不联网核验 DOI 或外部元数据；无法核验的元数据一律标 `unverified`。
- 本地门控通过 ≠ 官方得分；`validation` 字段只记录本地检查，不得被表述为评分结果。
