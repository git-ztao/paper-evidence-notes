---
name: paper-layout-reader
description: 把科研 PDF 解析成可核验的结构化结果：按版面还原多栏阅读顺序、剔除页眉页脚、识别章节层级与图表题注、重建表格单元格，并让每一段文字都能指回页码与字符跨度。当输入是论文/技术报告的 PDF（或 docx/md 文本），或任务需要逐字提取、按节定位、核对引用位置、判断某页读不出时使用。
---

# 文献文档解析：提得全、排得对、拆得清、核得回

一份论文的 PDF 不是一段文本，而是几百个带坐标的字形。按字节顺序读会串栏，
按行读会把双栏拼成一句，按关键词切会把页眉当标题。这个技能先用脚本把版面
还原成"人眼看到的样子"，再让每段文字带上页码与跨度，最后才允许你引用它。

**先跑脚本，再回答问题。** 不要凭文件名或摘要猜内容；材料里的实际文件是唯一事实来源。

## 什么时候用 / 不用

用：论文、技术报告、标准、说明书、扫描件的 PDF；需要逐字引文、页码定位、
章节结构、表格数值、图表题注；需要判断"这段到底读没读出来"。

不用：图片（截图里的文字）、Excel、网页。PDF 里若是纯图片扫描页，本技能会
如实报告"无文本层"，不会编造内容。

## 在评测环境里怎么跑（优先）

评测环境给的是 `/input/case.json` + `/input/` 下的真实 PDF，要求把
`result.json` 写到 `/app/output/`。一条命令即可：

```bash
python scripts/harness_entry.py                    # 默认 --input /input --out /app/output
```

它会：读 `case.json`（取 `case_id` 与问题）→ 找出其中提到的或同目录下的所有
可解析文档 → 逐份解析 → 写一份 `result.json`（单份材料时字段平铺，多份时汇总到
`documents[]` 并附 `material` 索引）。找不到 `case.json` 时不会编造 case_id，
而是在 `status_reason` 里说明。

**不要**输出预先写好的答案；结果必须来自当场解析出的原文。

## 60 秒上手（本地）

无需安装、无需联网、无需 API key，Python 3.9+ 标准库即可（不依赖 poppler /
pdfminer / OCR）。

```bash
python scripts/extract.py --input paper.pdf --out out      # 解析，产出三件套
python scripts/verify.py  --input paper.pdf --out out      # 复核证据链
python scripts/inspect.py --input paper.pdf --page 7 --tables   # 单页排查
```

`out/` 下得到：

| 文件 | 内容 | 用途 |
|-|-|-|
| `result.json` | 结构化结果 + 证据跨度 + 状态与不确定项 | 交差的主产物 |
| `full_text.md` | 按阅读顺序的全文，带 `<!-- page n -->` 与表格块 | 引用、检索、给人看 |
| `blocks.jsonl` | 每个区块一行（页码/角色/层级/跨度） | 按节切分、批量核对 |

## 六步工作顺序

1. **确认输入**：`ls` 真实文件，记下扩展名与大小。`.doc` 不支持，先另存。
2. **解析**：`extract.py`。看它打印的 `status=` 与 `!` 开头的提示。
3. **读状态**：`status=success` 可放心引用；`partial` 表示有页读不出，引用前必须看
   `unreadable_pages`；`error` 表示整份没解析成功，此时**不要**回答内容问题。
4. **复核**：`verify.py`。一条 `FAIL` 就意味着证据链断了，先修再答。
5. **按需抽样**：`inspect.py --page N` 看某页的行、栏、单元格。觉得某段可疑时，
   用 `full_text.md` 的跨度回查。
6. **作答**：每个结论后面写 `(p7, §3.2)` 这样的定位；读不出、材料没写的，明说。

## 输出契约（result.json）

必须字段：`case_id`、`status`、`document`、`sections`、`captions`、`tables`、
`references`、`uncertainty`、`integrity`。

- `status` ∈ `success` / `partial` / `error`，取值由覆盖率与自检结果推出，
  不是拍脑袋写的；`status_reason` 给出人话理由。
- `sections[]`：`heading`/`number`/`level`/`page`/`paragraphs[]`，每段带
  `text`、`page`、`bbox`、`span`（在 `full_text.md` 中的字符区间）。
- `tables[]`：`page`/`bbox`/`n_rows`/`n_cols`/`rows[][]`/`confidence`/`span`。
- `uncertainty[]`：`no_text_layer` / `references_not_found` / `integrity` 等，
  每条都说清"哪里不确定、人该去看哪一页"。

字段细节与示例见 `references/output-contract.md`。

## 引用与作答规范

- 引用一句话：把 `paragraphs[].text` **原样**放进引号，后面跟 `(p{page})`。
  长度超过 40 字时用省略号截断，不要改写措辞。
- 引用表格数值：写单元格内容与 `(p{page}, 表 n)`，并说明行列含义。
- 断句、断段：不要在两句之间插入原文没有的连接词；原文行末连字符已还原。
- 页码用 PDF 页序（第 1 页 = 文件第一页），不要用印刷页码。
- 找不到证据时写"材料未报告"，不要用常识补齐；这比编一个数好得多。

## 已知边界（必须照实说）

- **无文本层**（扫描件、纯图页）：报告 `unreadable_pages`，转人工或 OCR，不猜。
- **表格**：单元格按"空白走廊"切列、按行标签中点切行。跨行跨列的合并单元格
  只能部分还原，行边界附近的文字可能落到相邻行；`confidence=medium` 时请核对。
- **公式**：只作为结构元素识别（上下标、希腊字母按字体映射保留），不解析语义。
- **双栏**：按栏内 y 排序；跨栏通栏标题会作为分带处理。页脚若含图表，可能被
  当作页边内容剔除（会记在 `removed_margins`）。
- **加密 PDF**：支持 RC4 / AES-128 / AES-256 的空口令权限加密；需要口令的会
  明确报告 `user password required`。

## 文件清单

```
scripts/extract.py   解析主流程（PDF/docx/md → result.json + full_text.md）
scripts/pdfread.py   PDF 词法/对象/字体/内容流读取
scripts/pdfcrypt.py  标准安全处理器（RC4/AES-128/AES-256）
scripts/layout.py    行组装、分栏、页眉页脚、段落、角色判定
scripts/tables.py    表格列带/行带重建
scripts/verify.py    证据链复核（重读原文，逐块比对）
scripts/inspect.py   单页排查
scripts/harness_entry.py  评测环境入口（/input/case.json → /app/output/result.json）
scripts/audit.py     包体自检（体积/编码/编译/泄密）
tests/               自测与负向测试，含可再生成的双栏夹具
```

`tests/selftest.py` 会现场生成一份双栏 PDF 并断言阅读顺序、页眉剔除、串栏、
可复现性；`tests/negative_test.py` 断言坏输入不崩、篡改必被抓。
两套都应为 0 失败再交付。

## 参考

- `references/layout-rules.md` — 阅读顺序、页眉页脚、段落合并的判定规则
- `references/table-rules.md` — 表格重建规则、可还原到什么程度
- `references/output-contract.md` — 字段逐项说明与样例
- `references/reading-recipes.md` — 问答/抽取/核验三类任务的提问与引用模板
- `references/troubleshooting.md` — 常见失败现象与处置
- `references/example.md` — 一份输出样例（示例，非正式答案）
