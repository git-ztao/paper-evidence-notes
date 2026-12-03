---
name: reference-citation-management
description: 管理真实稿件的参考文献与引用，包括引用插入、移动和删除，数字或 BibTeX 引用对账与重编号，可审核去重，BibTeX/RIS/JSON/CSL JSON 转换，GB/T 7714 或 APA 7 格式化，DOI 元数据核验及逐句论断—来源支持性检查。用户要求核对参考文献、同步编号、合并重复条目、转换文献库、检查引用真实性或修复正文—文献表不一致时使用；纯文献综述、与引用无关的论文润色不触发。
---

# 参考文献与引用管理

Official challenge ID: `product-arena-03-429cc14d`。对真实稿件和真实文献库执行可复核的引用管理，不用示例或预制答案替代案例处理。

## 责任边界

覆盖六类动作：引用位置审查与实际插入/移动/删除、编号与交叉引用同步、重复候选审核与归并、格式转换与字段保留、独立来源核验、正文—参考文献一致性及论断支持性检查。主稿、章节、图表题注、附录和文献条目均须检查；普通语言润色不触发。除修复引用所需的最小编辑外，不改写科学论断。

确定性脚本负责解析、对账、候选生成、经审核归并、重编号、转换、差异和字段比对。Agent 负责判断何处需要引用、文献是否支持具体论断、模糊或版本重复是否可合并，以及无法由规则安全处理的修改。题名相似、预印本—正式版、期刊—会议版和中英文题名只能先生成候选，不能仅凭相似度自动合并。

## 两步主流程

在官方 Harness 中，技能目录为 `/skills/weekly-skill`。脚本从该目录解析，不依赖当前工作目录或作者本机路径。

### 1. 准备真实案例与审核队列

```bash
python /skills/weekly-skill/scripts/workflow.py prepare \
  --input /input --work /app/work --output /app/output \
  --online --target-format bibtex
```

该命令立即建立输入 SHA-256 清单、原始证据区块和早期部分 `result.json`，自动发现稿件与文献库，生成 `citation_audit.initial.json`、`metadata_snapshot.json`、`evidence_registry.json`、`decisions.template.json` 和可恢复上下文。`--online` 仅核验有 DOI 记录的 Crossref 元数据，最多四个并发请求并缓存原始响应；网络失败保留 `unverified`，不能据此宣称文献不存在。

读取 `/input/task.md`、`/input/case.json`、`/app/work/manifest.json` 和实际材料，确认目标样式、允许修改范围及原始输出合同。自动发现无法确定阅读顺序时，按顺序重复 `--manuscript`；多库重复 `--library`。已有独立快照或证据时改用 `--snapshot`、`--evidence`，不要把待核文献库复制成独立证据。

初始审查列出每个引用点的 ID、标记、行列号、论断句、记录链接、结构错误和重复候选。任何缺失来源、缺号、未定义键或不可读材料先写入不确定性，不通过删除条目掩盖。

### 2. 审核并执行统一决定文件

将 `decisions.template.json` 复制为 `decisions.json`，在一个文件中完成四类审核：

1. `citation_edits`：以唯一原句为锚点执行 `insert`、`move`、`remove`；引用紧跟其支持的论断，新增或移动引用填写对应 `support`。
2. `duplicate_decisions`：执行 `approve_merge`、`reject_merge` 或保留 `pending`。非精确候选必须由证据登记中的直接原文支持；拒绝的一对记录不能传递归并。
3. `metadata_corrections`：只写入独立记录实际提供的字段值，修正后同步渲染顺序编码文献表。
4. `reviews`：逐引用点填写 `supported`、`partially_supported`、`unsupported` 或 `unverified`，给出证据原文、位置、source ID 和理由。元数据匹配或题名相关不等于论断受支持。

字段结构和完整示例见 `references/decisions.md`。所有非 `unverified` 引文必须能在 `evidence_registry.json` 所声明来源中逐字回查；同句多条引用按文献 ID 分别绑定证据。

```bash
python /skills/weekly-skill/scripts/workflow.py complete \
  --work /app/work --output /app/output --decisions /app/work/decisions.json
```

