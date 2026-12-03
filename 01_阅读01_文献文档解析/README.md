# paper-layout-reader ｜ 文献文档解析

把一份科研 PDF 解析成**可复核**的结构：多栏阅读顺序、页眉页脚剔除、章节层级、
图表题注、表格单元格，并且每段文字都带页码与字符跨度，能指回原文。

适配 2026 玻尔高校挑战赛 · 郑大分站赛第一期「阅读01｜文献文档解析」。
技能本身不绑定赛事，任何"把 PDF 读对、并说清凭什么"的场景都能直接用。

## 它解决什么

基础 Agent 读 PDF 时最典型的四类失败，正好对应题目的四个要求：

| 要求 | 常见失败 | 本技能的做法 |
|-|-|-|
| 提得全 | 页眉页脚混进正文；表格数字整块丢失 | 边带重复检测剔除页眉页脚并留痕；表格内容同时写进全文 |
| 排得对 | 双栏被拼成一句（同一基线两栏相连） | 行内按间距切段，再用"竖直空白走廊"判栏，跨栏标题作分带 |
| 拆得清 | 章节号错乱；表格单元格串行 | 用原文编号不重排；列带按空白走廊切，行带按行标签中点切 |
| 核得回 | 引用的句子在原文找不到；读不出的页被当成空 | 每块带 `span` + SHA-1，`verify.py` 逐块重切重验；无文本层如实声明 |

## 快速开始

无需安装、无需联网、无需 API key：Python 3.9+ 标准库即可，不依赖 poppler /
pdfminer / OCR。

```bash
python scripts/extract.py --input paper.pdf --out out   # 解析
python scripts/verify.py  --input paper.pdf --out out   # 复核证据链
python scripts/inspect_page.py --input paper.pdf --page 7 --tables   # 单页排查
```

产物三件：`out/result.json`（结构化结果）、`out/full_text.md`（按阅读顺序全文，
带页码标记）、`out/blocks.jsonl`（逐块索引）。

## 它为什么不是"又一个 PDF 文本提取器"

1. **自己实现的 PDF 读取层**（`pdfread.py`）：词法、对象流、Type0/Identity-H、
   ToUnicode CMap、字宽、坐标变换全部自己算，因此每个字形都有设备坐标——
   没有坐标就没法判栏、判表格。
2. **支持空口令加密**：出版社 PDF 常用"权限加密"（用户口令为空），普通提取器
   遇到就返回空文本。本技能实现标准安全处理器，RC4 / AES-128 / AES-256（V5/R5、
   R6）都能解，`算力布局.pdf`（V5/R5）实测 30 页 22.8k 字符正常读出。
3. **先找闭合矢量网格，再找空白走廊**：有矢量边线的表按物理边界分配文字，
   给单元格保留纵跨、横跨和原始文本。无框表由空白走廊产生候选，需回看原页。
4. **证据链可重放**：`verify.py` 核对源文件 SHA-256，重读源文件并比较全文、
   逐块账本与表格单元格。只改 JSON 内的表格数值也会触发失败。
5. **状态是算出来的**：`success/partial/error` 由覆盖率与自检推出，
   `unreadable_pages`、`removed_margins`、`uncertainty` 都是必填项。

## 验证情况

版本 1.1.0 在另行制作的双栏 PDF 上实测了通栏标题、两级表头、纵向合并格、表格的位置
和网格回放。另在有文本的 13 页中文 PDF 和一份 30 页 AES-256 PDF 上实际跑解析与
复核（后者第 29 页无可用文本，标为部分完成）。这些不是正式案例或平台评分。
包内 [最小样例](references/example.md) 可由 `examples/make_sample.py` 生成。
`document.text_ratio` 是基于提取器能读出的字符数的警报，不能证明视觉和文字均准确。

维护参考：[Docling 的 PDF Skill](https://github.com/docling-project/docling/blob/main/docling/.agents/skills/docling/references/python-sdk.md) 区分原文字层和结构推断；
[pdfplumber 的表格设计](https://github.com/jsvine/pdfplumber/blob/stable/README.md#extracting-tables) 提供线段、交点和最小单元格的思路；
[PyMuPDF 的表格 API](https://github.com/pymupdf/PyMuPDF/blob/main/docs/page.rst) 启发单元格边界与文字阵列分离。实现独立编写，运行不依赖上述三个项目。

## 已知边界

- **扫描件**：无文本层，不做 OCR；如实报告页码，转人工。
- **表格**：无边框、复杂嵌套、跨页和图片表格还需人工确认。合并格以可观察的内部边线为依据，候选可用 `inspect_page.py --tables` 排查。
- **公式**：按结构元素保留（上下标、希腊字母靠字体映射），不解析语义。
- **需要口令的加密**：明确报告 `user password required`，不做破解。

细节见 `references/layout-rules.md`、`references/table-rules.md`、
`references/troubleshooting.md`。

## 许可

脚本与文档均为本次参赛原创；不包含任何第三方代码或论文原文。

可选补读：借鉴 [Docling](https://github.com/docling-project/docling/blob/main/docs/usage/advanced_options.md) 分开处理原生文本、版面与 OCR 的做法。只有文字层空白或明显损坏才探测备用层；指定 OCR 语言时用本地 PyMuPDF 和 [Tesseract 语言数据](https://github.com/tesseract-ocr/tessdata_fast) 补读最多 12 个候选图页。模型不随包分发；无依赖时仍有纯标准库路线。结果保留物理页、原件哈希、引文跨度及 OCR/备用层标记；OCR 页仍须目视核对。
