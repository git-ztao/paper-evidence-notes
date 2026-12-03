# 参考文献与引用管理 Skill

- 赛题：写作 04｜参考文献与引用管理
- Challenge ID：`product-arena-03-429cc14d`
- 当前版本：决定驱动的两步工作流，完成引用位置修改、编号同步、审核去重、格式转换、来源核验和正文—文献表一致性检查。

## 为什么升级

上一版侧重审查和安全校验，但引用插入/移动、非精确候选审核、真实来源绑定和最终草稿构造仍依赖手工编排。本版把这些决定集中到 `decisions.json`，由工具实际执行并生成可复核差异；`prepare → complete` 替代多阶段手工命令。

## 文件结构

- `SKILL.md`：触发条件、两步主流程、完成判据和提交门槛。
- `scripts/workflow.py`：输入发现、统一决定执行、多章节处理、差异和自动草稿。
- `scripts/citation_core.py`：引用抽取、去重、重编号、元数据比较与格式渲染。
- `scripts/metadata.py`：可选 Crossref DOI 核验、原始响应缓存和证据登记。
- `scripts/specialist.py`：低级 `audit`、`apply`、`convert`、`selftest`。
- `scripts/pipeline.py`：原始输入锚点、来源绑定、输出合同和最终状态校验。
- `scripts/preflight.py`：提交资源、路径、frontmatter、大小和 GitHub 检查。
- `references/decisions.md`：决定文件与证据登记的完整结构。
- `references/method.md`、`references/output-contract.md`：判定规则和 Harbor 契约。
- `examples/`：明确标注的合成完整两步示例。

## 环境与依赖

Python 3.10+，核心脚本仅使用标准库，无需 API 密钥。PDF 解析可选 PyMuPDF 或 `pdftotext`。在线 DOI 核验需要网络；离线时保留 `unverified`，不能把元数据记录当作论断支持证据。

## 最小完整调用

在本目录运行：

```bash
python scripts/workflow.py prepare \
  --input examples --work ../reference-skill-v2-work --output ../reference-skill-v2-output \
  --manuscript examples/manuscript.md --library examples/library.json \
  --evidence examples/evidence_registry.json --target-format csljson

python scripts/workflow.py complete \
  --work ../reference-skill-v2-work --output ../reference-skill-v2-output \
  --decisions examples/decisions.json
```

结果：3 条合成记录归并为 2 条，正文标记同步为 `[1]`、`[2]`、`[2]`，结构错误为 0。输出目录在 Skill 包之外；这不是正式案例结果或分数。

## 真实案例调用

```bash
# 1. 发现真实输入，生成审核模板、证据登记和早期 partial 结果
python /skills/weekly-skill/scripts/workflow.py prepare \
  --input /input --work /app/work --output /app/output \
  --online --target-format bibtex

# 2. Agent 阅读原文并填写 /app/work/decisions.json 后完成交付
python /skills/weekly-skill/scripts/workflow.py complete \
  --work /app/work --output /app/output --decisions /app/work/decisions.json
```

自动发现支持主稿与按名称排序的章节；阅读顺序不明确时重复 `--manuscript` 显式指定，多库重复 `--library`。已有独立材料时使用 `--snapshot` 和 `--evidence`。决定文件的插入、移动、删除、版本合并和元数据修正格式见 `references/decisions.md`。

`complete` 返回 2 时先读 `validation_report.json`。未完成审核可保留 `partial`，执行受阻为 `blocked`；不得手改状态。每次运行开始会作废旧结果，防止失败重跑留下过期 `success`。

## 输出解释

- `manuscript_revised.md` / `.tex`：完整可编辑修订稿；`chapters/` 提供分章版本。
- `references_reconciled.json`：最终记录、来源 ID、归并和修正记录。
- `references_reconciled.bib`、`references_csl.json`、`references_formatted.txt`：可互操作文献库与格式化结果。
- `citation_audit.json`：全部引用点、论断上下文、来源绑定、结构问题和元数据逐字段比对。
- `duplicate_candidates.json`：候选、批准/拒绝/待审决定及理由。
- `evidence_registry.json`：独立来源原文或原始响应、URL、检索时间和结构化元数据。
- `change_diff.md`：稿件 unified diff 和决定理由。
- `decisions_applied.json`：实际执行的审核决定。
- `result.json`、`validation_report.json`：原始合同、状态、不确定性和本地校验，不代表官方评分。

## 验证

```bash
python scripts/test_skill.py       # 40 项核心、对抗和交付回归
python scripts/test_workflow.py    # 24 项两步流程与场景验收
python scripts/pipeline.py selftest
python scripts/specialist.py selftest
python scripts/metadata.py selftest
python scripts/preflight.py --root . --check-github
```

共 64 项合成测试。除普通解析、归并、编号和格式往返外，覆盖同句多引用证据隔离、插入/移动/删除、版本合并审核、拒绝传递归并、元数据修正回写、多章节、自动发现、多库 ID、CSL 图书字段、非数字日期、来源伪绑定和失败重跑状态。所有材料均为合成数据，不包含组织方固定案例。

## 提交：避免“未出分/格式不匹配”

```bash
python scripts/preflight.py --root <clean-skill-directory> --check-github
playground submit --challenge-id product-arena-03-429cc14d \
  --outputs <clean-skill-directory> --trace <real-session-log.jsonl> \
  --harness claude-code --no-auto-skills --dry-run
```

清洁目录只能包含 Skill 必要文本资源，不得包含 `/app/output`、`outputs/`、`results/`、缓存或 RIS 示例。RIS 是运行时格式，不是提交的 Skill 资源。只有官方 dry-run 通过后再正式提交；本地预检不能保证隐藏案例效果或科学评分。

## 方法借鉴与扩展

统一记录、DOI 核验和确定性格式化参考 K-Dense-AI/claude-scientific-writer；独立字段比对、论断—来源分离和失败关闭参考 wanshuiyin/Auto-claude-code-research-in-sleep。本版增加决定驱动修改、来源绑定、CSL JSON 互操作和自动差异，不复制上述项目脚本，也不引入其依赖。
