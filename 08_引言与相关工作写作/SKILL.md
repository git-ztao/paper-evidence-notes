---
name: introduction-related-work
description: 写或校对学术论文的引言与相关工作章节：按问题设定、方法路线、数据与评价方式建立分组比较矩阵，从已引工作的共同限制推导研究空白，把贡献逐条绑定到正文方法、图表或结果证据，并让每条关键论断都能回链到原文短引。当用户要求写引言、组织相关工作、推导研究空白、核对贡献表述、审查引用覆盖，或需要判断某句论断是否被所引文献支持时使用。
---

# 引言与相关工作写作

官方赛题：`product-arena-04-4b82ad21`（写作08 ｜ 引言与相关工作写作）。
核心抓手：**比较矩阵与空白推导链**。

## 1. 适用与不适用

适用：给定一组真实科研材料和任务说明，产出可直接进论文的引言与相关工作草稿，并附可独立复核的证据链。

不适用：翻译、语言润色、参考文献格式转换、LaTeX 编译、凭空补写文献。没有可读材料时，本技能只产出诚实的 `partial`/`blocked` 结果，不生成虚构内容。

## 2. 赛题四关注点与交付物对齐

| 关注点 | 必须做到 | 落地位置 |
|-|-|-|
| 立得住 | 背景指向真实研究脉络与具体未解决问题；断言有锚点或标为作者判断 | `introduction_draft.md` 的「研究背景」+ `evidence_map.json` |
| 分得清 | 相关工作按问题/方法/技术路线分组，在**同一维度**上比较结论、适用条件与局限 | `related_work_matrix.json`（含 `grouping_basis` 与逐行维度） |
| 说得实 | 研究空白由已引工作的**共同限制**推出，并说明本文如何填补 | `gap_and_contribution_map.json` 的 `gap_chain` |
| 对得上 | 贡献与实际方法、图表、结果一一对应；引用覆盖与元数据逐条可核 | `gap_and_contribution_map.json` 的 `contributions` + `evidence_map.json` |

五要素（主要方法路线、关键工作、近期进展、作者、年份、来源）必须体现在矩阵行里。

## 3. 运行前检查

- 原始输入固定为 `/input/case.json`、`/input/task.md` 及 `/input` 下的材料文件；工作目录 `/app/work`；最终产物 `/app/output`。
- 只使用 Python 3.9+ 标准库；脚本不联网、不调用外部 API、不写 `/app/submission`。
- 一切路径都可由命令行参数覆盖，便于本地复跑与自检。

## 4. 工作流（按顺序，不要跳步）

1. **盘点并立即落盘**
   `python scripts/pipeline.py inspect --input /input --work /app/work --output /app/output`
   该步索引真实材料，写出 `/app/work/manifest.json`、`source_blocks.json`、`task.md`，并在 `/app/output/result.json` 写入诚实的 `partial` 初稿。任何后续步骤失败，这个初稿都保留。

2. **读实际材料**
   读 `/app/work/manifest.json`、`source_blocks.json`、`task.md` 与 `/input/case.json`。逐段读内容，禁止用文件名、题目标签或示例代替阅读。需要 PDF 版面/OCR 时调用平台预装工具；读不到就把相关块标 `unverified` 或 `blocked`。

3. **建立比较矩阵**（预写作门控）
   在 `/app/work/related_work_matrix.json` 写出 `grouping_basis` 与 `works`。每行必填：`work_id`、`authors`、`year`、`venue_source`、`route`、`problem`、`method`、`data_or_setting`、`conclusion`、`limitation`、`source_id`、`quote`。`quote` 必须是材料里的原文短引。
   运行 `python scripts/specialist.py prewrite --matrix /app/work/related_work_matrix.json --blocks /app/work/source_blocks.json --report /app/work/gate_prewrite.json`。
   门控不通过就补齐或降级，不要带着残缺矩阵往下写。

4. **推导空白与贡献**
   在 `/app/work/gap_and_contribution_map.json` 写 `gap_chain` 与 `contributions`。每个空白必须写明 `observed_limitation`（来自哪些工作的 `limitation`）、`supported_by`（至少两个 `work_id`）、`inferred_gap`、`addressed_by`。每条贡献必须写 `claim`、`evidence_location`、`source_id`、`scope_limit`。

5. **写引言草稿**
   在 `/app/work/introduction_draft.md` 写四段：**研究背景 / 相关工作 / 研究空白 / 本文贡献**，彼此承接。每条关键论断后挂 `[W#]` 或 `[E#]` 形式的锚点，指向矩阵行或证据条目。禁止空泛铺垫、无证据的「首次」「显著」、以及引用与论断不符。

