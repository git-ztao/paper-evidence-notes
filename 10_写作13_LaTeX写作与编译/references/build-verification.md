# 真实构建、案例字段与来源

```sh
python scripts/harness_entry.py --input ./work-project --case ./input/case.json --main main.tex --engine pdflatex --out ./result
python scripts/harness_entry.py --input ./work-project --main main.tex --engine tectonic --tectonic-bundle ./local-bundle.tar --out ./result
```

- 入口保留工作稿及配套的可编辑 TeX、模板、参考文献与常见图片/数据文件。每次创建新的 `project-NNN` 和构建目录，不复用旧 PDF 或 aux；中间件放在构建目录，原稿保持不变。只保留本次 `result.json` 列出的成品。扫描未发现的宏动态路径、非标准扩展或外部资产要手动按案例查验。
- 不明确哪个独立稿是最终稿时，传 `--main`，或通过 `--original`/`--revised` 记录对比；不把另一个模板或子章当作主稿。确定实际修复后重跑，按报告核对未授权的数值和引用变动。用 `--require abstract,keywords` 或案例提供的字段列表执行模板必填检查。
- 直接 TeX 引擎禁用 shell escape，启用 `-recorder`；根据实际生成的 `.bcf` 或 `.aux` 调用本地 Biber/BibTeX，保留各轮 argv、退出码、关键辅助文件指纹与日志。`latexmk` 使用 `-norc`，Tectonic 使用 `--untrusted --only-cached`，缓存或本地 bundle 不齐时只交付部分。由隔离的评测环境处理不可信稿件；这些参数本身不代替宿主隔离。
- `reproduce.json` 记录项目、已知依赖、命令、PDF/日志路径和哈希。构建验证和跨机字节级复现是两回事；未知模板/字体版本保持未知。交付前实际打开 PDF，核查版式、符号和图表。对于模板硬性规定或特殊排版，按实际原稿补人工检查。
- 保留真实 `case_id`、状态、来源、不确定性、变更记录，以及案例明确要求的输出字段。新字段由 `--contract-values` 提供实际值，未绑定保留空值并报告。具体嵌套约束、禁止额外字段的格式按案例人工复核，可将审计信息放在允许的侧车。

GitHub 借鉴与实现：

| 上游公开项目 | 在本版中的做法 |
|---|---|
| [alphaXiv OpenResearch / orx-paper](https://github.com/alphaXiv/OpenResearch/blob/main/agent-skills/orx-paper/SKILL.md) | 先确认实际模板和入口，再交付可编辑 TeX；保留工程相对路径，稿件修改和构建日志分别可回查。 |
| [PKU-ASAL CoPaper / latex-final-writer](https://github.com/PKU-ASAL/CoPaper-OpenCode/blob/main/.agents/skills/latex-final-writer/SKILL.md) | 搭建模板工作副本、按指定工具链实际构建，从真实日志检查书目/引用问题。 |
| [Microsoft Discovery / build-research-paper](https://github.com/microsoft/discovery/blob/main/skills/build-research-paper/SKILL.md)、[Tectonic](https://github.com/tectonic-typesetting/tectonic) | 提供可选的现代 TeX 引擎，按本地缓存运行；缺引擎/字体/宏包保留部分状态，不能把静态检查写成编译。 |

本例文件为开发样例，不是官方测试答案。脚本为原项目改进，上游 Skill 不参与运行。

多文件工程：遍历已解析的子文件核对模板必填项、文献引用、重复标签；按主文件目录解析声明的嵌套书目路径，勿将相邻但未加载的 .bib 当作答案来源。参考 [Tectonic](https://github.com/tectonic-typesetting/tectonic) 与 [biblatex](https://github.com/plk/biblatex) 的文件与构建约定。对 Tectonic 诊断保留其实际报错文件（含模板或宏包），不能把模板中的行号套到主文件。
