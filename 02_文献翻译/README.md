# 第 2 题 · 阅读03 · 文献翻译

`paper-translation` 将指定科研材料做成可按段和句复核的双语文本。它在生成前固定原文顺序、句锚和术语；生成后确定性回填对应术语、数值、公式及引文，并将漏译或占位错位留给接管。需要 Agent 完成真实翻译和语义回读。

- 加载入口：[SKILL.md](SKILL.md)。题号 `product-arena-01-5a9928c1`。
- [安装、命令、字段、异常处理、设计来源与可执行示例](references/workflow.md)。核心依赖 Python 3.10+ 标准库；可选 PDF 文字层工具和 OCR 能力见说明。
- 主要输出：`result.json`、可编辑 `bilingual.md`、`glossary.json`、`quality_checks.json`。每段回源，每句保留零基原文跨度、译法依据和错误状态。示例不是比赛案例；平台提供实际输入并运行官方对照。
- 当前版本 1.0.0。目录可独立安装，不依赖其它 skill、本机私人路径或付费翻译服务。