6. **建立论断—引用回链**
   在 `/app/work/evidence_map.json` 写 `anchors`：每条含 `anchor_id`、`claim`、`source_id`、`paragraph_id`、`location`、`quote`、`status`。`quote` 必须能在 `source_blocks.json` 中找到（归一化空白后比对）。

7. **成文门控**
   `python scripts/specialist.py postwrite --matrix ... --gap-map ... --evidence ... --draft ... --blocks ... --report /app/work/gate_postwrite.json`
   任一 HIGH-WARN 阻断项出现时，必须回到第 3–6 步修正；确实无法修正的，把对应条目标 `unverified`/`blocked` 并在 `uncertainty` 说明，**不得**把 `status` 写成 `success`。

8. **组装与复核**
   构造 `/app/work/draft.json`（字段见 `references/output-contract.md`），把五份交付物放进 `artifacts`。
   `python scripts/pipeline.py validate --draft /app/work/draft.json --work /app/work --output /app/output`
   `python scripts/pipeline.py finalize --draft /app/work/draft.json --work /app/work --output /app/output`
   最后复读 `/app/output/result.json`，核对 `output_contract` 原字段、`case_id`、所有产物路径、状态与 `uncertainty`。

## 5. 交付物（全部写在 `/app/output`）

| 文件 | 内容 |
|-|-|
| `result.json` | 保留 case 的全部 `output_contract` 字段 + `case_id`、`status`、`sources`、`uncertainty`、`change_records`、`artifacts`、`validation` |
| `introduction_draft.md` | 四部分齐备的引言与相关工作草稿 |
| `related_work_matrix.json` | 分组比较矩阵 |
| `gap_and_contribution_map.json` | 空白推导链 + 贡献证据映射 |
| `evidence_map.json` | 论断—引用—原文回链 |
| `validation_report.json`、`domain_report.json` | 本地校验报告；**不是官方分数** |

## 6. 硬门控（借鉴高星学术 Skill 的完整性门控）

以下任一情形判为阻断，不得输出 `success`：

| code | 含义 |
|-|-|
| `incomplete_schema` | 矩阵行、空白链、贡献或锚点缺必填字段 |
| `anchorless` | 论断没有 `source_id`+`quote` 锚点 |
| `claim_not_supported` | 短引不在真实材料里，或短引无法支撑该论断 |
| `fabricated_reference` | 引用的 `work_id`/来源在材料里找不到 |
| `gap_not_derived` | 空白未由至少两个已引工作的限制推出 |
| `contribution_unbacked` | 贡献没有对应方法、图表或结果证据 |
| `generic_framing` | 出现「近年来受到广泛关注」式空转或无证据的「首次/显著」 |
| `metadata_mismatch` | 作者、年份、来源与材料不一致且未标 `unverified` |
| `missing_section` | 四部分缺一 |

材料不足时把句子标为「作者判断/待确认」，不生成虚假引用；`status` 降级为 `partial` 或 `blocked`，并在 `uncertainty` 写明边界。

## 7. 异常处理

| 情形 | 处理 |
|-|-|
| `case.json`/`task.md` 缺失或为空 | 继续用发现的真实材料，`uncertainty` 记录，不臆测隐藏要求 |
| PDF 无文字层、加密、截断 | 用平台 OCR；仍不可用则相关块标 `unverified`，产出 `partial` |
| 材料互相冲突 | 相关条目标 `conflict`，两种说法都保留 |
| 非 UTF-8 或超大文件 | 跳过并记入 `uncertainty`，不让整个流程崩溃 |
| 脚本自身异常 | `pipeline.py` 捕获并输出结构化 `blocked` 结果，退出码仍为 0，保留已有 `result.json` |
| 任何校验未通过 | `status` 自动从 `success` 降级为 `partial` |

不得在产物中暴露密钥、凭据、隐藏测试或本机私有路径。

## 8. 最小示例与自查

`examples/` 下是**合成示例**，明确标注不是正式案例结果。

```bash
python scripts/pipeline.py --help
python scripts/pipeline.py selftest
python scripts/specialist.py --selftest
python scripts/pipeline.py demo --work /tmp/work --output /tmp/output
```

`demo` 会在临时目录跑一个完整合成案例（正常路径 + 负面注入），用于验证门控确实会拦截问题，而不是只走通 happy path。

## 9. 提交边界

只提交本 Skill 与必要的 UTF-8 文本资源，不附预制正式答案、不附虚构分数或运行日志。三个固定案例、基线对照与评测结果均由组织方提供。若赛题要求公开 GitHub 链接，在提交根目录放真实的 `GITHUB_URL.txt`（第一行链接、第二行相对路径）。
