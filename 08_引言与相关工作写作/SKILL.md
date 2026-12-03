---
name: introduction-related-work
description: 基于真实论文、本文稿件和实验材料，撰写或核查可入稿的引言与相关工作。按问题设定、方法路线、数据和评价条件分组比较，从已引文献的具体限制推导研究空白，将贡献逐条绑定到本文方法、图表或实验结果，并交付引用渲染稿、参考文献表和来源—段落—短引证据链。适用于“写引言”“整理相关工作”“补引用”“核对贡献”“判断引文是否支持论断”等请求；不适用于纯翻译、全文语言润色、参考文献格式转换、LaTeX 编译或无材料编文献。
---

# 引言与相关工作写作

目标是在给定材料内交付可直接进入论文的 **研究背景、相关工作、研究空白、本文贡献**，同时让他人能独立复核转述、分组、空白和贡献。内部证据标记与论文引用格式分离；不得把合成示例当作真实案例答案。

## 1. 触发与边界

适用输入至少包含可读的科研材料。相关文献与本文稿件都应尽量提供；只有相关文献时可以整理相关工作，但不能虚构本文贡献，最终结果必须降级。

不执行文献翻译、全文润色、BibTeX 格式转换或 LaTeX 编译。需要这些任务时转交相应技能，不在本技能中扩展范围。不得联网补造文献、DOI、元数据、图表或实验结果；只有输入材料与原文是事实依据。

## 2. 交付物

| 文件 | 用途 |
|-|-|
| `introduction_related_work.md` | 去除内部审计标记、完成数字/著者—年份/LaTeX 引用渲染的入稿文本 |
| `references.md` | 与正文引用对应的参考文献表；LaTeX 模式另出 `references.bib` |
| `introduction_draft.md` | 保留 `[W#]/[E#]/[R#]/[C#]` 的审计稿 |
| `related_work_matrix.json` | 文献选择边界、分组依据、同维度比较及逐字段原文短引 |
| `gap_and_contribution_map.json` | 限制证据 → 空白推论 → 本文贡献的对应关系 |
| `evidence_map.json` | 正文句子 → 来源文件 → 段落 → 短引；本文/相关文献角色与未决事项 |
| `citation_map.json` | 内部工作 ID 与最终引用的映射 |
| `result.json` | 原 `output_contract` 全部字段、`case_id`、诚实状态、来源、未决项、变更记录与产物清单 |
| `validation_report.json`、`domain_report.json` | 本地结构/证据检查，不是官方评分或语义正确性的替代 |

## 3. 标准工作流

以下命令中的脚本路径均相对于本 Skill 目录；官方路径为 `/skills/weekly-skill`，本地复跑可使用相对路径。工作目录和输出目录必须分开。

### 第一步：解析任务并盘点材料

```bash
python scripts/pipeline.py inspect --input /input --work /app/work --output /app/output
```

读取 `/app/work/task.md`、`case.json`、`manifest.json` 和全部 `source_blocks.json`。确认：

- 输出语言、篇幅、目标期刊和引用格式；未指定时使用中文或本文稿件语言、`numeric` 引用，不声称符合特定期刊规范。
- 哪些文件是相关文献，哪些是本文稿件、图表、实验记录或补充材料。
- 材料是否完整可读。段落 ID 是本次输入索引位置，不得冒充原 PDF 页码；PDF 页码单独保留在 `page` 字段。

`inspect` 会立即写出保底 `result.json`。无可读材料时返回 `blocked`，停止正文写作。

### 第二步：先做文献选择和证据提取

逐篇阅读，不依据文件名或摘要标题猜结论。为每篇相关工作记录题名、作者、年份、来源、方法路线、问题、数据/实验条件、结论和限制，并分别保存元数据、方法、结论、限制的原文短引及准确段落。

- 短引必须在所声明的来源段落内逐字出现；不得跨段拼接，不得把其他论文的句子挂到本条文献。
- 转述保留数值、单位、否定、比较方向、适用条件和论断强度。作者未报告的限制不得写成作者自述；可以另作有依据的作者判断。
- 在 `coverage` 中列出语料选择边界、关键工作、所给材料中的近期工作和排除项及理由。不得为满足数量而纳入无关论文。

按 `references/method.md` 创建 `/app/work/related_work_matrix.json`，并执行：

```bash
python scripts/specialist.py prewrite --matrix /app/work/related_work_matrix.json --blocks /app/work/source_blocks.json --report /app/work/gate_prewrite.json
```

退出码 2 表示门控未通过。读取报告并修正，不要跳过；语义是否支持仍需人工/Agent 对照原文判断，脚本只验证结构和证据位置。

### 第三步：分组比较而非逐篇摘要拼接

在 `groups` 中按问题、方法或技术路线建立至少两个有比较意义的组。每组说明 `comparison` 和 `tradeoff`，所有工作恰好归入一组。正文在同一维度上比较问题设定、数据条件、结论和限制，避免“A 做了什么，B 做了什么”的列表化写法。

若材料只能支持一个组或一篇工作，保留事实并降级，不虚构第二组或“共同限制”。

### 第四步：建立空白—贡献证据图

创建 `/app/work/gap_and_contribution_map.json`：

- `shared_limitation`、`uncovered_setting`、`conflicting_findings` 至少两个不同支持者；`single_limitation` 允许一个，但正文不得推广为整个领域的共同空白。
- 每个支持者直接引用矩阵中该工作的限制证据；`inference_rationale` 解释这些限制为何能推出所述空白，`scope_limit` 限定推论范围。
- `addressed_by` 指向一个贡献 ID。贡献必须使用 `evidence_map.source_roles` 中登记为 `own_work` 的本文材料，给出具体图表/章节位置、原文短引和适用范围。
- 方法设计、实验结果、理论结果和资源发布分别标记 `result_type`；不得把计划中的实验写成已完成结果。

