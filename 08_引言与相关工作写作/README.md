# introduction-related-work ｜ 引言与相关工作写作（二次迭代版）

- 官方赛题：`product-arena-04-4b82ad21` ｜ 写作08 ｜ 引言与相关工作写作
- 赛题抓手：**比较矩阵与空白推导链**；四关注点 = 立得住 / 分得清 / 说得实 / 对得上
- 版本：`2.0.0`（2026-12-03 二次迭代）
- 依赖：Python 3.9+ 标准库；不联网、无第三方包、无凭据、无预制答案

## 这次迭代解决了什么

| 问题 | 处理 |
|-|-|
| frontmatter 含非标准字段 `agent_created` | 收敛为官方规范的 `name` + `description` 两字段 |
| 「运行时把 Skill 复制到 `/app/submission`」的指令可能干扰评测目录 | 删除；Skill 只读 `/input`，只写 `/app/work` 与 `/app/output` |
| 领域检查只查字段是否为空，抓不住「引用真实但不支持论断」 | 换成两阶段完整性门控 + 9 类阻断码，含短引原文比对 |
| 脚本异常会向评测环境抛栈 | 所有子命令异常隔离，永远输出结构化 JSON、退出码 0，并降级 `status` |
| `GITHUB_URL.txt` 指向非本人的 0 星仓库，且未指明本题位置 | 改为本人公开仓库中本题目录 + 第二行相对路径 |
| 文档与赛题四关注点脱节 | 新增对齐表、schema、门控说明与端到端示例 |

## 目录

```
SKILL.md                              入口：触发条件、8 步工作流、门控、异常处理
README.md                             本说明
GITHUB_URL.txt                        公开作品链接（第一行链接，第二行 SKILL.md）
references/
  method.md                          领域 schema、比较维度、四关注点判定规则
  output-contract.md                 Harbor 运行契约与 result.json 字段
  evaluation-alignment.md            赛题要求 → 交付物 → 检查项 → 评分维度 对照
scripts/
  pipeline.py                       盘点 / 校验 / 组装 / 自测 / 演练
  specialist.py                     预写作与成文两阶段领域门控
examples/
  minimal.json                      合成最小示例（明确标注非正式结果）
  end_to_end.md                     合成输入 → 调用 → 示意输出（明确标注非正式结果）
```

## 快速开始（本地复跑）

```bash
cd <skill 目录>
python -B scripts/pipeline.py --help
python -B scripts/pipeline.py selftest        # 合成端到端 + 负面注入
python -B scripts/specialist.py --selftest    # 门控正负例
python -B scripts/pipeline.py demo \
  --work /tmp/intro-demo/work --output /tmp/intro-demo/output
```

`selftest` 与 `demo` 只用合成材料，不消耗任何官方案例，也不产生分数。

## 平台运行（Harbor）

```bash
# 1. 盘点并立即写出诚实的 partial result.json
python scripts/pipeline.py inspect  --input /input --work /app/work --output /app/output

# 2. 读 /app/work/{manifest.json,source_blocks.json,task.md}，在 work 目录建立：
#    related_work_matrix.json / gap_and_contribution_map.json
#    evidence_map.json / introduction_draft.md

# 3. 预写作门控
python scripts/specialist.py prewrite \
  --matrix /app/work/related_work_matrix.json \
  --blocks /app/work/source_blocks.json \
  --report /app/work/gate_prewrite.json

# 4. 成文门控
python scripts/specialist.py postwrite \
  --matrix /app/work/related_work_matrix.json \
  --gap-map /app/work/gap_and_contribution_map.json \
  --evidence /app/work/evidence_map.json \
  --draft /app/work/introduction_draft.md \
  --blocks /app/work/source_blocks.json \
  --report /app/work/gate_postwrite.json

# 5. 构造 /app/work/draft.json 后校验、组装
python scripts/pipeline.py validate  --draft /app/work/draft.json --work /app/work --output /app/output
python scripts/pipeline.py finalize  --draft /app/work/draft.json --work /app/work --output /app/output
```

所有路径都可由参数覆盖，便于在干净沙箱里复现同一流程。

## 五份交付物

| 文件 | 作用 |
|-|-|
| `result.json` | 保留 case 的全部 `output_contract` 字段 + `case_id`/`status`/`sources`/`uncertainty`/`change_records`/`artifacts`/`validation` |
| `introduction_draft.md` | 四部分齐备：研究背景 / 相关工作 / 研究空白 / 本文贡献 |
| `related_work_matrix.json` | 分组比较矩阵，含作者、年份、来源、路线、问题、方法、数据、结论、局限、原文短引 |
| `gap_and_contribution_map.json` | 空白推导链（限制 → 支撑工作 → 空白 → 本文如何填补）+ 贡献证据映射 |
| `evidence_map.json` | 论断 → 引用 → 原文短引 的可回链锚点 |

