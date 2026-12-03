# 赛题要求 → 实现 → 可复核证据 对照表

> 用途：让评审不必读代码就能逐条对照「题目要求 → 本 Skill 在哪里做 → 用什么检查证明」。
> 官方四维评分：实际效果 40 / 使用增益 25 / 创新增益 15 / 可靠体验 10 / 生态贡献 10，GitHub 公开链接 +5。

## 1. 四关注点逐条对齐

| 关注点 | 题面原文要点 | 本 Skill 的落地 | 可复核的检查项 |
|-|-|-|-|
| 立得住 | 背景指向真实研究脉络与具体未解决问题，非「近年来受到广泛关注」式空转 | `introduction_draft.md` 背景段 + `evidence_map.json` 锚点 | `draft.section.background`、`draft.no_generic_framing`、`draft.has_anchors` |
| 分得清 | 按问题、方法或技术路线分组比较，准确转述结论、适用条件与局限 | `related_work_matrix.json` 的 `grouping_basis` 与 5 个比较维度 | `matrix.grouping_basis`、`matrix.common_dimensions`、`work[*].quote_in_source` |
| 说得实 | 空白由已引文献的缺口推出，说明本文如何填补；断言有证据或标为作者判断 | `gap_and_contribution_map.json` 的 `gap_chain` | `gap[*].supported_by_known`、`gap[*].limitation_traced`、`gap[*].addressed` |
| 对得上 | 贡献与实际方法/图表/实验结果一一对应；引用覆盖与元数据逐条可核 | `contributions` + `evidence_map.json` 的论断级锚点 | `contribution[*].evidence_locator`、`anchor[*].quote_in_source`、`draft.anchors_resolve` |

## 2. 五个可选方向覆盖

| 方向 | 覆盖方式 |
|-|-|
| 研究背景 | 草稿第一部分；要求具体问题与约束，禁止空泛 |
| 相关工作组织 | 矩阵按 `problem` / `method` / `data_or_setting` / `conclusion` / `limitation` 同维度比较 |
| 研究空白 | `gap_chain`：限制 → 支撑工作 → 推导空白 → 本文动作 |
| 贡献表述 | 每条贡献带 `evidence_location` 与 `scope_limit`，禁止夸大 |
| 引用覆盖 | 每行必填作者、年份、来源、路线、结论、局限；短引逐字回链 |

## 3. 「实际效果 40 分」看什么，本包给什么

| 评分点 | 题面要求 | 本包产出 |
|-|-|-|
| 任务完成度 15 | 四部分齐备且彼此承接 | `introduction_draft.md` 四段结构由 `missing_section` 硬检查 |
| 结果正确性 15 | 转述与原文一致、元数据真实、空白由缺口推出、贡献与结果相符 | 短引逐字比对 + 限制追溯 + 证据定位，9 类阻断码 |
| 结果完整性 5 | 五要素齐全 | 矩阵必填字段 + 至少 3 个共同比较维度 + ≥3 条论断锚点 |
| 结果可核验性 5 | 每条引用能回来源，分组依据/空白推导/贡献对照可独立复核 | `evidence_map.json`、`domain_report.json`、`validation_report.json` 三份独立记录 |

## 4. 「可靠体验 10 分」看什么

| 评分点 | 本包措施 |
|-|-|
| 调用与易用性 3 | `SKILL.md` 8 步命令化流程；`description` 列明触发场景；`README.md` 给完整本地复跑命令 |
| 运行稳定性 4 | 纯标准库；不联网；所有路径可覆盖；所有子命令异常隔离且退出码 0；`inspect` 立即落盘保底结果 |
| 异常处理 3 | 缺输入、坏 PDF、非 UTF-8、超大文件、符号链接、材料冲突、门控失败共 7 类情形均有明确降级路径 |

## 5. 「使用增益 25 / 创新增益 15」的可验证依据

基础 Agent 写引言的典型失效：逐篇摘要拼接、空泛铺垫、空白凭空捏造、贡献夸大、引用与论断不符、没有修改记录。

本包把这些变成**可判定的阻断条件**，而不是靠提示词劝告：

- 矩阵必须先过预写作门控才能成文；
- 每条论断必须有原文短引，且短引必须真实出现在材料里；
- 空白必须至少由两项已引工作的限制推出；
- 贡献必须有具体证据位置和适用范围；
- 草稿中任何 `[W#]`/`[E#]` 都必须解析到真实条目；
- 门控失败自动降级 `status`，不允许输出 `success`。

`selftest` / `demo` 提供正面与负面注入的对照演练：伪造短引、空泛铺垫、无依据空白三类注入均被拦截，可作为「增益可验证性」的本地证据（不冒充官方评测结果）。

## 6. 「生态贡献 10 分」与公开链接

| 评分点 | 本包 |
|-|-|
| 文档完整性 3 | `README.md` + 三份 `references/` + 两份 `examples/`，含 schema、判定规则、异常表、验证记录 |
| 资源可复用性 4 | 两阶段门控与 pipeline 均为通用结构，换赛题只需替换 `specialist.py` 的规则；参数化路径便于他人复跑 |
| 分享推广价值 3 | `GITHUB_URL.txt` 指向本人公开仓库中本题目录；README 标注借鉴的高星项目与借鉴点 |
| GitHub +5 | 第一行链接需未登录可打开，第二行 `SKILL.md` |

## 7. 交付边界自检

- [x] 只有 Skill 本体与必要文本资源，无预制正式答案
- [x] 无虚构分数、基准结果、凭据或运行日志
- [x] 合成示例均显式标注
- [x] 文件数 ≤50、单文件 ≤500KB、总量 ≤2MB、UTF-8、无符号链接
- [x] `SKILL.md` frontmatter 仅 `name` / `description`
- [x] 运行时不写 `/app/submission`