`complete` 自动执行修改、重新编号、生成差异和草稿、重算最终审查并落地 `result.json`。返回 2 表示校验未完全通过或执行受阻；读取 `validation_report.json` 和实际产物，不能忽略退出码或手工改为成功。每次运行开始即作废旧结果，失败重跑不会保留上一轮 `success`。

## 产物与完成判据

至少交付：可编辑修订稿、`references_reconciled.json`、`citation_audit.json`、`duplicate_candidates.json`、`evidence_registry.json`、`change_diff.md`、`validation_report.json` 和保留原始合同字段的 `result.json`。主流程另交 BibTeX、CSL JSON、格式化文献表、实际执行的决定文件；多章节另交可编辑分章文件。TeX 输入同时提供 `.tex`，运行时 RIS 仅写入 `/app/work` 或 `/app/output`。

只有结构错误清零、每个引用点具有来源绑定的支持性结论、每条最终记录独立元数据为 `match`、证据引文与登记来源一致、原始输出合同和实际产物全部通过时才为 `success`。候选待审、元数据未核验或论断未判定只能是 `partial`；不安全修改或运行中断为 `blocked`。

## 单步工具

只需确定性审查、精确归并或格式转换时使用 `specialist.py`：

```bash
python /skills/weekly-skill/scripts/specialist.py audit \
  --manuscript /input/manuscript.md --library /input/library.json \
  --output /app/work/citation_audit.initial.json

python /skills/weekly-skill/scripts/specialist.py convert \
  --input /input/library.ris --to csljson --output /app/work/references.csl.json
```

`audit`、`apply` 的结构或审核问题返回 2。单纯转换不替代元数据和论断支持性审查；完整案例优先使用两步主流程。

## 异常与限制

- Python 3.10+，核心功能仅用标准库。PDF 提取可选 PyMuPDF 或 `pdftotext`，扫描件需要实际可用的 OCR。缺少工具或材料不可读时标记具体边界。
- DOI 语法或 Crossref 命中不证明论断受支持；外部记录未提供的字段列为未比较，不推测补齐。
- 支持 Markdown/TXT/TeX、BibTeX、RIS、JSON、CSL JSON 和顺序编码文献表。复杂 CSL 样式、出版社私有过滤器和 Word 域代码需真实渲染工具复核。
- 多个分散的参考文献表或文献表后存在不明确章节时拒绝自动重写，先显式合并为一个最终文献表。内嵌 `thebibliography` 提供审查，但主流程不自动改写，需外部 BibTeX 和 TeX 感知渲染流程。
- 作者—出版年制的复杂同姓同年、中文叙事引用及非引用数字方括号需 Agent 结合语境复核。
- 本地验证不是官方分数或平台预检，不伪造检索、执行日志、软件状态或科学结论。

## 最小合成示例

`examples/` 全部为合成材料，不是正式案例答案。运行完整两步接口：

```bash
python scripts/workflow.py prepare \
  --input examples --work ../reference-skill-v2-work --output ../reference-skill-v2-output \
  --manuscript examples/manuscript.md --library examples/library.json \
  --evidence examples/evidence_registry.json --target-format csljson

python scripts/workflow.py complete \
  --work ../reference-skill-v2-work --output ../reference-skill-v2-output \
  --decisions examples/decisions.json
```

三条输入记录经精确重复归并为两条，正文 `[3]` 与 `[2]` 指向同一保留记录。实际产物以命令输出为准。

## 提交前硬门槛

```bash
python scripts/test_skill.py
python scripts/test_workflow.py
python scripts/pipeline.py selftest
python scripts/metadata.py selftest
python scripts/preflight.py --root . --check-github
playground submit --challenge-id product-arena-03-429cc14d \
  --outputs <clean-skill-directory> --trace <real-session-log.jsonl> \
  --harness claude-code --no-auto-skills --dry-run
```

预检失败关闭地拒绝 `.ris` 等未批准资源、运行/缓存目录、符号链接、本机私有路径、非法 frontmatter、缺失资源及超过 50 文件、单文件 500 KB、总量 2 MB 的包。正式提交前必须取得官方 dry-run 通过；本地测试不能替代平台结论。本题使用 `--no-auto-skills`，只提交清洁目录。
