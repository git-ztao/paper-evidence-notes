# 领域方法、数据模式与判定边界

版本：3.0.0。本文展开 `SKILL.md` 的数据结构。脚本可判定字段类型、来源内短引、位置、交叉引用、章节覆盖、数值保留和未决状态；**语义支持、文献代表性、空白合理性与学术表达仍须由 Agent/研究者阅读原文判断**。不得把 `passed=true` 解释为这些语义问题已经自动证明。

## 1. 证据单位与内部标记

`source_blocks.json` 是由 `inspect` 生成的唯一位置索引：

```json
{
  "source_id": "paper.md",
  "paragraph_id": "p0002",
  "location": "paper.md:p0002",
  "page": 1,
  "section": "",
  "text": "Original paragraph text.",
  "char_start": null,
  "char_end": null
}
```

`paragraph_id` 在同一来源内连续且唯一，PDF 跨页不会重新从 `p0001` 开始。`page` 是解析页序号；没有原始页码依据时不得把段落号写成论文页码。所有短引采用去空白后包含匹配，但匹配范围仅限所声明的 `(source_id, paragraph_id)`，不能跨来源或跨段。

审计稿使用四类标记：

| 标记 | 指向 | 最终稿处理 |
|-|-|-|
| `[W1]` | `matrix.works` | 渲染为 `[1]`、`(Author, Year)` 或 `\cite{W1}` |
| `[E1]` | `evidence.anchors` | 删除，仅保留审计稿 |
| `[R1]` | `gap_chain` | 删除，仅保留审计稿 |
| `[C1]` | `contributions` | 删除，仅保留审计稿 |

各 ID 必须分别匹配 `W\d+`、`E\d+`、`R\d+`、`C\d+`，分组 ID 匹配 `G\d+`。命名空间不能混用，避免渲染时把工作引用误删为审计标记。

## 2. `related_work_matrix.json`

### 2.1 顶层结构

```json
{
  "grouping_basis": "method route under the same evaluation setting",
  "citation_style": "numeric",
  "groups": [],
  "works": [],
  "coverage": {
    "corpus_scope": "all supplied related papers; exclusions listed below",
    "key_work_ids": ["W1", "W2"],
    "recent_work_ids": ["W2"],
    "excluded": [{"source_id": "supplement.md", "reason": "not an independent related study"}]
  }
}
```

`citation_style` 只允许 `numeric`、`author-year`、`latex`。目标格式未知时选 `numeric`，不伪称满足特定期刊样式。

`groups` 至少两个；每组字段为：

```json
{
  "group_id": "G1",
  "label": "message passing",
  "work_ids": ["W1"],
  "comparison": "what is compared on the same dimension",
  "tradeoff": "the condition-specific advantage and cost"
}
```

每个 `work_id` 必须恰好出现在一个组。材料不足以形成两个组时不得编造分组，保留实际结构并接受 `partial`。

### 2.2 工作行

```json
{
  "work_id": "W1",
  "title": "Original title",
  "authors": "A. Author and B. Author",
  "year": "2024",
  "venue_source": "Journal or conference",
  "doi_or_url": "not supplied",
  "route": "method route",
  "problem": "specific problem setting",
  "method": "method summary",
  "data_or_setting": "dataset, sample, or evaluation conditions",
  "conclusion": "faithful conclusion paraphrase",
  "limitation": "faithful limitation paraphrase",
  "source_id": "paper.md",
  "paragraph_id": "p0002",
  "location": "paper.md:p0002",
  "quote": "Original method/problem paragraph.",
  "metadata_paragraph_id": "p0001",
  "metadata_quote": "A. Author and B. Author. Original title. Journal or conference 2024.",
  "conclusion_paragraph_id": "p0002",
  "conclusion_quote": "Original conclusion sentence.",
  "limitation_paragraph_id": "p0002",
  "limitation_quote": "Original limitation sentence.",
  "status": "reported"
}
```

必填规则：

