# 文献证据笔记

`paper-evidence-notes` 匹配第 3 题「阅读10｜文献总结与结构化笔记」(`product-arena-06-6d8cf72b`)。接收一篇或多篇论文及可选问题，产出原章笔记、统一字段的论文卡片和可回查证据。优先保留结论成立所需的样本、方法、对照、单位和限制条件。

## 使用方法

在**比赛平台**，将本目录的内容作为提交根目录，保证平台上入口是 `/app/submission/SKILL.md`。平台安装到 `/skills/weekly-skill` 后提供 `case.json`、任务和科研材料。运行时读取实际文件及其契约，解析写入 `/app/work`，完成的结果写入 `/app/output/result.json` 及契约要求的附件。动态读入的 `environment/resources.yaml` 由案例或环境提供，路径以现场为准。包内有最小接口示例，正式材料和评测由组织方提供。

在 **Codex 本地**，把整个目录作为名为 `paper-evidence-notes` 的 Skill 放到工作区的 `.agents/skills/paper-evidence-notes`，或使用你的 Codex 已配置的 Skill 位置，目录中应直接看到 `SKILL.md`。如刚安装的 Skill 未出现，开新会话再调用。发送附件或可读路径，可使用下方调用提示。

> 用 $paper-evidence-notes 阅读附件。按论文章节整理研究问题、样本、方法、结果和局限。请核对表 2 的对照组和单位，保留原文位置。输出 JSON 和 Markdown。

在**其他 Agent** 中，加载 `SKILL.md` 并保留相对目录结构。输入包含论文、可选附录、任务问题和可选格式契约。按任务输出实际答案和定位。默认结果结构见 [字段字典](references/notes-schema.md)。

- [最小调用示例](references/example.md) 提供可复制的短输入、调用和示意输出。
- [读取与回退](references/reading.md) 说明 PDF 物理页、原文版面和异常处理。
- [输出契约与自查](references/output-contract.md) 说明状态、结果字段和对照评测方法。
- [GitHub 调研](references/research-sources.md) 记录实现采用的方法、固定提交链接和适用边界。
- [导出和检索](references/reuse.md) 说明如何从已复核笔记生成 Markdown、论文卡片和 JSONL，并按字段、术语或章节查询。

## 依赖与版本

本技能版本 `1.1.0`，保留笔记结构版本 `1.0`，新增可选的严格检查字段。脚本以 Python 3.9 及更高版本运行。审计、导出、检索及 JATS/XML、文本、Markdown、DOCX、CSV/TSV、JSON 索引使用标准库。PDF 文本索引使用环境已有的 PyMuPDF（`pymupdf`）、Poppler（`pdfinfo` 和 `pdftotext`）或 pypdf。按需渲染 PDF 页使用 PyMuPDF 或 Poppler（`pdfinfo` 和 `pdftoppm`）。工具版本以现场为准，清单记录实际后端及版本。需要补齐本地 PDF 后端时，可在自己的隔离环境中运行 `python -m pip install pymupdf`。

保留对应的 `manifest.json` 与 `anchors.jsonl` 供复核。`index_source.py` 默认每轮最多 120 个物理页和 200 万字符。脚本的参数可用 `--help` 查看。全文扫描、加密、表格公式丢失时按实际原因回退；可用原页阅读器或环境已有的 OCR，记录实际覆盖和状态。机械审计检查定位、原件字节和数据结构；Agent 回读版面、图表及语义支撑。

维护模板、字段或 CLI 时同步更新字段字典和最小示例，重跑正常输入及错锚点两条路径。对照试验方法见输出契约。当前 `GITHUB_URL.txt` 留空：原仓库公开首页当前是另一题作品，没有指向本次修改的阅读10版本。发布相应版本后，在提交根 `GITHUB_URL.txt` 第一行填对应的公开链接；若必须定位仓库中的作品目录，按题面给出路径并用未登录窗口确认能打开正确作品。
