---
name: methods-section-writer
description: 依据配置、日志与记录写"方法与实验"章节：先把事实底稿抽成带来源（文件:行号）的清单，再生成章节骨架，最后用脚本校验草稿——每个数值都必须能在底稿里找到，每个复现所需字段都必须写到。当任务需要撰写或校对方法/实验/参数/复现/限制章节，或需要判断草稿里有没有编造数值时使用。
---

# 方法与实验章节：写得全、写得准、做得着、说得住

这一章最容易出的错不是文笔，而是**数字**：为了句子顺，把 0.01 写成 0.05；为了段落完整，
补一个"batch size 32"；为了让结果好看，把 v2017 写成 v2021。所以本技能的顺序是
**先钉事实，再写字，最后用脚本抓假**。

## 在评测环境里怎么跑（优先）

```bash
python scripts/harness_entry.py            # --input /input --out /app/output
```

行为分两种，由输入决定：

- 输入里有草稿（文件名含 `draft` 或 `草稿`）→ **校验草稿**，输出 `findings`；
- 输入里只有底稿（config/log/csv/notes）→ **生成 `skeleton.md` + `params.csv`**，
  缺的字段标成 `待作者确认`。

`status=partial` 时必读 `findings`：每条都给出 `行号`、`为什么错`、`怎么改`。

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
| 写得准 | 草稿里每个数值必须在底稿中存在 → `INVENTED_NUMBER`；单位不一致 → `UNIT_MISMATCH`；版本漂移 → `VERSION_DRIFT` | 只写底稿里的数；没有就写"未报告" |
| 做得着 | 复现四要素（种子/环境/命令/数据）缺一 → `REPRO_INCOMPLETE` | 给全版本、命令、种子 |
| 说得住 | 限制段落只有套话 → `LIMIT_VAGUE`；比较句缺基线或指标 → `CLAIM_UNSUPPORTED` | 把限制写成"当…时，该方法不适用，因为…" |

## 写作顺序（别跳步）

1. 跑 `facts.py`，看 `gaps`：缺什么就已经知道了。
2. 跑 `plan_sections.py`，在骨架上写正文；每个数值后面带 `[文件:行号]`。
3. 跑 `check_draft.py`，把 `ERROR` 全清掉；`warn` 逐条判断。
4. 对 `gaps` 里的字段，在正文或致谢里写"待作者确认"，不要用常识补。
5. 交付：章节正文 + `params.csv` + `facts.json`（审稿人可回查每个数）。

## 输出契约（result.json）

`case_id`、`status`、`status_reason`、`inputs`、`facts`、`gaps`、`findings`、
`checks`、`artifacts`、`uncertainty`。字段含义见 `references/output-contract.md`。

## 明确不做的事

- 不猜参数：底稿没有的，一律不写数值。
- 不把 `train.log` 里的 `mAP50=0.512` 写成 `51.2%` 以外的形式（单位随底稿）。
- 不为"读起来顺"合并两个不同条件下的结果；条件不同就分开写。
- 不把"未来工作"当限制条件。

## 文件清单

```
scripts/facts.py          底稿 → 事实清单（含文件:行号）
scripts/plan_sections.py  事实 → 章节骨架 + 参数表
scripts/check_draft.py    草稿 × 事实 → 9 类检查
scripts/harness_entry.py  评测入口
tests/                    自测（好/坏草稿）+ 负向测试
```

## 参考

- `references/check-codes.md` — 每个检查码的含义、判据与改法
- `references/section-guide.md` — 各小节该写什么、常见漏项
- `references/output-contract.md` — 字段说明
- `references/example.md` — 好/坏草稿的对照（示例，非正式答案）