- 所有工作行字段必须是非空 JSON 字符串；列表或字典不能冒充作者、期刊等标量。`work_id` 必须匹配 `W\d+`。
- `title`、`authors`、`year`、`venue_source` 不能用 `unknown` 冒充已核验值。确实查不到时将 `status=unverified`，给出 `uncertainty_id`，最终降级。
- `metadata_quote` 必须含完整题名段、作者、来源和精确四位年份；提供的 DOI/URL 必须是该元数据短引中的完整标识符令牌，不能只写形式正确的标识符或用已有 DOI 的前缀。
- `quote`、`conclusion_quote`、`limitation_quote` 分别支持方法/问题、结论与限制。一个段落可以同时承担多种证据，但必须真实包含对应内容。
- `conclusion` 和 `limitation` 中出现的阿拉伯数值必须能在各自短引中找到。该检查防止数值篡改，但不替代单位、否定和语义核查。
- `limitation` 若并非原文明确报告，只能以作者推论写入空白推导，不得伪装为原作者自述。

`coverage.key_work_ids` 和 `recent_work_ids` 必须指向矩阵行。“近期”相对于所给语料和任务时间界定，不根据模型常识补充材料外文献。脚本只能检查这些 ID 是否存在，不能证明选择具有代表性。

论文身份由规范化 DOI 判定；未提供 DOI 时使用完整题名、作者和年份组合，不因文件改名或跨文件复制而形成新身份。同一论文复制成不同 `work_id` 会触发 `duplicate_paper`，也不能作为两个独立空白支持者。

## 3. `gap_and_contribution_map.json`

### 3.1 空白链

```json
{
  "gap_chain": [
    {
      "gap_id": "R1",
      "gap_type": "shared_limitation",
      "observed_limitation": "the common observed boundary",
      "supported_by": [
        {
          "work_id": "W1",
          "paragraph_id": "p0002",
          "limitation_quote": "The exact W1 limitation_quote."
        },
        {
          "work_id": "W2",
          "paragraph_id": "p0004",
          "limitation_quote": "The exact W2 limitation_quote."
        }
      ],
      "inference_rationale": "why these observations jointly support this gap",
      "inferred_gap": "a bounded author inference",
      "addressed_by": "C1",
      "scope_limit": "only the supplied studies and setting",
      "status": "inferred"
    }
  ],
  "contributions": []
}
```

| `gap_type` | 最少不同支持者 | 表述边界 |
|-|-|-|
| `shared_limitation` | 2 | 可以写共同限制，但不能扩大到未覆盖领域 |
| `single_limitation` | 1 | 只能写该研究/路线的具体缺口 |
| `conflicting_findings` | 2 | 保留冲突条件和两种结论，不静默合并 |
| `uncovered_setting` | 2 | 说明未覆盖场景及证据范围 |

每个支持者必须与矩阵中同一工作的 `limitation_paragraph_id`、`limitation_quote` 完全一致。重复同一个 `work_id` 或同一论文身份不算两个支持者。`addressed_by` 必须是实际贡献 ID，不能用“本文解决这一重要空白”之类的空泛文字代替。空白与贡献必须双向一一对应：不允许无空白的孤立贡献，也不允许多个空白默认共用同一贡献。

### 3.2 贡献

```json
{
  "contribution_id": "C1",
  "claim": "we evaluate condition X on 1,000-node graphs",
  "evidence_location": "Table 2",
  "source_id": "own.md",
  "paragraph_id": "p0001",
  "location": "own.md:p0001",
  "quote": "Table 2 reports condition X on 1,000-node graphs; no other conditions are tested.",
  "scope_limit": "only condition X",
  "result_type": "experiment",
  "status": "reported"
}
```

`result_type` 为 `method`、`experiment`、`theoretical`、`resource`。贡献来源必须在 `evidence_map.source_roles` 中登记为 `own_work`；相关论文中的同名方法或更好结果不能作为本文贡献。`evidence_location` 必须实际出现在本文短引、来源章节或位置字段中，`Table 999` 这类只有形式没有证据的定位不能通过。

## 4. `evidence_map.json`

```json
{
  "source_roles": {
    "paper.md": "related_work",
    "own.md": "own_work"
  },
  "section_headings": {
    "background": "研究背景 Background",
    "related_work": "相关工作 Related Work",
    "gap": "研究空白 Research Gap",
    "contribution": "本文贡献 Contributions"
  },
  "uncertainties": [
    {"uncertainty_id": "U1", "reason": "specific missing/conflicting evidence", "affected_ids": ["W2"],
     "severity": "blocking", "resolved": false}
  ],
  "anchors": []
}
```

`section_headings` 是语言适配接口。英文、中文或其他语言均可填写实际二级标题；正文语言可以切换，原文短引不得翻译后冒充原文。

每个章节至少一条锚点：

