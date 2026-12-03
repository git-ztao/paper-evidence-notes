# Runtime output contract（Harbor）

## 1. 位置与职责

| 项 | 约定 |
|-|-|
| Skill 安装位置 | `/skills/weekly-skill`（由评测环境完成，Skill 自身不写该路径） |
| 原始输入 | `/input/case.json`、`/input/task.md` 与 `/input` 下的真实材料 |
| 工作目录 | `/app/work`（索引、中间 JSON、草稿、门控报告） |
| 最终产物 | `/app/output`，含 `result.json` 与五份交付物 |
| 提交根 | `/app/submission/SKILL.md` 由提交包提供；**运行时不得写入 `/app/submission`**，避免干扰评测装配 |

必须在读完 `/input/case.json`、`/input/task.md` 和每一份真实材料之后再动手，不得依据文件名、题目标签或 `examples/` 里的合成内容推断答案。

## 2. `result.json`

必须保留 case 原始 `output_contract` 的**每一个字段**，并追加：

| 字段 | 要求 |
|-|-|
| `case_id` | 原样取自 case，禁止编造 |
| `status` | `success` / `partial` / `blocked`；宁可降级，不得高报 |
| `sources` | 用到的文件、source ID、段落 ID、位置 |
| `uncertainty` | 缺失、歧义、冲突、未核验项；必须具体 |
| `change_records` | 实际动作、使用的工具、真实结果 |
| `artifacts` | 实际写到 `/app/output` 的相对路径列表 |
| `validation` | 本地 schema/证据/领域检查结果，**不是官方分数** |

`pipeline.py inspect` 在盘点后立即写入一份诚实的 `partial` `result.json`；后续任一步失败，这份结果仍然存在。`finalize` 在校验或门控未通过时自动把 `success` 降级为 `partial` 并追加 `uncertainty` 说明。

## 3. 产物清单

| 文件 | 说明 |
|-|-|
| `result.json` | 见上 |
| `introduction_draft.md` | 四部分齐备的引言与相关工作 |
| `related_work_matrix.json` | 分组比较矩阵 |
| `gap_and_contribution_map.json` | 空白推导链 + 贡献证据映射 |
| `evidence_map.json` | 论断—引用—原文回链 |
| `validation_report.json` | 本地 schema/证据检查 |
| `domain_report.json` | 两阶段领域门控报告（含阻断码） |

## 4. 资源约束（提交包）

- 最多 **50 个 UTF-8 文本文件**，单个 **≤500 KB**，总量 **≤2 MB**，不允许符号链接。
- 只使用平台允许的纯文本扩展名；运行时输入可以是 PDF/Office，但 Skill 资源必须是文本。
- 运行时产物可以是二进制；提交包内不行。
- 需要可编辑 Office / 幻灯片 / 图表产物时，按任务要求附真实渲染的 PDF/PNG 预览；本赛题不要求。

## 5. 执行预算

64 次模型请求、900 秒、单次响应 16384 tokens（含推理）。因此：

- 先落盘 `partial` 结果，再逐步改进，不要把所有工作压到最后一步。
- 脚本不承担需要领域判断的润色/改写，只做可判定的检查，保证可复现、低耗时。
- 门控失败时优先修正最少的条目，不重跑整个流程。

## 6. 真实性与安全

- 实际输入文件与原文是唯一依据；不补造数据、不虚构基准分数、不伪造软件状态。
- 不提交预制正式答案、隐藏案例输出、虚构日志。
- 不在产物中暴露 API token、凭据、隐藏测试或作者本机私有路径。
- `examples/` 中所有内容都显式标注为合成示例，不得冒充正式案例结果。
- 不联网；无法核验的 DOI / 元数据一律标 `unverified` 并写入 `uncertainty`。

## 7. 公开链接

提交根目录放 `GITHUB_URL.txt`：第一行是未登录即可打开的 GitHub 链接（一个仓库含多个作品时指向本题作品所在位置），第二行写提交目录内的相对文件路径（通常为 `SKILL.md`）。链接无效则该附加项记 0，其余评分照常。
