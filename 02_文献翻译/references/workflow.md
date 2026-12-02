# 操作、接口与自查 · v1.0.0

## 使用方式

将整个 `paper-translation` 目录作为 Agent Skill 安装，或让 Agent 读取 `SKILL.md` 并用其中同目录脚本。需要 Python 3.10+（标准库）；PDF 文字层快取使用环境清单里提供的 `pdftotext`（Poppler），`--pdftotext` 可指定可执行程序绝对路径。如果默认命令不在 PATH 且环境已装 `PyMuPDF>=1.24`，自动使用其文字层接口。部分版式须对照 `pdftoppm` 或宿主实际渲染；扫描件仅在环境有 OCR、并能对照原图时接入，输入语言需要相应 OCR 数据。源码不调用在线翻译服务；句译与语义审阅由加载此 Skill 的 Agent 完成。在 Harbor 如工具清单路径不同，以实际环境为准。

Harbor 从 `/input/case.json` 读输入，实际源文件以任务给定路径为准；以下 `/input/material.xml` 仅示意：

```sh
cd /app/work
python3 /skills/weekly-skill/scripts/translate.py normalize /input/material.xml --out normalized.json
# 建立 glossary.json，加载词表后切批；Agent 按下节把每批草稿存到 drafts/
python3 /skills/weekly-skill/scripts/translate.py prepare normalized.json --glossary glossary.json --target zh-CN --out ledger.json --batch-dir batches
python3 /skills/weekly-skill/scripts/translate.py finish ledger.json --case /input/case.json --draft-dir drafts --out /app/output --strict
```

普通本地使用把 Python 脚本、原文、`case.json` 与产物路径改为实际路径。可重复传 `--draft batch-001.json`；`--draft-dir` 只放当前账本的一份每批 JSON，修订覆盖原批文件，不能叠放冲突版本。调整 `--batch-chars` 控制每批预算（默认 1800 个掩码字符；总文本很长时合并相邻批让模型一次处理，避免用光请求）。一长句超过阈值仍保持单独 ID，不截断；过长时先校对边界或保留缺口，不丢尾部。

## 从原件到规范块

`normalize` 的输入为 `.md/.txt`、出版社 `.xml/.nxml/.jats`、有文本层 `.pdf`，或用户核对的 JSON。PDF 自动区块仅是待审核的版面线索，带强制复核标记，不能直接视作排好序的段落。需要调序、跨页合段、补图表/脚注、局部翻译或接入任意案例材料 JSON、结构化抽取/OCR 时，构造以下规范文件再 `normalize reviewed.json --out normalized.json`。`normalize` 输出的 `sources/blocks/warnings` 可直接用作编辑底稿。

```json
{
  "sources": [{"source_id":"src1","file":"actual-input-file-name","sha256":"实际文件字节SHA-256"}],
  "warnings": [],
  "blocks": [{"kind":"body","section":"Methods","text":"已逐字核对的原文", "location":{"source_id":"src1","jats_id":"p3","xml_path":"/article[1]/body[1]/sec[1]/p[3]"}}]
}
```

- 块类型：`title`、`heading`、`abstract`、`body`、`caption`、`table_head`、`table_cell`、`formula`、`footnote`、`reference`、`metadata`、`other`。表格逐格保留表号、行/列和跨行/列值；Markdown 自动路线仅辅助基础管线，不处理复杂跨格 HTML 表。图片里看不到的值不生成空洞结论，按原位置记录。
- 来源记录推荐含原始文件路径、文件哈希和材料中确实存在的 DOI/版本；页面使用物理页序号（从 1 起，不等于页脚印刷号），可另记 `page_label`。分段跨页/栏用 `location.spans` 数组保存原页、区块、边界框或原文跨度，保留排序依据。`.md/.txt` 行号从 1 起，`file_start/file_end` 对应被提取行区间（不是 Markdown 渲染输出字符范围）。JATS 原节点位置由 `xml_path` 和已有 `jats_id` 标识，不生成 PDF 页码。
- 规范文本 `text` 内的位置统一用零基 Unicode 码点、左闭右开 `[start,end)`。可设置 `sentence_spans` 精确覆盖段内非空白文本，修正缩写、作者年、句号或表格造成的误断；可设置 `protect` 为 `{"start":6,"end":14,"text":"准确的原始片段","kind":"formula"}` 的列表，位置和原文不匹配时拒绝运行。
- `warnings` 用 `{"where":"PDF page 3, bbox …","reason":"限制及如何复核","blocking":true}`；可读正文以外且明确不在任务范围的图片像素可写 `blocking:false`。自动 PDF 复核警告只能在实际核对后移除；其他不确定项同理。

## 术语与草稿字段

词表 JSON 是数组；每条如 `{"id":"G1","source":"finite element model","aliases":["FEM"],"target":"有限元模型","basis":"摘要第 2 句明确定义 FEM，全文指同一模型。"}`。按实际情况处理定义处缩写：若需首次标注缩写，正文中的第一次译出术语后可放括注，不能再插入同义译名或改写标记；保留含义不同的缩写原样或做语境特例并说明。默认大小写不敏感，带有常见 ASCII 词边界；变格、缩写、连字符和换行变体须经核对后登记，使用 `case_sensitive:true` 区分同形缩写。`exclude_blocks` 只在确认同形不同义的段落使用；需要在参考文献译名中应用时设置 `apply_in_references:true`。表内 `basis` 说明选词依据，成品 `occurrences/inserted` 提供自动执行计数。