```json
{
  "anchor_id": "E1",
  "claim_id": "CL1",
  "section": "background",
  "claim": "the atomic assertion supported by the quote",
  "draft_sentence": "The complete sentence exactly as it occurs in the section. [W1][E1]",
  "source_id": "paper.md",
  "paragraph_id": "p0002",
  "location": "paper.md:p0002",
  "quote": "The exact supporting span in that paragraph.",
  "status": "reported"
}
```

`section` 只能为 `background`、`related_work`、`gap`、`contribution`。`draft_sentence` 必须逐字位于所声明章节，并含对应 `[E#]`。`claim` 中的数值必须存在于短引。`claim_id` 用于稳定引用论断，脚本额外要求 `anchor_id` 唯一。

状态允许 `reported`、`inferred`、`not_reported`、`conflict`、`unverified`、`partial`、`blocked`。后五种均为未决状态：必须有 `uncertainty_id`，对应记录必须存在于 `uncertainties`，总体不得为 `success`。`inferred` 是有依据的作者推论，可以在正文中保留，但措辞必须明确其推论属性。

`uncertainties` 中独立存在的记录也参与状态判定。`severity=blocking` 且 `resolved=false` 会阻断成功；缺省值即为这一组合。仅信息性记录可写 `severity=info`、`resolved=true`。所有记录均传播到 `result.json`，不能只留在工作区。

## 5. 正文检查

审计稿必须按 `background → related_work → gap → contribution` 顺序包含四个二级标题。脚本检查：

- 每章有实质内容，相关工作时间长度要求更高；只有标题不能通过。
- 每个实质论断句有相邻 `[E#]`，并与该锚点的完整 `draft_sentence` 一致；句内数值直接与该句证据及相邻工作短引核对，不能只校验独立 `claim` 字段。
- 所有标记可解析，所有矩阵工作进入相关工作，所有空白与贡献进入对应章节。
- 背景有外部证据，相关工作有 `W#`，空白有 `R#`，贡献有 `C#`。
- 重复句子、缺失章节、错序和悬空锚点被阻断。
- 空泛铺垫若确需保留，必须在同句有具体来源与实质内容；否则触发 `generic_framing`。
- “首次/首创”等同句需要本文证据与相关工作引用；“显著优于”等同句需要本文结果证据。远处存在一条引用不算。

这些规则用于防止无引论断和形式化拼接，不能替代对段落衔接、比较深度和语言质量的人工盲评。

## 6. 阻断码

| code | 含义 |
|-|-|
| `missing_corpus` | 没有可读证据块，或试图在空语料上通过校验 |
| `incomplete_schema` | 缺字段、类型错误、非法枚举或未决项缺少 ID |
| `evidence_locator_mismatch` | 来源段落或 `location` 不存在/不一致 |
| `claim_not_supported` | 短引不在声明的来源段落内；语义支持仍需复核 |
| `metadata_mismatch` | 元数据未知、题名/年份不在元数据短引中 |
| `numeric_mismatch` | 转述包含证据短引没有的数值 |
| `duplicate_id` | 工作、空白、贡献或锚点 ID 重复 |
| `duplicate_paper` | 同一论文复制为多个工作，用于满足文献数、分组或独立支持者要求 |
| `grouping_mismatch` | 工作未分组、重复分组或分组引用不存在的工作 |
| `incomplete_coverage` | 文献数、分组、关键/近期工作或正文文献覆盖不足 |
| `gap_not_derived` | 支持者不足/重复、限制证据不一致或贡献链接不存在 |
| `contribution_unbacked` | 非本文证据、图表位置不存在或夸大缺少邻近证据 |
| `anchorless` | 论断、章节或证据句缺少相邻可解析锚点 |
| `missing_section` / `section_order` | 四部分缺失、内容过短或顺序错误 |
| `repeated_content` | 以重复句子填充篇幅 |
| `generic_framing` | 无具体证据的空泛铺垫 |
| `unresolved_status` | 未决条目试图进入 `success` |
| `unsupported_citation_style` | 引用格式不是三种受支持格式之一 |

## 7. 已知限制

- 不联网验证 DOI 或外部数据库；输入未提供的标识符写 `not supplied`。
- PDF 扫描件需要环境已有 OCR；脚本不会假装完成 OCR。DOCX 支持正文段落，不保证复杂文本框、批注或公式完整。
- 数值集合检查不识别所有单位换算、文字数字、上下标和数学语义。
- `benchmark.py` 只汇总真实运行与外部盲评，不自动给出科研写作质量分。
