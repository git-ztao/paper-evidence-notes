# 第 8 题 · 引言与相关工作写作

版本 1.0.0 · 阅读附件第 8 题 / 写作08 `product-arena-04-4b82ad21`。入口是 [SKILL.md](SKILL.md)；运行契约、证据表和字段见 [plan.md](references/plan.md)。下列测试输入是人为编写的最小示例，不是赛题案例或提交答案。

把本目录作为独立 Skill 加载给 Agent，请它根据实际底稿和给定文献撰写可编辑的学术引言及相关工作，按任务语言和规范交付。Python 3.10+（本地测试 Python 3.14）即可运行核心工具，无第三方依赖、无网络调用。Agent 负责阅读、原创撰写和语义复核；脚本将证据字段、引文标记和成品反向链接，报告可复现的失败。中文、英文稿件可直接用；其他语言可配置输出小节和判断前缀。默认输出 Markdown；具体模板和额外格式按案例要求在实物上实施。

在本目录运行最小回放：

```sh
python scripts/intro.py --case examples/case.json --root examples --plan examples/plan.json --out ./demo-output
```

预期（示例）：`status=success`，稿件内含引言与按研究路线组织的相关工作，文末参考文献与句末编号一致；`claim-audit.json` 把每句映射到底稿或文献原文，`result.json` 保留示例契约中的 `editor_check`。把示例计划中方法原文里的一个单词改掉再运行，应返回 partial，方法贡献会被挡下，并记录 `ANCHOR_MISMATCH`。这一步验证运行机制，不是对官方案例效果或模型增益的评分。

设计参考：[SkillMedev 的 Literature Review](https://github.com/SkillMedev/skills/blob/main/skills/literature-review/SKILL.md) 按方法/问题做横向比较；[QMMMS 的 Research Grounded Writing](https://github.com/QMMMS/research-skills/blob/main/research-grounded-writing/SKILL.md) 先建立章节证据包，再形成可读稿件。本实现独立编写：先用脚本复验原文定位与元数据，再把句级引文插入稿件，同时保留文献限制→研究空白→自有方法/结果的连线。范围、语义支持和研究设计可比性仍需 Agent/作者从原材料复核。

本版参考 [CaseCoding Academic Writing Skill](https://github.com/CaseCoding/academic-writing-skill/blob/main/SKILL.md) 的先定位再综合思路。逐句约束覆盖对比和空白推论，数值复核保留正负号和常见单位。同一作者年份碰撞时按题名稳定分配 a/b，并同步正文和文末表；专有期刊样式仍须使用实际规范。