另产出 `validation_report.json`、`domain_report.json`，均为本地校验记录，**不是官方分数**。

## 两阶段完整性门控

| 阶段 | 拦什么 | 典型阻断码 |
|-|-|-|
| `prewrite` | 矩阵残缺、无分组依据、短引不在原文、元数据缺失、维度不成比较 | `incomplete_schema`、`fabricated_reference`、`claim_not_supported`、`gap_not_derived`、`metadata_mismatch` |
| `postwrite` | 四部分缺失、空泛铺垫、无证据夸大、空白未由限制推出、贡献无证据、锚点悬空 | `missing_section`、`generic_framing`、`contribution_unbacked`、`anchorless`、`incomplete_schema` |

任一阻断项存在时，`finalize` 自动把 `status` 从 `success` 降级为 `partial`，并在 `uncertainty` 写明原因。材料确实不足时把句子标 `unverified`/`blocked`，不编造引用。

## 异常处理

| 情形 | 行为 |
|-|-|
| `/input` 缺失、`case.json`/`task.md` 为空 | 继续索引可见材料，`uncertainty` 记录，`status=blocked` |
| PDF 无文字层 / 加密 / 无解析器 | 记 warning，相关块标 `unverified`，产出 `partial` |
| 材料冲突 | 条目标 `conflict`，两种说法都保留 |
| 非 UTF-8、超大文件、符号链接 | 跳过单文件并记 `uncertainty`，不中断流程 |
| 脚本内部异常 | 输出结构化 `blocked` JSON，退出码 0，保留已有 `result.json` |

## 验证记录（本次迭代）

| 轮次 | 内容 | 结果 |
|-|-|-|
| R1 | 结构/合规静态评审：frontmatter、扩展名、编码、尺寸、路径依赖 | 通过 |
| R2 | `pipeline.py selftest` + `specialist.py --selftest`：正面流程 + 3 类负面注入 | 通过 |
| R3 | 干净沙箱端到端 `demo`：模拟 `/input`、`/app/work`、`/app/output` | 通过 |
| R4 | 异常注入：缺输入目录、坏 PDF、非 UTF-8、31MB 超大文件、空 task、无效 draft、门控无参数 | 7/7 通过（均 exit=0 且保留保底结果） |
| R5 | 平台侧 `--dry-run` 预检：challenge 对应、10 个 outputs、无 `skills` 夹带、无不支持扩展名 | 通过（`status=dry_run`），未创建 attempt |

R1–R4 合计 29 项检查全部通过，其中 R2 覆盖 11 类负面注入（伪造短引、虚构来源、无依据空白、贡献无定位、字段缺失、元数据缺失、锚点缺失、悬空锚点、空泛铺垫、缺章节等），均被对应阻断码拦截。

**边界说明**：上述验证能排除提交包自身的格式与运行问题；平台评测侧的裁判服务不可用（回执中的 `JudgeUnavailable`）或独立评测器内部异常（`RuntimeError`，平台未公开堆栈）不属于 Skill 可控制的范围。

详细对照见 `references/evaluation-alignment.md`。

## 借鉴来源（公开 GitHub 项目）

| 项目 | 量级 | 借鉴点 |
|-|-|-|
| `anthropics/skills` | 约 17–20 万星 | frontmatter 仅 `name`/`description`；重材料放 `references/`；脚本可直接执行 |
| `Imbad0202/academic-research-skills` | 约 5 万星 | Stage 2.5 / 4.5 完整性门控；论断级引用锚点；`claim-not-supported` / `anchorless` / `fabricated-reference` 等 HIGH-WARN 分类；人工判断点保留 |
| `Yuan1z0825/nature-skills` | 约 3.4 万星 | 参考文献多源交叉核验、证据链卡片 |
| `stanford-oval/storm` | 约 3 万星 | 预写作组织（大纲/矩阵）与正式写作两阶段分离 |

以上均为设计思路借鉴，未复制其代码或内容；本包脚本为纯标准库独立实现。

## 提交边界

只提交本 Skill 与必要 UTF-8 文本资源，不附预制正式答案、虚构分数或运行日志。三个固定案例、基线对照与评测结果由组织方提供。`GITHUB_URL.txt` 需在未登录浏览器窗口可打开，否则附加分记 0。
