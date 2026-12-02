# 2026 玻尔高校挑战赛 · 郑大分站赛第一期 ｜ 作品索引

本仓库收录该期十道赛题的 Skill 作品。每个目录都是一个可独立安装运行的 Skill，互不依赖，均为纯 Python 标准库实现（无第三方依赖、无需联网）。

| 赛题 | 目录 | Skill 名称 |
|-|-|-|
| 阅读01｜文献文档解析 | [`01_阅读01_文献文档解析`](./01_阅读01_文献文档解析) | `paper-layout-reader` |
| 阅读03｜文献翻译 | [`02_文献翻译`](./02_文献翻译) | `paper-translation` |
| 阅读10｜文献总结与结构化笔记 | [`03_阅读10_文献总结与结构化笔记`](./03_阅读10_文献总结与结构化笔记) | `paper-evidence-notes` |
| 阅读14｜Nanopublication | [`04_Nanopublication`](./04_Nanopublication) | `nanopublication` |
| 阅读15｜文献知识图谱构建 | [`05_阅读15_文献知识图谱构建`](./05_阅读15_文献知识图谱构建) | `paper-knowledge-graph` |
| 写作02｜学术语言润色 | **本目录（根）** | `academic-language-polish` |
| 写作04｜参考文献与引用管理 | [`07_参考文献与引用管理`](./07_参考文献与引用管理) | `citation-management` |
| 写作08｜引言与相关工作写作 | [`08_引言与相关工作写作`](./08_引言与相关工作写作) | `evidence-grounded-introduction` |
| 写作09｜方法与实验章节写作 | [`09_写作09_方法与实验章节写作`](./09_写作09_方法与实验章节写作) | `methods-section-writer` |
| 写作13｜LaTeX 写作与编译 | [`10_写作13_LaTeX写作与编译`](./10_写作13_LaTeX写作与编译) | `latex-build-checker` |

**每个目录的看点**：`SKILL.md` 是入口（含 `name`/`description` 元信息、触发条件、输入输出与异常处理）；`references/` 放判定规则与输出契约；`scripts/` 是实际执行的工具；`examples/`（或 `tests/fixtures/`）是最小示例，均已标注为示例而非正式案例结果。

每个 Skill 的共同设计取向：**把"不可核对"的部分交给脚本判定，把"需要判断"的部分留给模型**——凡是能写成硬约束的（数值是否被改、引用是否指向真实条目、编号是否连锁更新、证据能否回查原文），都做成脚本检查；凡是需要领域判断的（该不该合并两个术语、哪处是权威值），都显式留给人确认，并在 `uncertainty` 里记下来。

---

# academic-language-polish ｜ 学术语言润色

> 上方为仓库索引；以下为本目录（根）所存放的「写作02｜学术语言润色」作品说明。

把一份学术稿件改成"语法正确、术语统一、语域得体"的版本，同时**不改变作者的主张**，并交出可逐条复核的修改说明。

适配 2026 玻尔高校挑战赛 · 郑大分站赛第一期「写作02｜学术语言润色」。技能本身不绑定赛事，任何需要"润色 + 修改记录"的场景都可直接用。

## 它解决什么

基础 Agent 润色时最典型的四种失败：

1. **整段重写**，改完读着顺，但作者的限定词没了
2. **术语漂移**，引言叫 `miR-21`、方法叫 `miR21`
3. **数字被顺手改**，`0.05` 变 `0.5`，`mg/kg` 变 `mg/kg/day`
4. **没有任何修改记录**，作者无法判断该不该接受

本技能用脚本把 1/3 变成可检测的硬约束（`invariants.py`），用术语表把 2 变成流程前置步骤，用 `changes.tsv` 把 4 变成强制产出。

## 快速开始

无需安装、无需联网、无需 API key，Python 3.9+ 标准库即可。

```bash
python3 scripts/inventory.py  --input /input --work /app/work
python3 scripts/term_scan.py  --work /app/work
# 裁定 terms.csv：填 canonical，status 改 locked / waived
# 逐句润色，写 changes.tsv（含 no_change 行）
python3 scripts/run_checks.py --work /app/work --output /app/output   # 校验→组装→自查
```