`prepare` 给每句原文、原位、句锚、原始掩码和受保护值。优先保护人工校对跨度、公式/标识符、引用、图表编号、上下标和数量，再锁术语。匹配重叠先用优先级，同优先级尽可能取同起点的长词。中文模式确定性转换图表引用标签，如 `Fig. 3` → `图 3`，数字编号不动，引用和公式照录。不要更改 `[[P1:1]]` 的字形或次数。未交付的目标句写 `target_masked:null` 加解释。

草稿示例（示意，不是比赛答案）：

```json
{
  "ledger_sha256":"复制本次批次文件里的值",
  "units":[{"id":"P00002.S001","target_masked":"在[[P2:2]]下，[[P2:1]]未达到阈值[[P2:3]]。",
    "basis":"保留 did not reach；under 明确限定测试温度；[2] 仍支撑本句。",
    "checks":{"referent":"kept","polarity":"kept","scope":"kept","logic":"na","quantities_symbols_citations":"kept"}}]
}
```

先输出译文，再以原文回读上述五项；`kept`、`na`、`unresolved` 是审核者记录，最后一个必须附 `uncertainty` 说明，并暂不定稿。可以按给定材料要求保留参考文献原文、数学内容、表格原有专名等，写 `mode:"preserve"`，`target_masked` 原样复制，`basis` 说明理由；确实已是目标语的正文才允许另外设置 `already_target_language:true`。词表锁定仍会在保留模式中回填，所以要保留所有引用著录的字面值时用默认参考文献设置。

## 结果和接管

- `result.json` 保留原题字段、`case_id`、源/译段落、句原文位置与保真规则、`sources`、`uncertainty`、`change_log`。`bilingual.md` 是按 ID 依次列出的编辑版；`glossary.json` 是后续可复用术语表；`quality_checks.json` 给出记录、计数和要接管的位置。
- `finish` 会尝试按实际 `output_contract` 字段或常用别名映射；支持字段名单、字段字典、`properties` / `fields` 等。核对每个字段命名、类型和题意，额外字段可通过 `--contract-values` 读入同名 JSON 对象显式设值。对嵌套对象、要求文件名而非对象的值或未知字段请依据真实结果填写；不知道时保留空和原因，不能把字段名或描述充当结果。脚本不会完整验证任意自定义嵌套 schema。
- 正常退出默认仍允许真实部分完成；`--strict` 在有阻断、空输入或缺契约值时退出码为 2，并保留已生成的部分结果。无原件、原件损坏或无可核对文本时用 `blocked --case CASE --out OUT --where 位置 --reason 原因 [--sources 实际来源数组.json]`。有可读部分时走 `finish`，同时记下未读位置。不要以自动占位核对等同人工语义正确性。
- 自动检查识别常见格式；复杂数学表达、非标准单位、非常见引用和 OCR 错误须手工核对。若标记本身正确但译文把限定连到错误对象，只有语义回读能识别。工作流不需要安装其它 Skill 或个人配置。

## 最小示例（可执行，非正式案例）

从 Skill 目录运行，Windows 将 `python3` 改为 Python 3 的实际命令，目标父目录可自选：

```sh
python3 scripts/translate.py normalize examples/source.md --out local/normalized.json
python3 scripts/translate.py prepare local/normalized.json --glossary examples/glossary.json --out local/ledger.json --batch-dir local/batches
```

阅读 `local/batches/batch-001.json`，按上节写 `local/draft.json`，填入本次账本哈希与实际句 ID。标题译成“脉冲协议”，正文译成“在 20 °C 下，脉冲协议未达到阈值 [2]。”，但草稿用原批次标记承载每个受保护值，再运行：

```sh
python3 scripts/translate.py finish local/ledger.json --case examples/case.json --draft local/draft.json --out local/out --strict
```

示意输出：`{"case_id":"example-not-official","status":"success","quality_checks":{"paragraphs_indexed":2,"paragraphs_delivered":2,"locked_occurrences":2,"locked_inserted":2}}`。这是最小演示文字，不是预制正式答案。自查时交换批次文件读取顺序，最终段落顺序应不变；再分别删除一个占位、加一个数字、删一个草稿句，必须出现待修复位置和 `partial`，而不是通过。

## 设计参考

- [scholarly-agent-skills：Academic Paper Translation](https://github.com/hideshi/scholarly-agent-skills/blob/main/skills/en/academic-paper-translation/SKILL.md)：参考顺序是读取已规范论文、逐段双语与积累领域词表；本实现给每次术语命中加可核验的回填标记。
- [Bilingual Paper Translator](https://github.com/YellowOrz/bilingual-paper-translator)：参考准备片段→模型翻译→重建的分层与保护公式的做法；本实现输出原位与逐句决策记录，面向只给材料的评分运行，不需要下载论文或安装浏览器。
- [Translate Toolkit](https://github.com/translate/translate/blob/master/docs/features.rst)：参考自动检测格式与占位问题；本实现明示结构核验和语义审阅的边界，并把无法修复的句保留为可定位的部分结果。

上述资源为设计参考，没有打包其源码，也不是运行依赖。更新规则后用本节例子和工作环境实际格式复跑；原格式不支持时优先走可核对的规范块入口。
