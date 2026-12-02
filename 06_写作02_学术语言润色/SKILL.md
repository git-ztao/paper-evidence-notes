---
name: academic-language-polish
description: 学术语言润色，产出"润色后完整文本 + 逐句修改说明"。用于期刊论文、学位论文、基金申请书、审稿回复与英文摘要的语法修正、术语全篇一致、学术语域调整与语义保持；能逐条给出原文、改文、修改类型与理由，并对数字、单位、引用编号、图表指向与限定强度做机器校验。当用户要求润色、改写、校对、统一术语或"改得像正式论文"，且提供稿件文本或文件时使用。纯内容问答、翻译成另一种语言、代写整段新内容时不使用。
---

# 学术语言润色

润色的底线是**不改变作者的主张**。语法可以修，语域可以调，术语必须统一，但限定强度、数据、单位、引用编号、图表指向必须原样保留；每一处改动都要能回到原文并说清理由。

## 何时用，何时不用

**用**：用户给出一段或一篇稿件（纯文本、Markdown、LaTeX 片段、`.docx`），要求校对、润色、改语域、统一术语、去中式英语、英文摘要打磨。

**不用**：用户只是在问内容、要总结、要翻译成另一种语言、要凭空写一段原本不存在的文字。遇到这类请求，直接回答，不要顺手改稿。

## 输入

按顺序探测，实际存在的才用：

1. `/input/case.json`（案例元数据，可能含 `output_contract`、`case_id`、文件指针）
2. `/input/task.md`（任务说明：目标文体、处理范围、语言、是否双语、交付格式）
3. `/input/environment/resources.yaml`（资源入口，相对路径以该文件所在目录解析）
4. 稿件本身：`.md` `.txt` `.tex` `.docx`，通常与上述文件同目录

`case.json` 里的文件名、`task.md` 里的范围（"只改第 3 节"）优先于任何默认假设。标签写的语言与正文实际语言不一致时，以正文为准并记录差异。

## 输出

- `/app/output/result.json` —— 结构化结果，含 `case_id`、`status`、`changes[]`（原文/改文/类型/理由）、`terms[]`、`invariants`、`manual_review[]`、`uncertainty[]`、`change_log[]`
- `/app/output/polished.md` —— 润色后的完整可编辑文本，段落数与原文一致
- `/app/output/changes.tsv` —— 逐句修改记录，供人工复核
- `/app/output/terms.csv` —— 术语表（含未采用的候选与其原因）

全部用 UTF-8、LF 换行。中间件放 `/app/work`，不要在 `/app/output` 留临时文件。

## 工作顺序

按 1→6 执行，每步都有对应脚本；脚本只做机械判定，判断由你来做。

**1 盘点。** `python3 scripts/inventory.py --input /input --work /app/work`
得到 `units.json`：段落 `P01`、句子 `P01-S03` 的稳定编号。后面所有记录都用这套编号，评审可据此回查。若报 `no manuscript file found`，在 `/input` 下按扩展名再找一遍；确实没有，判 `unable_to_determine` 并写明查看了哪些路径。

**2 先建术语表，再动句子。** `python3 scripts/term_scan.py --work /app/work`
得到 `terms.csv` 候选。逐条裁定：
- 能在原文找到唯一正确写法的，填 `canonical`，`status=locked`
- 同义但都可接受的，选一个作为 `canonical`，其余写进 `variants`
- 判断不了的，`status=waived` 并在 `suggestion` 写原因

**锁定前必须改完**：同一概念在摘要、正文、图表注里写法不一致时，改后只允许出现 `canonical`。缩写首次出现给全称，其后只用缩写。

**3 逐句润色。** 遵守 [最小编辑原则](references/edit-types.md)：能改一个词就不改整句；改整句时在 `reason` 里说明为什么局部修改不够。

按这个顺序过每一句，改到哪一层停手，别顺手往下改：

1. **术语**：命中 `locked` 的写法先统一
2. **硬错**：主谓一致、时态、冠词、介词搭配、单复数、拼写
3. **冗余**：名词化（`perform an analysis of`）、同义堆叠、可有可无的修饰
4. **语域**：口语词、宣传腔、绝对化表述，只降调不升调
5. **句法**：长句切分、指代明确、连接词——不改信息顺序
6. **停手**：结论、因果、范围、限定，一个字都不动；确实要动的写 `needs_human`

必须守住四件事（详见 [限定强度守恒](references/hedge-guide.md)）：
- **强度不漂移**：`may / 可能` 不能变成 `demonstrate / 证明`，反向也不行
- **否定范围不动**：`not all` ≠ `all not`，`does not support` ≠ `does not contradict`
- **数字、单位、引用编号、图表指向逐字保留**
- **不新增事实**：原文没有的数字、比较、因果、文献一律不加

语域按 [文体与语域](references/register-guide.md) 对照目标文体；目标文体不明时按"同行评审的期刊论文"处理并在 `uncertainty` 记录假设。