### 第五步：撰写带审计锚点的四部分正文

创建 `/app/work/introduction_draft.md`，依次使用四个二级标题：

1. **研究背景**：从具体研究脉络、技术约束和未解决问题切入，说明问题为何值得研究。
2. **相关工作**：按组比较，呈现一致结论、差异、取舍及适用条件。
3. **研究空白**：明确哪些证据是原文事实，哪些是作者推论，并说明本文对应动作。
4. **本文贡献**：写成可核对的具体贡献，每条与 `C#` 和本文证据对应，不夸大适用范围。

标记规则：`W#`=相关工作，`E#`=正文句子证据，`R#`=空白，`C#`=贡献。每个实质论断句必须在句末带相邻 `E#`，并与至少一条锚点的 `draft_sentence` 完全一致；`W#` 不能替代句子证据。所有矩阵工作、空白和贡献都须进入相应章节，空白与贡献一一对应，不能只存在于 JSON。

避免无信息量的流行性铺垫、重复句和没有证据的“首次”“显著优于”“全面超越”。引用他人的原结论与作者自己的推论使用不同措辞。最终引用由脚本渲染，不手工把内部 ID 当论文参考文献编号。

### 第六步：成文门控与语义复核

```bash
python scripts/specialist.py postwrite --matrix /app/work/related_work_matrix.json --gap-map /app/work/gap_and_contribution_map.json --evidence /app/work/evidence_map.json --draft /app/work/introduction_draft.md --blocks /app/work/source_blocks.json --report /app/work/gate_postwrite.json
```

修复全部阻断项后，再逐句完成四项语义检查：

- 短引是否真正支持该句，而非仅主题相近；
- 数值、单位、否定、比较对象、条件和结论强度是否保持；
- 空白是否把两项不同限制错误合并，或从局部证据推广到整个领域；
- 贡献是否由本文实际方法/结果支持，且与空白一一对应。

其他语言通过 `evidence_map.section_headings` 显式给出四个实际标题，不靠翻译正文绕过检查。

### 第七步：组装、渲染和复读

按需编辑 `/app/work/run_metadata.json`，记录额外未决项和真实变更；`requested_status` 只能是 `success` 或 `partial`。随后执行：

```bash
python scripts/pipeline.py finalize --work /app/work --output /app/output
```

该命令直接校验工作区中的规范文件，渲染最终引用，写入全部产物并核对哈希，不再需要手工复制内容构造 `draft.json`。退出码 0 才可接受 `success`；2 为 `partial`，3 为 `blocked`，1 为运行错误。非零时先读结构化报告并修复，不要把非零当成脚本崩溃。

最后复读 `result.json`、最终稿、参考文献表和两份报告，确认 `case_id` 与原合同未被覆盖、合同字段已填、产物实际存在、未决项与状态一致。

## 4. 失败关闭与异常处理

| 情形 | 必须执行的处理 |
|-|-|
| 文献库为空、全部 PDF 无文字层 | `blocked`；不生成正文或虚假引文 |
| 部分文献不可读、元数据或原文查不到 | 相关条目标 `unverified` 并给 `uncertainty_id`；最终 `partial` |
| 本文稿件或实验材料缺失 | 不写已完成贡献；保留背景/相关工作，`partial` |
| 只有一篇相关工作 | 允许 `single_limitation`，不得虚构共同空白；若不足最低比较要求则 `partial` |
| 材料相互冲突 | 保留两种来源和适用范围，标 `conflict` 并传播未决项；不得静默择一 |
| 目标期刊或引用格式未知 | 使用 `numeric` 并在未决项说明“未按特定期刊样式核验”，而非猜测规范 |
| 输出语言不是中英文 | 按任务语言写作，配置四个 `section_headings`；证据短引仍保留原文 |
| 非 UTF-8、DOCX 损坏、格式不支持或超大文件 | 跳过该文件并记录，继续处理可读材料；关键材料缺失则降级 |
| 校验器或写入失败 | 保留保底结果和结构化错误，返回非零；不得高报 `success` |

`unverified`、`not_reported`、`conflict`、`partial`、`blocked` 条目可以留在审计稿中，但永远不允许总体 `success`。所有未决项必须写入 `evidence_map.uncertainties` 并传播到 `result.json`；未指定 `severity`/`resolved` 的记录默认视为未解决阻断项，输入盘点中未能解析或核验的文件也会阻止 `success`。

## 5. 本地验证与增益验证

```bash
python scripts/pipeline.py selftest
python scripts/specialist.py --selftest
python scripts/benchmark.py self-check
python scripts/pipeline.py demo --work /tmp/intro-demo/work --output /tmp/intro-demo/output
```

前两项覆盖正向流程、重复运行、错误来源/段落、空语料、元数据错误、无依据空白、贡献证据错误、数值篡改、缺章节和无锚点等回归情形。`demo` 会把明确标注的合成示例产物写入指定目录。

`benchmark.py` 用于同输入、同模型、同工具预算的 no-Skill/Skill 配对运行和独立盲评汇总。软件自测和门控通过率不是质量增益证据；正式增益结论须遵循 `references/benchmark-protocol.md`，不在 Skill 中预置官方答案或分数。

## 6. 提交约束

仅提交 UTF-8 文本资源，最多 50 个文件、单文件不超过 500 KB、总量不超过 2 MB、无符号链接。脚本仅依赖 Python 3.9+ 标准库；PDF 可选使用环境已有的 PyMuPDF 或 `pdftotext`，DOCX 使用标准库解析。运行时不写 `/app/submission`，不暴露凭据、本机私有路径或隐藏案例。
