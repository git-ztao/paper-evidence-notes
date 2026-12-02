# GitHub 调研与采用的方法

下列源码和文档链接固定到具体提交。此版独立编写，只采用设计思路，不捆绑或调用这些项目。以现场原件、题目给出的范围和本技能字段契约为运行依据。

| 参考 | 借鉴的方法和本版落点 |
|---|---|
| [Figure First Paper Reader](https://github.com/aipoch/medical-research-skills/blob/e12621d6a3bdc8ef2def65d467bcf0590cbf761a/awesome-med-research-skills/Evidence%20Insight/figure-first-paper-reader/SKILL.md) | 逐面板查看图形和图例。图表任务要记录面板、组别、单位、读数精度，图题作为上下文。 |
| [Paper to Claim Verifier](https://github.com/aipoch/medical-research-skills/blob/e12621d6a3bdc8ef2def65d467bcf0590cbf761a/awesome-med-research-skills/Evidence%20Insight/paper-to-claim-verifier/SKILL.md) | 把断言拆成可判断单元，检查因果措辞及人群外推。落在独立条目、原文证据和必要条件字段。 |
| [Medical Research Literature Reader Pro](https://github.com/aipoch/medical-research-skills/blob/e12621d6a3bdc8ef2def65d467bcf0590cbf761a/awesome-med-research-skills/Evidence%20Insight/medical-research-literature-reader-pro/SKILL.md) | 根据原件和证据类型选择阅读步骤。落在摘要、正文、附录和图表的覆盖范围及读取回退。 |
| [ARIS Paper Claim Audit](https://github.com/wanshuiyin/Auto-claude-code-research-in-sleep/blob/0a6382cd10d4507d9b5ae60b6884fbd6a15c8ece/skills/paper-claim-audit/SKILL.md) | 结论形成后再核对数值、单位、对照和范围。落在二次读源清单，不依赖额外审计模型。 |
| [Anthropic PDF Skill](https://github.com/anthropics/skills/blob/e4bb5d960d87126ff3b3a8af1a104b7db67560ba/skills/pdf/SKILL.md) | 版面提取、渲染和扫描件 OCR 采用不同工具。落在按可用后端回退、标注 OCR 局限和人工核验。 |
| [Anthropic Skill Creator](https://github.com/anthropics/skills/blob/e4bb5d960d87126ff3b3a8af1a104b7db67560ba/skills/skill-creator/SKILL.md) | 相同问题对照运行，并检查输出中可独立判断的证据。落在可复测的对照条件、检查项和分母。 |
| [K-Dense Literature Review](https://github.com/K-Dense-AI/scientific-agent-skills/blob/c21d13b3cc2894680229ba9959a53281acb9200e/skills/literature-review/SKILL.md#L61-L75) | 先定范围，再提取和判断证据质量。落在每个任务点的输入范围及哪些内容已查、未查。 |
| [K-Dense Citation Management](https://github.com/K-Dense-AI/scientific-agent-skills/blob/c21d13b3cc2894680229ba9959a53281acb9200e/skills/citation-management/SKILL.md#L31-L45) | 出版信息需校对。落在来源身份、原件版本与具体段落指向分别记录。 |
| [OpenAI Notion Research Documentation](https://github.com/openai/skills/blob/49f948faa9258a0c61caceaf225e179651397431/skills/.curated/notion-research-documentation/SKILL.md) | 原文段落取证、按问题组织文档并保留来源。落在任务字段、章节笔记和本地证据回链。 |
| [PaperQA 提示词](https://github.com/Future-House/paper-qa/blob/c692d0dfeac4a0296599f7fe21a253a58b7ac12a/src/paperqa/prompts.py#L25-L66) | 使用当前证据上下文中的引用 ID，并支持证据不足的回答。落在逐锚点核对以及 `uncertain` 状态。 |
| [Docling 文档解析](https://github.com/docling-project/docling/blob/01f7db4097b6050e691898d6656b537cbf627540/README.md#L32-L43) | 阅读顺序、公式、表格和 OCR 的提取能力不同。落在清单警告、可读范围和失效回退。 |
| [S2ORC 段落结构](https://github.com/allenai/s2orc-doc2json/blob/71c022ed4bed3ffc71d22c2ac5cdbc133ad04e3c/doc2json/s2orc.py#L315-L361) | 段落保留章节标识以及局部图表和引用位置。落在原章层级与可独立检索的条目并存。 |
| [Marker 数据块格式](https://github.com/datalab-to/marker/blob/9db186d67326f537b9ac900d72e904dc28b4af0c/README.md#L337-L350) | 保留页、块类型、坐标和章节元数据。落在物理页、块和后端有提供时的边界框。 |
| [GROBID PDF 坐标](https://github.com/kermitt2/grobid/blob/9777fcc29454d38f258d6bff957c3bd80c720504/doc/Coordinates-in-PDF.md) | 给文本和结构标注 PDF 页及坐标，并说明坐标原点。落在机器定位与印刷页、视觉补充字段明确区分。 |

本版组合了读源、索引、语义复核和结构化交付。可重复运行的审计负责找到指定原文。对图表、推断和因果边界，按清单回看原页与上下文。实际竞赛使用增益以平台的固定案例和对照结果为准。

## 1.1 版参考与实现

| GitHub 项目 | 在本技能中落实 |
|---|---|
| [UCL-ERL Paper Reading Card](https://github.com/UCL-ERL/skills/blob/main/skills/research/paper-reading-card/SKILL.md) | 把可比较卡片和来源证据分开；每张卡片保留样本、对照、条件和适用边界。 |
| [Research Units：Paper Notes](https://github.com/WILLOSCAR/research-units-pipeline-skills/blob/c92912a58ff7e243df7be49122046b9af66ac4ed/.codex/skills/paper-notes/SKILL.md) | 输出 JSONL、按字段检索、显式记录卡片遗漏；卡片不脱离原条目和证据 ID。 |
| [Scholar Alert Reader](https://github.com/RunningXinLiu/scholar-alert-reader-skill/blob/70f050a74099033645e0085e0ce457c0c9d7fbe0/SKILL.md) | 区分已有证据、未查范围和后续要打开的来源，尤其是图题命中与读过原图之间的差异。 |
| [Docling JATS backend](https://github.com/docling-project/docling/blob/main/docling/backend/xml/jats_backend.py) | 在给定 XML 中保留有类型的原章、标题、表格与题注，按结构读回而不是把一篇文章压扁为纯文本。 |

这些项目只是设计参考，各脚本不调用或复制上游代码，也不要求 Obsidian、在线数据库或固定的摘要模板。
