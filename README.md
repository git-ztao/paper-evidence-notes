# 文献证据笔记

`paper-evidence-notes` 接收一篇或多篇实际论文和用户的问题，生成按原文章节组织的笔记、统一的研究字段及可回查的证据。它也能围绕题目的指定范围进行问答、定向翻译、变量提取或结论核验。优先保留结论成立所需的样本、方法、对照、单位和限制条件。

## 使用方法

在**比赛平台**，将本目录的内容作为提交根目录，保证平台上入口是 `/app/submission/SKILL.md`。平台安装到 `/skills/weekly-skill` 后提供 `case.json`、任务和科研材料。运行时读取实际文件及其契约，解析写入 `/app/work`，完成的结果写入 `/app/output/result.json` 及契约要求的附件。动态读入的 `environment/resources.yaml` 由案例或环境提供，路径以现场为准。包内有最小接口示例，正式材料和评测由组织方提供。

在 **Codex 本地**，把整个目录作为名为 `paper-evidence-notes` 的 Skill 放到工作区的 `.agents/skills/paper-evidence-notes`，或使用你的 Codex 已配置的 Skill 位置，目录中应直接看到 `SKILL.md`。如刚安装的 Skill 未出现，开新会话再调用。发送附件或可读路径，可使用下方调用提示。

> 用 $paper-evidence-notes 阅读附件。按论文章节整理研究问题、样本、方法、结果和局限。请核对表 2 的对照组和单位，保留原文位置。输出 JSON 和 Markdown。

在**其他 Agent** 中，加载 `SKILL.md` 并保留相对目录结构。输入包含论文、可选附录、任务问题和可选格式契约。按任务输出实际答案和定位。默认结果结构见 [字段字典](references/notes-schema.md)。

- [最小调用示例](references/example.md) 提供可复制的短输入、调用和示意输出。
- [读取与回退](references/reading.md) 说明 PDF 物理页、原文版面和异常处理。
- [输出契约与自查](references/output-contract.md) 说明状态、结果字段和对照评测方法。
- [GitHub 调研](references/research-sources.md) 记录实现采用的方法、固定提交链接和适用边界。

## 依赖与版本

本技能版本 `1.0.0`，笔记结构版本 `1.0`。脚本以 Python 3.9 及更高版本运行，`audit_notes.py` 和文本、Markdown、DOCX、CSV/TSV、JSON 索引使用标准库。PDF 文本索引使用环境已有的 PyMuPDF（`pymupdf`）、Poppler（`pdfinfo` 和 `pdftotext`）或 pypdf。按需渲染 PDF 页使用 PyMuPDF 或 Poppler（`pdfinfo` 和 `pdftoppm`）。工具路径和版本以现场为准，清单记录实际后端及版本。脚本在本地运行，评测环境依赖已有工具。需要补齐本地 PDF 后端时，可在自己的隔离环境中运行 `python -m pip install pymupdf`。已有可用后端时可直接运行。[PyMuPDF on PyPI](https://pypi.org/project/PyMuPDF/) · [Poppler](https://poppler.freedesktop.org/) · [pypdf on PyPI](https://pypi.org/project/pypdf/)

在工作中保留对应的 `manifest.json` 与 `anchors.jsonl` 供复核。`scripts/index_source.py` 默认最多索引每轮 120 个物理页和 200 万字符，可按任务选页并查看覆盖清单。三个脚本的参数可用 `python scripts/脚本名.py --help` 查看。遇到全图扫描、加密、表格公式丢失或特定页不可读时，按具体原因回退。可打开的原页用于视觉复核，也可选用环境已有的 OCR，并记录实际覆盖和状态。当前版本对原文短摘和字段完整性做机械核验，版面、图表和证据能否支持结论需要回读原件。

维护模板、字段或 CLI 时同步更新字段字典和最小示例，重跑正常输入及错锚点两条路径。对照试验方法见输出契约。仓库公开后，在提交根 `GITHUB_URL.txt` 第一行填写该版本作品的公开 GitHub 链接。若链接指向含多个作品的仓库，第二行可写本作品的相对路径，并用未登录窗口确认链接可读。
