# methods-section-writer ｜ 方法与实验章节写作

从配置、日志与记录写"方法与实验"章节：先把底稿抽成**带来源（文件:行号）的事实清单**，
再生成章节骨架，最后用脚本校验草稿——每个数值都必须能在底稿里找到。

适配 2026 玻尔高校挑战赛 · 郑大分站赛第一期「写作09｜方法与实验章节写作」。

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

评测环境：`python scripts/harness_entry.py`（`/input` → `/app/output`）。
输入里有草稿则校验，没有则生成 `skeleton.md` + `params.csv`。

## 验证情况

```
tests/selftest.py      24/24 passed  好草稿 PASS、坏草稿七类问题全部命中、可复现
tests/negative_test.py 11/11 passed  缺底稿/缺草稿/坏格式/伪引用/空事实全被拒
scripts/audit.py       PASS
```

坏草稿的七类问题各有独立见证：编造学习率、漏种子、版本漂移、缺运行命令、
限制套话、比较句无基线、无来源标记。

## 已知边界

- 只处理能解析的底稿格式（yaml/json/csv/log/md/txt/ini/toml）；`.parquet`、`.xlsx`
  需先导出为 csv。
- 数字识别会跳过与字母粘连的串（`A100-80G`、`mAP50_95`、`v2017`），因此这些名字里的
  数字不参与"是否有依据"的判断——它们本来就不是测量值。
- 限制条件中的自定义边界只给 `warn`，因为那属于作者判断，底稿不可能有。
- 不生成实验数据、不补做实验；材料缺就标"待作者确认"。

详见 `references/check-codes.md`、`references/section-guide.md`。

## 许可

脚本与文档为本次参赛原创。
