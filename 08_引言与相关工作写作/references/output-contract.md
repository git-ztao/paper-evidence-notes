# Harbor 运行与输出契约

## 1. 路径和命令

| 项 | 约定 |
|-|-|
| Skill 安装位置 | `/skills/weekly-skill`，由评测环境装配；脚本不写该目录 |
| 原始输入 | `/input/case.json`、`/input/task.md` 和材料文件 |
| 中间产物 | `/app/work` |
| 最终产物 | `/app/output` |
| 提交包 | `/app/submission/SKILL.md` 及必要文本资源；运行时不修改 |

标准顺序：

```bash
python /skills/weekly-skill/scripts/pipeline.py inspect --input /input --work /app/work --output /app/output
# Agent 读材料并写四份规范工作文件，运行 prewrite/postwrite 并修正
python /skills/weekly-skill/scripts/pipeline.py finalize --work /app/work --output /app/output
```

`validate` 只复核工作区领域文件：

```bash
python /skills/weekly-skill/scripts/pipeline.py validate --work /app/work --output /app/output
```

旧版手工构造 `draft.json` 的流程已取消。`finalize` 直接读取并校验工作区规范文件，避免“校验的是 A、交付的是 B”。

## 2. 退出码与状态

| 退出码 | 含义 | Agent 行为 |
|-|-|-|
| 0 | 当前命令通过；`finalize` 时可接受 `success` | 复读产物 |
| 1 | 脚本运行异常或自测失败 | 保留保底结果，读取错误并修复 |
| 2 | 校验未通过或 `partial` | 按阻断码修正；无法修正则诚实交付 |
| 3 | 无材料或 `blocked` | 停止依赖材料的写作步骤 |

脚本不再以“所有失败都退出 0”掩盖错误。异常仍以 JSON 返回，并尽量保留已有 `result.json`。

`status` 规则：

- `success`：领域门控通过、规范文件可渲染、所有文件写入并复核、`case_id` 可验证、完整有效的 `inspection_record.json` 表明输入无未解决解析失败、合同字段均已映射或显式保留，且 `run_metadata.requested_status=success`。删除或损坏盘点记录会失败关闭为 `partial`。
- `partial`：仍有可读材料或部分产物，但存在未决证据、门控失败、合同缺口或写入问题。
- `blocked`：没有可读证据块，或关键运行条件不成立。

## 3. `result.json`

保留原 `case_id` 和 `output_contract`，并包含：

| 字段 | 内容 |
|-|-|
| `status` | `success` / `partial` / `blocked` |
| `sources` | 实际使用块的 `source_id`、`paragraph_id`、`location`、页码和章节；不再截断为前 100 块 |
| `uncertainty` | 盘点警告、材料缺口、未决证据、合同未映射字段和写入错误的合并结果 |
| `change_records` | `inspect`、Agent 在 `run_metadata` 中记录的真实动作、`finalize` 实际结果 |
| `artifacts` | 实际写入的相对文件名 |
| `validation` | 本地通过状态、检查数和阻断项；不是官方分数 |
| `output_contract` | 原始合同对象，不被草稿或运行元数据覆盖 |

合同声明的顶层字段按字段名填充：

| 字段名包含 | 填充内容 |
|-|-|
| `matrix` | 比较矩阵对象或 JSON 字符串，保持原字段类型 |
| `evidence` / `anchor` | 证据图对象或 JSON 字符串 |
| `gap` / `contribution` | 空白—贡献图对象或 JSON 字符串 |
| `reference` / `bibliograph` | 参考文献文本 |
| `main_result` / `draft` / `introduction` / `related_work` / `markdown` / `text` | 渲染后的最终稿 |

无法映射的字段会列入 `unfilled_contract_fields` 并阻止 `success`，无论原值为空还是 `TODO` 等占位符。Agent 应先阅读实际合同；确需原样保留的合同字段必须显式列入 `run_metadata.contract_passthrough`，并在 `run_metadata.uncertainty` 中说明理由。不得随意改名、删除字段或用非空占位符绕过映射。

## 4. 规范工作文件和最终产物

工作区必须包含：

- `related_work_matrix.json`
- `gap_and_contribution_map.json`
- `evidence_map.json`
- `introduction_draft.md`
- `source_blocks.json`、`case.json`、`inspection_record.json`
- 可选 `run_metadata.json`：`requested_status`、`uncertainty`、`change_records`、`contract_passthrough`

输出目录包含：

| 文件 | 验证方式 |
|-|-|
| `introduction_related_work.md` | 不含内部标记，引用格式与矩阵一致 |
| `introduction_draft.md` | 与接受门控的工作稿一致 |
| `related_work_matrix.json`、`gap_and_contribution_map.json`、`evidence_map.json` | 写后重新读取并与工作区对象比较 |
| `references.md`、`citation_map.json` | 覆盖矩阵中的工作并保留来源映射 |
| `references.bib` | 仅 LaTeX 引用模式生成 |
| `domain_report.json` | 预写作与成文的合并门控结果 |
| `validation_report.json` | 领域结果、合同、写入和文件 SHA-256 |
| `result.json` | 最终汇总 |

写入采用同目录临时文件替换，拒绝覆盖符号链接。只有实际写入的文件进入 `artifacts`。

## 5. 输入解析边界

- 文本严格按 UTF-8 解码；非法编码不会被替换字符静默掩盖。
- JSON 材料保留字段路径前缀；正文段落按空行切分。
- PDF 优先使用环境已有的 PyMuPDF，其次 `pdftotext`；无文字层时明确请求 OCR 或降级。
- DOCX 使用标准库 ZIP/XML 提取普通正文段落；复杂对象不保证完整。
- 段落 ID 在同一来源内全局递增，跨 PDF 页面不重复。
- 非 UTF-8、损坏、超大、符号链接和不支持格式逐文件记录，不使其他可读材料失效。

## 6. 提交与预算

提交包最多 50 个 UTF-8 文本文件，单文件 ≤500 KB，总量 ≤2 MB，不允许符号链接。执行预算为 64 次模型请求、900 秒、单次响应 16384 tokens（含推理）。因此先写保底结果，再按阻断码做局部修正，避免最后一次性组装。

不得提交预制正式答案、隐藏案例输出、虚构基准、伪造运行记录或凭据。`examples/` 和 `demo` 均为合成接口示例。GitHub 附加项要求根目录 `GITHUB_URL.txt` 第一行为未登录可访问链接，第二行为本题相对文件路径；本地修改只有同步到该公开地址后，评审才能看到新版。