**4 校验不变量。** `python3 scripts/invariants.py --work /app/work --changes /app/output/changes.tsv`
三层一起看：全篇词表（数字/单位/引用/图表/公式）、逐条改动的强度与否定范围、以及**源文与改文的独立对齐**——第三层不读 `changes.tsv`，所以"改了但没登记""登记的和文件对不上"都会被抓出来。
出现 `NUM_LOST` `CITE_LOST` `HEDGE_STRENGTHENED` `LOG_MISMATCH` 这类 high 项，**先改稿，不要改脚本**。确实是原文有误且任务允许更正的，改回原文并在 `changes.tsv` 的 `reason` 里写明"原文数值有误，按表 2 更正为 X"。各项 code 的含义见 [输出契约](references/output-contract.md#violationscode)。

**5 出结果。** `python3 scripts/build_result.py --work /app/work --output /app/output --status ok --note "首轮"`
脚本会同时在 `work` 与 `output` 里找 `changes.tsv` `terms.csv` `polished.md`，空的、未裁定的候选表不会被当成结果。若 `case.json` 带 `output_contract`，按字段名自动映射；打印 `unmapped contract field(s)` 时，回到 `terms.csv`/`changes.tsv` 补齐对应内容后重跑。输入本身不完整时 `--status ok` 会被自动下调并记入 `change_log`，不要绕过它。

**6 自查。** `python3 scripts/audit.py --work /app/work --output /app/output`
九项检查（C1–C8 加本技能包体积 C9）全 PASS 才提交。`WARN` 可接受但要能解释；`FAIL` 必须修完再走一遍。

**4–6 可以一次跑完**：`python3 scripts/run_checks.py --work /app/work --output /app/output`
依次执行校验、组装、自查，只在"校验全过且审计无 FAIL"时退出码为 0。分开跑也行，但别跳过第 4 步——第 5 步不会因为校验失败而拒绝出活。

## changes.tsv 写法

制表符分隔，一行一句话，**同一段多句拆多行**：

```
unit_id	orig	new	type	reason	term_ids	confidence	needs_human
P03-S02	The results may suggest a trend.	The results suggest a trend.	hedge	删除 may 会加强结论，此处保留原强度，仅调整语序		high	no
P05-S01	...	...	grammar	主谓一致：samples was -> samples were	T03	high	no
```

`type` 取值见 [修改类型标签](references/edit-types.md)。没有改动的句子也要留一行，`type=no_change`，否则覆盖度检查会判 FAIL——这行的作用是证明你**逐句看过**，不是漏掉。

`task.md` 限定范围（如"只润色方法部分"）时，范围外的句子照样各留一行 `no_change`，`reason` 写"按 task.md 仅润色第 3 节，此处未改"。覆盖度检查按全文算，缺行会被判成漏改；而"没改"和"看过但按任务不需要改"是两件事。

## 失败与降级

| 情形 | 处置 | status |
|---|---|---|
| 找不到稿件 | 列出查过的路径，不猜内容 | `unable_to_determine` |
| 输入是 PDF / 扫描件（无文字层） | 说明需先 OCR 或抽文字层，不猜正文 | `unable_to_determine` |
| 部分段落乱码或截断 | 跳过并逐段标注，其余照常润色 | `partial` |
| `.docx` 提取残留标记 | 脚本会剥掉并在 `uncertainty` 记一条 | `partial` |
| 术语表内部冲突且无法判定 | 该条 `waived`，写进 `manual_review` | `ok` |
| 任务要求与"不改变原意"冲突 | 以任务要求为准，在 `reason` 注明 | `ok` |
| 目标文体不明 | 按期刊论文处理，记入 `uncertainty` | `ok` |
| 校验报 `LOG_MISMATCH` / `UNLOGGED_EDIT` | 补登 `changes.tsv`，或把改动撤回 | 修完再走 |

任何情况下都不要：编造未读到的原文、伪造运行日志、把示意输出说成实测结果、声称跑过没跑过的脚本。

## 自查清单（提交前手过一遍）

- [ ] `audit.py` 九项无 FAIL
- [ ] `polished.md` 段落数与原文一致，标题层级未变
- [ ] 每个 `locked` 术语在改文中只以 `canonical` 出现
- [ ] 每条 `changes` 有原文、改文、类型、理由四要素
- [ ] 未改动的句子有 `no_change` 记录
- [ ] 需要作者确认的地方都在 `manual_review`
- [ ] `result.json` 的 `case_id` 与输入一致

## 文件

命令都在**技能根目录**执行；若当前目录不是技能根目录，把 `scripts/...` 换成绝对路径（如 `/skills/weekly-skill/scripts/...`）。脚本自身按 `__file__` 定位依赖，换目录不会失效。

- `scripts/inventory.py` 盘点与切分
- `scripts/term_scan.py` 术语候选扫描
- `scripts/invariants.py` 数字/单位/引用/图表/限定强度校验（含源文↔改文独立对齐）
- `scripts/build_result.py` 组装 result.json
- `scripts/audit.py` 九项自查
- `scripts/run_checks.py` 校验→组装→自查 一次跑完，单一退出码
- `scripts/lib_common.py` 共用工具（仅标准库）
- `references/edit-types.md` 修改类型标签与最小编辑原则
- `references/hedge-guide.md` 限定强度分级与守恒规则
- `references/register-guide.md` 文体语域规则与词表
- `references/output-contract.md` result.json 字段定义
- `references/example.md` 最小调用示例（虚构）
- `assets/terms-template.csv` 术语表空模板
- `assets/style-rules.yaml` 风格规则与词表

依赖 Python 3.9+，仅标准库，无需联网，无需 API key。