`run_checks.py` 把最后三步串起来，退出码非 0 就不用往下走；三步也可以分开跑：

```bash
python3 scripts/invariants.py  --work /app/work --changes /app/output/changes.tsv
python3 scripts/build_result.py --work /app/work --output /app/output --status ok
python3 scripts/audit.py       --work /app/work --output /app/output
```

详细说明见 `SKILL.md`。

## 目录

```
SKILL.md                      主入口：何时用、怎么用、失败怎么办
references/
  edit-types.md               修改类型标签 + 最小编辑原则
  hedge-guide.md              限定强度四级表 + 否定范围 + 因果降级
  register-guide.md           五种文体语域 + 口语/绝对化/中式英语词表
  output-contract.md          result.json 字段、violation code 与枚举
  example.md                  最小示例（虚构，已标注，输出可直接复现）
scripts/
  lib_common.py               文本工具、token 抽取、限定强度画像
  inventory.py                盘点输入、切段切句、稳定编号
  term_scan.py                术语候选扫描（缩写/大小写/连字符/双语/符号）
  invariants.py               不变量校验（本项目核心）
  build_result.py             组装 result.json 与交付文件
  audit.py                    九项自查
  run_checks.py               校验→组装→自查 一次跑完
assets/
  terms-template.csv          术语表空模板
  style-rules.yaml            可扩展词表（脚本启动时合并）
```

## 三个核心机制

**术语表前置**：`term_scan.py` 先扫出"需要裁决的地方"（缩写首现、大小写不一致、连字符混用、双语配对、高频短语），模型裁定后写 `locked`，`audit.py` 的 C3 检查强制改文里只出现 `canonical`。术语不是润色完再统一，是润色前就锁死。

**不变量三层校验**：全篇多重集（数字/单位/引用/图表号/公式）＋逐条改动配对（限定强度、否定词数）＋源文改文独立对齐。第三层不读 `changes.tsv`，所以"悄悄改了但没登记""登记的和文件对不上"同样会被抓出来——评审没法靠肉眼发现的那一类，交给机器。

**逐句覆盖**：每句话都要在 `changes.tsv` 里有记录，未改动的写 `no_change`。C2 按句核对（`P08(2/3)` 这种直接点名），避免"只改了前三段就说改完了"。

## 为什么脚本不做润色

润色是判断，不是替换：`could` 该不该留、`we think` 该改成 `we argue` 还是 `we demonstrate`，取决于作者的主张和期刊的惯例。脚本做不了这个决定，硬做就会变成同义词表式的乱改——那正是本技能要防的。

所以分工是：**模型负责改，脚本负责证明它没改错**。脚本只回答"有没有丢东西、有没有加强结论、每处改动能追溯到原文吗"，答案要么过要么不过，不给模糊地带。这也让技能的行为可复现：同一份输入跑两遍，除了时间戳，`result.json` 完全一致。

## 限制

- 只处理文本层。扫描件无文字层时无法 OCR，会如实标 `partial`
- `.docx` 仅提取段落文字，页眉页脚、脚注、批注不处理
- 不做跨语言翻译（"翻译成英文"属另一任务，不触发本技能）
- 术语正确性依赖领域知识，脚本只能保证"一致"，不能保证"选对"；选错时应在 `waived` 说明
- 不检查参考文献真实性（无联网）

## 维护

- 词表扩展改 `assets/style-rules.yaml`，脚本启动时自动合并，无需改代码
- 新增修改类型：在 `references/edit-types.md` 加一行，同时在 `audit.py` 的 `STYLE_SAFE_TYPES` 决定它是否参与过度改写检查
- 版本变更记录在 `change_log`，与 `result.json` 同源

## 版本

`1.1.0` ｜ 修改类型标签 v1 ｜ 输出契约 v2（新增 alignment 层与 15 个 violation code）
