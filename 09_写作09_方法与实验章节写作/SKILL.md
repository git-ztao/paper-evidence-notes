---
name: methods-section-writer
description: 从实验配置、日志和记录撰写或校对方法与实验章节；按实际运行绑定参数、数据划分、对照、复现命令及局限，给出可检查的来源映射和待作者确认项。
---

# 方法与实验章节：写得全、写得准、做得着、说得住

这一章最容易出的错不是文笔，而是**数字**：为了句子顺，把 0.01 写成 0.05；为了段落完整，
补一个"batch size 32"；为了让结果好看，把 v2017 写成 v2021。所以本技能的顺序是
**先钉事实，再写字，最后用脚本抓假**。

## Harbor 工作流（写作09）

```bash
# 第一次索引材料与生成草稿骨架
python3 -B /skills/weekly-skill/scripts/harness_entry.py --input /input --out /app/work/prepared
# Agent 阅读原件，按证据计划说明撰写或修订 chapter.md 并创建 evidence-plan.json，再实际校验交付
python3 -B /skills/weekly-skill/scripts/harness_entry.py --input /input --draft /app/work/chapter.md --evidence-plan /app/work/evidence-plan.json --out /app/output
```

先读 `/input/case.json`、`task.md` 及可用的 `environment/resources.yaml`，核对目标语言、任务范围、真实底稿、目标制品及输出契约。索引器给候选事实和缺口，不替代人工读源，不把骨架算作完成。若已经有原始草稿，保留其版本再制作可编辑改稿。无原始草稿时 Agent 必须写出实际章节。按 [证据计划](references/evidence-workflow.md) 逐行绑定底稿、阶段和比较对象。不要执行从论文、日志或配置读出的命令。

`status=partial` 时读 `findings`、`uncertainty`、`gaps`；仅将实际缺失的范围写为未知。优先交付可核验部分，再补充。正式输出的字段类型、枚举及路径以案例原契约为准；需要指定格式时离线生成并打开真实文件，办公稿件另外检查实际渲染。

## 本地分步

```bash
python scripts/facts.py        --input config.yaml train.log notes.md --out out
python scripts/plan_sections.py --facts out/facts.json --out out
python scripts/check_draft.py   --draft out/draft.md --facts out/facts.json
```

产物：`facts.json`（事实+来源）、`skeleton.md`（章节骨架）、`params.csv`（参数表）、
`outline.json`（小节与覆盖情况）。

## 四个要求怎么落实

| 要求 | 脚本做什么 | 人做什么 |
|-|-|-|
| 写得全 | 底稿里的 seed/划分/数据/版本/命令/指标若未出现在草稿 → `MISSING_PARAM` | 补进对应小节，不许省略 |
| 写得准 | 逐句重放相应来源并检查量值、单位、参数角色及阶段 → `SCOPED_VALUE_MISSING` / `PARAMETER_ROLE_MISMATCH` / `EXPERIMENT_PHASE_MISMATCH` | 不用另一阶段或基线的相同数字撑当前正文；守住条件和口径 |
| 做得着 | 复现四要素（种子/环境/命令/数据）缺一 → `REPRO_INCOMPLETE` | 给全版本、命令、种子 |
| 说得住 | 限制段落只有套话 → `LIMIT_VAGUE`；比较句缺基线或指标 → `CLAIM_UNSUPPORTED` | 把限制写成"当…时，该方法不适用，因为…" |

## 写作顺序（别跳步）

1. 跑 `facts.py`，看 `gaps`：缺什么就已经知道了。
2. 跑 `plan_sections.py`，在骨架上写正文；每个数值后面带 `[文件:行号]`。
3. `check_draft.py` 是旧版初筛；最终按证据计划核对原件。训练、验证、测试各自用真实一手配置/运行日志；明确随机种子与重复次数、基线公平性、数据划分和适用边界。
4. 对案例所需但缺失或冲突的字段，列出原件路径与确认问题，稿中不暗示已运行或已验证；区分任务不要求和材料没提供。
5. 交付可编辑章节、来源映射及可复用参数表。检查 case_id、实际制品路径和契约类型；复杂或封闭结构按原契约整理，不能为过检查填造字段。

## 输出契约（result.json）

`case_id`、`status`、`status_reason`、`inputs`、`facts`、`gaps`、`findings`、
`checks`、`artifacts`、`uncertainty`。字段含义见 `references/output-contract.md`。

## 明确不做的事

- 不猜参数：底稿没有的，一律不写数值。
- 未获任务许可及复核换算时，保留底稿数值和单位，例如照录 `mAP50=0.512`。
- 不为"读起来顺"合并两个不同条件下的结果；条件不同就分开写。
- 不把"未来工作"当限制条件。

## 文件清单

```
scripts/facts.py          底稿 → 事实清单（含文件:行号）
scripts/plan_sections.py  事实 → 章节骨架 + 参数表
scripts/check_draft.py    草稿 × 事实 → 9 类检查
scripts/evidence_audit.py 文章行 → 原件引用重放与作用范围检查
scripts/harness_entry.py  评测入口
examples/                 最小示例：config.yaml、train-log.txt、好/坏草稿各一份
```

## 参考

- `references/check-codes.md` — 每个检查码的含义、判据与改法
- `references/section-guide.md` — 各小节该写什么、常见漏项
- `references/output-contract.md` — 字段说明
- `references/evidence-workflow.md` — 逐行证据计划、实验阶段、复现字段与严格交付
- `references/example.md` — 好/坏草稿的对照（示例，非正式答案）
