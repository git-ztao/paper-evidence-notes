# 真实构建、案例字段与来源

```sh
python scripts/harness_entry.py --input ./work-project --baseline ./original-project --case ./input/case.json --main main.tex --engine pdflatex --out ./result
python scripts/harness_entry.py --input ./work-project --main main.tex --engine tectonic --tectonic-bundle ./local-bundle.tar --out ./result
```

- 入口保留工作稿及配套的可编辑 TeX、模板、参考文献与常见图片/数据文件。每次创建新的 `project-NNN` 和构建目录，不复用旧 PDF 或 aux；中间件放在构建目录，原稿保持不变。只保留本次 `result.json` 列出的成品。扫描未发现的宏动态路径、非标准扩展或外部资产要手动按案例查验。
- 不明确哪个独立稿是最终稿时，传 `--main`，或通过 `--original`/`--revised` 记录对比；不把另一个模板或子章当作主稿。确定实际修复后重跑，按报告核对未授权的数值和引用变动。用 `--require abstract,keywords` 或案例提供的字段列表执行模板必填检查。
- 直接 TeX 引擎禁用 shell escape，启用 `-recorder`；根据实际 `.bcf`/`.aux` 和 `backend=` 选项调用本地 Biber/BibTeX/BibTeX8，保留每轮 argv、退出码、独立日志与辅助文件指纹。全部引擎/后端调用共享默认 600 秒预算。`latexmk` 使用 `-norc`，Tectonic 使用 `--untrusted --only-cached -Z continue-on-errors`，缓存或本地 bundle 不齐时只交付部分。由隔离环境处理不可信稿件；这些参数本身不代替宿主隔离。
- `reproduce.json` 记录项目、已知依赖、命令、PDF/日志路径和哈希。构建验证和跨机字节级复现是两回事；未知模板/字体版本保持未知。交付前实际打开 PDF，核查版式、符号和图表。对于模板硬性规定或特殊排版，按实际原稿补人工检查。
- 保留真实 `case_id`、状态、来源、不确定性、变更记录，以及案例明确要求的输出字段。新字段由 `--contract-values` 提供实际值，未绑定保留空值并报告。最终写盘前递归处理 `required/properties/items/additionalProperties`；严格禁止额外字段时，`result.json` 只保留允许字段，完整审计写入 `run-record.json`，契约未完成项同步降低状态并补充原因。

GitHub 借鉴与实现：

| 上游公开项目 | 在本版中的做法 |
|---|---|
| [alphaXiv OpenResearch / orx-paper](https://github.com/alphaXiv/OpenResearch/blob/main/agent-skills/orx-paper/SKILL.md) | 先确认实际模板和入口，再交付可编辑 TeX；保留工程相对路径，稿件修改和构建日志分别可回查。 |
| [PKU-ASAL CoPaper / latex-final-writer](https://github.com/PKU-ASAL/CoPaper-OpenCode/blob/main/.agents/skills/latex-final-writer/SKILL.md) | 搭建模板工作副本、按指定工具链实际构建，从真实日志检查书目/引用问题。 |
| [Microsoft Discovery / build-research-paper](https://github.com/microsoft/discovery/blob/main/skills/build-research-paper/SKILL.md)、[Tectonic](https://github.com/tectonic-typesetting/tectonic) | 提供可选的现代 TeX 引擎，按本地缓存运行；缺引擎/字体/宏包保留部分状态，不能把静态检查写成编译。 |

本例文件为开发样例，不是官方测试答案。脚本为原项目改进，上游 Skill 不参与运行。

多文件工程：遍历子文件核对模板必填项、文献、图件和重复标签；字面 `\input/\include` 按出现位置展开为事件流，统一推演图、表、公式与章节编号，证据位置仍取原文件行号。动态宏路径不猜测。按主文件目录解析声明的嵌套书目路径，勿将相邻但未加载的 `.bib` 当作答案来源。日志中的模板/宏包路径保留原相对形式；只有 `!` 而没有文件栈证据时不强行归到主文件。

真实工作稿审计：用 `--baseline` 指向原始工程。目录对比排除任务和构建缓存，按哈希记录新增、删除、修改；文本改动写入 `changes.diff`，前后哈希写入 `change_log`。`staged_project` 只表示复制，不表示科研内容已修改。`scripts/selftest.py` 覆盖正常、边界、故障和包体规则，但其驱动替身测试不等于真实 TeX 发行版集成测试。
