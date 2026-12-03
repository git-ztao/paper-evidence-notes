---
name: reference-citation-management
description: 管理真实稿件的参考文献与引用，包括引用插入位置审查、数字或 BibTeX 引用对账、首现顺序重编号、可解释去重、BibTeX/RIS/JSON 转换、GB/T 7714 或 APA 7 格式化、独立元数据核验及逐句论断—来源支持性检查。用户要求核对参考文献、同步引用编号、合并重复条目、转换文献库、检查引用真实性或修复正文—文献表不一致时使用；纯文献综述、与引用无关的论文润色不触发。
---

# 参考文献与引用管理

Official challenge ID: `product-arena-03-429cc14d`. 对真实稿件和真实文献库执行可复核的引用管理，不用示例或预制答案替代案例处理。

## 责任边界

覆盖六类动作：引用位置审查、编号与交叉引用同步、重复候选归并、格式转换与字段保留、独立来源核验、正文—参考文献一致性及论断支持性检查。所有章节、图表题注、附录和文献条目均在审查范围内。普通语言润色不是本技能任务；除修复引用所需的最小编辑外，不改写科学论断。

确定性脚本负责解析、对账、候选生成、精确归并、重编号、转换和字段比对。Agent 负责判断何处需要引用、文献是否支持具体论断、模糊或版本重复是否可合并，以及无法由规则安全处理的修改。题名相似、预印本—正式版、期刊—会议版和中英文题名只能生成候选，不能仅凭相似度自动合并。

## 标准运行流程

在官方 Harness 中，技能目录为 `/skills/weekly-skill`；以下命令中的脚本均从该目录解析，不依赖当前工作目录或作者本机路径。

1. 立即建立真实输入索引和早期部分结果：

   ```bash
   python /skills/weekly-skill/scripts/pipeline.py inspect --input /input --work /app/work --output /app/output
   ```

2. 读取 `/input/task.md`、`/input/case.json`、`/app/work/manifest.json`、`/app/work/source_blocks.json` 和实际稿件/文献库。确认 `case_id`、原始 `output_contract`、目标引用样式、允许修改范围和必需产物。清单含 SHA-256；保留原始文件，不覆盖输入。

3. 对正文和文献库运行审查。`--library` 可重复；省略时从稿件的 `References`/`参考文献` 或 `thebibliography` 部分读取顺序编码条目。

   ```bash
   python /skills/weekly-skill/scripts/specialist.py audit \
     --manuscript /input/manuscript.md --library /input/library.json \
     --output /app/work/citation_audit.initial.json
   ```

   输入可为 UTF-8 Markdown/TXT/TeX 稿件，以及 BibTeX、RIS、JSON 或顺序编码文献表。RIS 是**运行时输入/输出格式**，不得作为 Skill 资源放进提交目录。审查报告给出每个引用点的 `occurrence_id`、原标记、行列号、所在论断句、关联记录、结构错误、未引用条目和重复候选。退出码 2 表示存在必须处理的问题，不得忽略。

4. 审查引用位置。引用应紧跟其支持的论断，而非统一堆到段末；一句多引需逐项对应，多句一引需明确覆盖范围。移动、插入或删除引用前记录原句、新句、理由和来源。缺少真实来源时标记缺口，不编造文献。

5. 独立核验元数据。优先使用 DOI 出版方记录、论文原文、OpenAlex、Crossref、PubMed、arXiv 或组织方提供的独立快照；不得把待核文献库复制后当作独立证据。保存实际读取的字段、来源标识、URL 和检索时间到 `/app/work/metadata_snapshot.json`，结构见 `references/method.md`。网络不可用或记录未找到时保持 `unverified`，不把“未检出”写成“文献不存在”。

6. 逐引用点审查论断支持性。在 `/app/work/reviews.json` 为每个 `occurrence_id` 填写 `supported`、`partially_supported`、`unsupported` 或 `unverified`，并给出原文 `evidence_quote`、`evidence_location`、`source_id` 和 `rationale`。非 `unverified` 结论必须有证据；只有书目信息或题名相似不能证明论断受支持。将独立快照与审查表并入报告：

   ```bash
   python /skills/weekly-skill/scripts/specialist.py audit \
     --manuscript /input/manuscript.md --library /input/library.json \
     --snapshot /app/work/metadata_snapshot.json --reviews /app/work/reviews.json \
     --require-resolved --output /app/work/citation_audit.reviewed.json
   ```

