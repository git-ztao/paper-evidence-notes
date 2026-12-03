# Harbor 运行输出契约

技能安装目录为 `/skills/weekly-skill`。读取 `/input/case.json`、`/input/task.md` 和全部真实材料；工作文件写入 `/app/work`，实际交付写入 `/app/output`。若题面要求 `/app/submission/SKILL.md`，只复制已预检的 Skill 文本资源，不能混入运行产物。

## 必备文件

- `result.json`
- `manuscript_revised.md`；TeX 输入同时提供 `manuscript_revised.tex`
- `references_reconciled.json`
- `citation_audit.json`
- `duplicate_candidates.json`
- `evidence_registry.json`
- `change_diff.md`
- `validation_report.json`

根据任务另交 `references_reconciled.bib`、`references_formatted.txt`、目标格式导出及真实渲染预览。运行时产物不限定为 Skill 资源扩展名，但不得反向复制到提交包。

## result.json

保留原始 `output_contract` 声明的每个字段和正确的 `case_id`，并包含：

- `status`：`success`、`partial` 或 `blocked`；
- `sources`：实际文件、source ID、段落 ID 和位置；
- `uncertainty`：缺失、冲突、不可读、未检索或未核验的具体范围；
- `change_records`：每步动作、工具、保留/吸收 ID、编号映射和真实结果；
- `artifacts`：实际存在的 `/app/output` 相对路径；
- `validation`：本地结构、证据与领域检查，不是官方分数。

`items` 至少包含一条真实证据，不为数量要求复制条目。每项具有 `claim`、`source_id`、`paragraph_id`、`location`、`quote`、`status`。引文必须出现在所声明的同一来源区块中；不能用另一个文件的相同文本替代锚点。

## success 门槛

只有同时满足以下条件才能声明 `success`：

1. 原始输出字段、案例 ID、必备产物和安全相对路径全部通过，字段值满足声明类型，非空字符串不能由 schema 默认值代替；
2. 引用结构审查 `passed=true`，没有缺号、未定义键、交叉引用错误或作者—年份身份歧义；验证器必须从最终稿件和最终记录重新计算引用、上下文、位置和记录链接，不能只信任草稿中的 `passed`；
3. 每个引用点均有非 `unverified` 的支持性结论及证据，且 occurrence ID 唯一；
4. 每条最终记录都有独立快照比对，状态为 `match`，记录 ID 集合与最终文献库完全一致；
5. 所有声明写入的内容与实际文件一致；证据锚点从原始输入重新分段计算，不能由可写工作快照替代，固定输出和草稿产物均拒绝符号链接、越界路径与硬链接覆盖；
6. 每个非 `unverified` 的支持性引文必须出现在所声明的独立来源文本中；元数据 `match` 还需与登记来源的结构化记录逐字段一致，不能仅填写 source ID；
7. 提供可编辑差异和完整变更记录，多章节的可编辑分章文件列入实际产物清单。

任何一项不足均可交付部分结果，但状态必须下调并说明缺口。`validate` 和 `finalize` 失败返回退出码 2；不能忽略退出码或手工把报告改成通过。

## 提交包边界

Skill 资源只使用批准的 UTF-8 文本类型，最多 50 个文件、单个不超过 500 KB、总量不超过 2 MB，不允许符号链接。本包的白名单为 `.md`、`.txt`、`.json`、`.py`、`.yaml`、`.yml`；`.ris`、`.enw`、`.pyc`、数据库、二进制文件、`outputs/`、`results/` 和缓存目录一律拒绝。

提交前执行 `scripts/preflight.py`，随后用真实会话日志和 `--no-auto-skills` 运行官方 `playground submit ... --dry-run`。本地检查只降低格式失败风险，官方预检通过才是本次提交格式有效的直接证据。
