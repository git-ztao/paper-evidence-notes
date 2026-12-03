# methods-section-writer ｜ 方法与实验章节写作

版本 1.1.0。从配置、日志与记录写方法与实验章节：先抽取带原件定位的候选事实，再由 Agent 生成可编辑稿；末端检查关键量值是否来自对应的实验阶段、参数和直接来源。

适配 2026 玻尔高校挑战赛 · 郑大分站赛第一期「写作09｜方法与实验章节写作」(`product-arena-05-64faa4a2`)。

## 它解决什么

| 要求 | 常见失败 | 本技能的做法 |
|-|-|-|
| 写得全 | 只写能读通的主干，漏 seed/划分/版本 | 底稿有的字段没写进草稿 → `MISSING_PARAM` |
| 写得准 | 为句子顺畅改数字、换算单位 | 数值必须存在于底稿 → `INVENTED_NUMBER` / `UNIT_MISMATCH` / `VERSION_DRIFT` |
| 做得着 | 复现四要素缺项 | `REPRO_INCOMPLETE`（种子/环境/命令/数据） |
| 说得住 | 限制写成"未来工作"；比较句无基线 | `LIMIT_VAGUE` / `LIMIT_UNCONDITIONED` / `CLAIM_UNSUPPORTED` |

## 快速开始

标准库即可，无需联网与 API key。

```bash
python scripts/facts.py         --input config.yaml train.log --out out
python scripts/plan_sections.py --facts out/facts.json --out out
python scripts/check_draft.py   --draft draft.md --facts out/facts.json
```

正式工作流见 [SKILL.md](SKILL.md)。先生成 `skeleton.md`、`params.csv` 和 `facts.json`，再用 [逐行证据计划](references/evidence-workflow.md) 写实际章节并复核：

```sh
python -B scripts/harness_entry.py --input CASE --draft WORK/chapter.md --evidence-plan WORK/evidence-plan.json --out OUTPUT
```

准备阶段只交付事实表和骨架，状态为部分完成。完成的 `methods-and-experiments.md` 和 `evidence-map.json` 可编辑、可逐行回放。不执行记录中的复现命令。

## 验证情况

包内 `examples/` 可直接复跑旧版初筛（均为合成材料）：

```bash
python scripts/facts.py       --input examples/config.yaml examples/train-log.txt --out out
python scripts/check_draft.py --draft examples/draft_good.md --facts out/facts.json   # PASS
python scripts/check_draft.py --draft examples/draft_bad.md  --facts out/facts.json   # FAIL
```

旧版初筛只能发现全局事实池的可疑值，不能放行稿件；新版用实际引文定位、阶段和用途核对交换数字、错表格行、未证实的显著性等情况。示例好草稿的未证实限制仍需作者核对，不是正式通过记录。

## 同类实现与采用的方法

- [K-Dense Scientific Writing](https://github.com/K-Dense-AI/scientific-agent-skills/blob/main/skills/scientific-writing/SKILL.md)：借鉴先建立证据大纲、再写作的次序；本包增加逐行原件引文回放和手稿 SHA-256。
- [ML-EDA Artifact Evaluation Checklist](https://github.com/ml-eda/artifact-evaluation/blob/main/checklist.md)：借鉴为关键结果分别记录命令、目标指标与验证方式；只汇报实际提供的命令和运行证据，不把“有命令”冒充已经复跑。
- [Aipoch Method Writing](https://github.com/aipoch/medical-research-skills/blob/main/scientific-skills/Academic%20Writing/method-writing/SKILL.md)：借鉴分步骤、用同一技术口径记录单位和条件；将任务不适用与数据缺失分开。

本实现未复制上述项目源码，不以它们作为运行依赖。

## 已知边界

- 只处理能解析的底稿格式（yaml/json/csv/log/md/txt/ini/toml）；`.parquet`、`.xlsx`
  需先导出为 csv。
- 数字识别会跳过与字母粘连的串（`A100-80G`、`mAP50_95`、`v2017`），因此这些名字里的
  数字不参与"是否有依据"的判断——它们本来就不是测量值。
- 正式证据复核要求有数值边界的限制同样能定位原证据。作者判断与实际测量分开标注。
- 不生成实验数据、不补做实验；材料缺就标"待作者确认"。

详见 `references/check-codes.md`、`references/section-guide.md`。

## 许可

脚本与文档为本次参赛原创。

打包说明：示例运行日志使用 `examples/train-log.txt`。真实案例的 `.log` 仍按日志解析；编译与验收产生的原始文件留在工作区，不打入 Skill。
