# 参考文献与引用管理 Skill

- 赛题：写作 04｜参考文献与引用管理
- Challenge ID：`product-arena-03-429cc14d`
- 目标：在真实稿件与文献库上完成引用定位、编号同步、可解释去重、格式转换、独立来源核验和逐句支持性审查，并保留完整回链。

## 文件结构

- `SKILL.md`：触发条件、六类任务流程、异常边界、最小示例和提交硬门槛。
- `scripts/citation_core.py`：统一记录模型、BibTeX/RIS/JSON/顺序编码解析、引用抽取、去重、重编号、元数据比对和格式渲染。
- `scripts/specialist.py`：`audit`、`apply`、`convert`、`selftest` 命令。
- `scripts/pipeline.py`：真实输入发现、SHA-256 清单、证据锚点与输出契约校验、最终产物落地。
- `scripts/preflight.py`：提交文件类型、大小、路径、frontmatter、引用资源和 GitHub 链接检查。
- `scripts/test_skill.py`：合成回归测试，不含正式案例或预制答案。
- `references/method.md`：记录结构、重复判据、快照与论断审查规则。
- `references/output-contract.md`：Harbor 输出字段、`success` 门槛和提交包边界。
- `examples/`：明确标注的合成最小输入与示意结果。
- `GITHUB_URL.txt`：本题在公开仓库中的具体目录，而非仓库泛链接。

## 环境与依赖

Python 3.9+，全部核心脚本仅使用标准库，无需安装包或 API 密钥。PDF 解析可选 PyMuPDF 或 `pdftotext`；扫描件 OCR、Office/TeX 渲染使用运行环境已有工具。独立元数据核验需要可访问的真实来源或题面提供的独立快照；离线时输出 `unverified`，不伪造检索结果。

## 最小调用

在本目录运行：

```bash
python scripts/specialist.py apply \
  --manuscript examples/manuscript.md \
  --library examples/library.json \
  --snapshot examples/metadata_snapshot.json \
  --reviews examples/reviews.json \
  --output-dir ../reference-skill-example-output \
  --target-format bibtex
```

示意输出：3 条合成记录归并为 2 条，正文 `[3]` 与 `[2]` 指向同一保留记录，最终结构错误为 0。该结果只说明接口流程，不是正式案例结果或分数。

## 真实案例调用

```bash
# 1. 建立输入哈希、证据区块和早期 partial result.json
python /skills/weekly-skill/scripts/pipeline.py inspect \
  --input /input --work /app/work --output /app/output

# 2. 初始审查；--library 可重复，省略时读取稿件内嵌文献表
python /skills/weekly-skill/scripts/specialist.py audit \
  --manuscript /input/manuscript.md --library /input/library.ris \
  --output /app/work/citation_audit.initial.json

# 3. 独立检索并保存快照、逐引用点填写 reviews 后复核
python /skills/weekly-skill/scripts/specialist.py audit \
  --manuscript /input/manuscript.md --library /input/library.ris \
  --snapshot /app/work/metadata_snapshot.json \
  --reviews /app/work/reviews.json --require-resolved \
  --output /app/work/citation_audit.reviewed.json

# 4. 只执行安全归并和同步修改；RIS 导出仅作为运行时产物
python /skills/weekly-skill/scripts/specialist.py apply \
  --manuscript /input/manuscript.md --library /input/library.ris \
  --snapshot /app/work/metadata_snapshot.json --reviews /app/work/reviews.json \
  --output-dir /app/output --style gbt7714 --target-format ris

# 5. 按 references/output-contract.md 构造 draft.json 后验证
python /skills/weekly-skill/scripts/pipeline.py validate \
  --draft /app/work/draft.json --work /app/work --output /app/output
python /skills/weekly-skill/scripts/pipeline.py finalize \
  --draft /app/work/draft.json --work /app/work --output /app/output
```

所有校验失败均返回退出码 2。失败时先读报告并修复真实原因；仍无法完成则保留 `partial` 或 `blocked`，不得手工改成通过。

## 输出解释

- `manuscript_revised.md`：同步后的可编辑稿件；TeX 输入另交 `.tex`。
- `references_reconciled.json`：最终记录、来源 ID、归并和编号变更。
- `citation_audit.json`：全部引用点、论断上下文、支持性证据、独立元数据逐字段比对、结构问题和交叉引用。
- `duplicate_candidates.json`：精确/模糊/版本候选及是否允许自动归并。
- `result.json`：原始输出字段、状态、来源、不确定性、变更记录和实际产物。
- `validation_report.json`：本地门槛结果，不代表官方评分。

## 本地多轮验证

```bash
python scripts/test_skill.py
python scripts/pipeline.py selftest
python scripts/specialist.py selftest
python scripts/preflight.py --root . --check-github
```

当前 40 项测试覆盖 BibTeX 嵌套字段与角色、RIS 续行/终止/角色/备注、引用范围和上下文、精确归并与幂等重编号、预印本候选、作者顺序差异、论断证据门槛、格式往返、失败退出码和 `.ris` 提交拦截；另含原始段落锚点、合同类型、篡改快照、硬链接及完整 `inspect → apply → finalize` 对抗测试。所有测试材料均为合成数据。

## 提交：避免“未出分/格式不匹配”

上次失败的直接原因是自动收集把 `outputs/examples/library.ris` 和 `results/examples/library.ris` 作为 Skill 资源提交。修复不能只删除两个文件，还要隔离运行产物并关闭无关自动打包：

```bash
python scripts/preflight.py --root <clean-skill-directory> --check-github
playground submit --challenge-id product-arena-03-429cc14d \
  --outputs <clean-skill-directory> --trace <real-session-log.jsonl> \
  --harness claude-code --no-auto-skills --dry-run
```

只有官方 dry-run 通过后再去掉 `--dry-run` 正式提交。`<clean-skill-directory>` 只能包含本 Skill 的必要文本资源，不得包含 `/app/output`、`outputs/`、`results/`、缓存或 RIS 示例。`preflight.py` 对这些情况失败关闭；它不能替代官方平台预检，也不能预先保证科学评分。

## 方法借鉴

统一 BibTeX 记录处理与 DOI/数据库核验流程参考 K-Dense-AI/claude-scientific-writer；逐字段独立记录比对、论断—来源分离和失败关闭思想参考 wanshuiyin/Auto-claude-code-research-in-sleep。当前实现为本题独立编写的标准库代码，没有复制上述项目脚本，也不引入其依赖。
