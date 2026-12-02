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
python scripts/inspect.py --input paper.pdf --page 7 --tables   # 单页排查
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
3. **表格按空白走廊重建**：单元格是逐格绘制的，按行拼接必然串格。这里用列带 ×
   行标签中点还原网格，宁可留空也不搬邻格的数字。
4. **证据链可自动验证**：`verify.py` 重读原文、重切跨度、比对 SHA-1，并检查
   每块确实出现在它声明的页上。改一个字符就会 FAIL。
5. **状态是算出来的**：`success/partial/error` 由覆盖率与自检推出，
   `unreadable_pages`、`removed_margins`、`uncertainty` 都是必填项。

## 验证情况

```
tests/selftest.py      18/18 passed   双栏阅读顺序、页眉剔除、不串栏、可复现
tests/negative_test.py 16/16 passed   坏文件不崩、篡改必被抓、缺产物如实报错
scripts/audit.py       PASS           50 文件上限、UTF-8、可编译、无本地路径/密钥
```

真实材料实测（`verify.py` 全部 PASS）：

| 文件 | 页数 | 字符 | 区块 | 结构 | 备注 |
|-|-|-|-|-|-|
| YOLOv8 以来的 YOLO 算法演进.pdf | 13 | 13.0k | 142 | 17 节 / 4 题注 / 3 表 / 9 条文献 | 单栏，含上标引用 |
| 算力布局.pdf | 30 | 22.8k | 354 | 25 节 / 10 题注 / 25 条文献 | AES-256 加密 |
| 数维杯C题英文题面-镜像.pdf | 7 | 21.2k | 62 | 9 节 / 6 题注 | 英文单栏 |

同一文件两次运行：`full_text.md` 逐字节相同，`result.json` 完全相等。

**提得全的量化证据**：`document.text_ratio` 是"成文非空白字符 ÷ 原文字形字符"，
三份真实文件分别为 1.013 / 1.003 / 1.000（>1 的部分是表格 Markdown 分隔符），
即除被剔除的页眉页脚外，原文一个字符都没丢。

## 已知边界

- **扫描件**：无文本层，不做 OCR；如实报告页码，转人工。
- **表格**：跨行跨列合并只能部分还原；行边界处的文字可能落到相邻行，
  `confidence=medium` 时需 `inspect.py --tables` 复核。
- **公式**：按结构元素保留（上下标、希腊字母靠字体映射），不解析语义。
- **需要口令的加密**：明确报告 `user password required`，不做破解。

细节见 `references/layout-rules.md`、`references/table-rules.md`、
`references/troubleshooting.md`。

## 许可

脚本与文档均为本次参赛原创；不包含任何第三方代码或论文原文。