7. 应用确定性安全修改。脚本只自动合并无身份冲突的精确 DOI、arXiv 或精确题名重复；字段冲突保留并记录。顺序编码按首现顺序同步正文、分组引用和文末列表，未引用条目保留并报告；BibTeX 归并时同步替换 `\cite` 键。结构不安全时拒绝改写并返回 2。

   ```bash
   python /skills/weekly-skill/scripts/specialist.py apply \
     --manuscript /input/manuscript.md --library /input/library.json \
     --output-dir /app/output --style gbt7714 --target-format bibtex \
     --snapshot /app/work/metadata_snapshot.json --reviews /app/work/reviews.json
   ```

   如需 APA 7，使用 `--style apa7`；如需 RIS，使用 `--target-format ris`，输出仅写入 `/app/output` 或 `/app/work`。模糊、翻译题名或版本候选由 Agent 根据证据处理，处理后重跑完整审查。不得为通过检查而删除未解析条目、未引用条目或冲突字段。

8. 单纯转换时使用 `convert`；这不会替代元数据与论断支持性审查：

   ```bash
   python /skills/weekly-skill/scripts/specialist.py convert \
     --input /input/library.ris --to bibtex --output /app/work/references.bib
   ```

9. 读取最终 `citation_audit.json`、`references_reconciled.json`、`duplicate_candidates.json` 和修订稿，核对所有引用点及全部文献条目。构造 `/app/work/draft.json`，包含 `case_id`、诚实的 `status`、`summary`、`sources`、`uncertainty`、`change_records`、真实证据 `items` 和 `artifacts`。`artifacts` 至少映射 `manuscript_revised.md`、`references_reconciled.json`、`citation_audit.json`、`duplicate_candidates.json`；每项证据必须在所声明的 `source_id + paragraph_id` 区块中逐字可回查。完整规则见 `references/output-contract.md`。

10. 校验并落地，随后重读结果：

    ```bash
    python /skills/weekly-skill/scripts/pipeline.py validate --draft /app/work/draft.json --work /app/work --output /app/output
    python /skills/weekly-skill/scripts/pipeline.py finalize --draft /app/work/draft.json --work /app/work --output /app/output
    ```

    两个命令失败均返回 2。`finalize` 会保留失败报告并下调虚假的 `success`，不能把失败改写为通过。逐项确认原始 `output_contract` 字段、实际产物路径、来源、变更记录和不确定性。仍有元数据未核验、支持性未判定或结构错误时只能是 `partial`/`blocked`。

11. 仅当 `/input/task.md` 要求 `/app/submission/SKILL.md` 时，从 `/skills/weekly-skill` 复制经预检的 Skill 文本资源；不要把 `/app/output`、运行示例、缓存或 RIS 导出复制进该目录。

## 异常与限制

- Python 3.9+ 标准库即可运行全部脚本；PDF 提取可选 PyMuPDF 或 `pdftotext`，扫描件需要可用的官方 OCR。缺少必要工具或材料不可读时标记具体边界。
- DOI 正则只检查语法，不证明存在；独立快照字段一致不等于出版方最终认证。快照未覆盖的字段不得补造。
- 自动 BibTeX/RIS/JSON 转换保留通用字段；非标准字段应保留在原始记录或变更说明中。复杂 CSL 样式、出版社私有过滤器和 Word 域代码不能仅靠纯文本替换保证无损，需使用相应真实渲染工具复核。
- 数字方括号解析可能把非引用数字标记误识别；结合文献表和语境检查。作者—出版年制的复杂多作者、同姓同年和中文叙事引用需 Agent 复核。
- 本地验证不是官方分数，也不等于平台预检。不得伪造检索、执行日志、软件状态或科学结论。

## 最小合成示例

`examples/manuscript.md`、`examples/library.json`、`examples/metadata_snapshot.json` 和 `examples/reviews.json` 均为合成材料，不是正式案例答案。可直接运行：

```bash
python scripts/specialist.py apply \
  --manuscript examples/manuscript.md --library examples/library.json \
  --snapshot examples/metadata_snapshot.json --reviews examples/reviews.json \
  --output-dir ../reference-skill-example-output --target-format bibtex
```

示意结果见 `examples/minimal.json`：三条输入记录经精确重复归并为两条，正文引用同步更新。实际结果以命令输出为准。

## 提交前硬门槛

```bash
python scripts/test_skill.py
python scripts/pipeline.py selftest
python scripts/preflight.py --root . --check-github
playground submit --challenge-id product-arena-03-429cc14d \
  --outputs <clean-skill-directory> --trace <real-session-log.jsonl> \
  --harness claude-code --no-auto-skills --dry-run
```

`preflight.py` 失败关闭：拒绝 `.ris` 等未批准资源、`outputs/`/`results/`、缓存、符号链接、本机私有路径、非法 frontmatter、缺失引用资源，以及超过 50 文件、单文件 500 KB、总量 2 MB 的包。正式提交前必须取得官方 `--dry-run` 通过结果；本地预检通过不能替代该平台结论。自动打包可能收集无关运行产物，因此本题使用 `--no-auto-skills`，并只提交清洁目录。
