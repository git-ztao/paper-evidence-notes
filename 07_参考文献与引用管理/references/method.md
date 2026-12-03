# 参考文献与引用管理：方法、结构与判定规则

## 统一记录模型

脚本将 BibTeX、RIS、JSON 和顺序编码文献表映射为统一记录，再执行对账、去重和转换。通用字段包括：

- `id`、`key`、`entry_type`、`title`、`authors`、`year`、`venue`；
- `volume`、`issue`、`pages`、`publisher`、`address`、`edition`、`isbn`；
- `doi`、`arxiv`、`url`、`note`，以及 RIS/BibTeX 的 `editors`、`series_editors`、`translators`；
- 顺序编码记录的 `original_number`，纯文本条目的 `raw`，以及来源 `source_file`。归并时被吸收条目的原文保存在 `absorbed_raw_entries`，互补 DOI/URL/arXiv 信息同步到保留记录。

DOI 去除解析器前缀并统一小写；题名规范化采用 Unicode NFKC、大小写与标点折叠；作者列表保持原顺序。解析失败的字段保持为空或保留原文，不推测补齐。

## 引用审查记录

`citation_audit.json` 的 `citation_occurrences` 逐项保存：

- `occurrence_id`、`kind`、`marker`、`line`、`column`；
- `claim_text`：引用所在的完整论断句；
- `numbers` 或 `keys`，以及解析后的 `record_ids`；
- `support_status`、`evidence_quote`、`evidence_location`、`source_id`、`rationale`。

结构错误包括正文编号无文末条目、未定义 BibTeX 键、列表编号重复或不连续、首现顺序错误、DOI 语法错误、缺失题名、TeX 交叉引用无标签。未引用条目和重复候选属于警告，不得为消除警告而擅自删除。

## 重复候选决策

| 证据 | 自动处理 | 必要限制 |
|-|-|-|
| 规范化 DOI 相同 | 可精确归并，也允许有理由地拒绝 | 题名、首作者或年份存在身份冲突时禁止自动归并 |
| arXiv 标识相同 | 可精确归并 | 同样执行身份冲突检查 |
| 规范化题名完全相同 | 可精确归并 | 预印本—正式版关系或作者/年份冲突时禁止 |
| 声明的中英文题名别名相交 | 候选，经直接证据批准可执行归并 | 必须由 Agent 核对原始记录 |
| 题名相似度达到阈值 | 仅候选 | 相似度不是同一文献的充分证据 |
| 一方 arXiv、另一方正式 DOI | 候选，经直接证据批准可执行归并 | 核对版本、题名、作者与正式出版信息 |
| 期刊版—会议版 | 仅候选 | 不假设内容等同，不自动删除任一版本 |

精确归并选择信息较完整的记录作为保留项，以非空字段补足缺失值。非自动候选的批准决定必须绑定独立证据；被拒绝的一对记录在传递归并组中仍保持隔离。不同非空 DOI、不同 arXiv 版本、完整有序作者冲突、文献类型冲突均禁止自动归并；传递归并前还会检查组内任意成员之间的身份冲突，防止空字段桥接两条不同文献。字段值冲突时保留保留项原值，并在 `change_records[].field_conflicts_retained` 记录双方值和被归并记录 ID。`source_record_ids` 与 `absorbed_raw_entries` 保留完整来源链。

## 独立元数据快照

`/app/work/metadata_snapshot.json` 使用以下结构：

```json
{
  "notice": "real independently retrieved records, not copied from the library under review",
  "records": [
    {
      "id": "publisher-or-index-record-id",
      "title": "actual retrieved title",
      "authors": ["Family, Given"],
      "year": "2024",
      "venue": "actual venue",
      "volume": "",
      "issue": "",
      "pages": "",
      "doi": "10.xxxx/actual",
      "arxiv": "",
      "source_id": "publisher:doi",
      "url": "https://actual-retrieved-record/",
      "retrieved_at": "ISO 8601 timestamp"
    }
  ]
}
```

`compare_metadata` 优先按 DOI、arXiv、规范化题名连接，逐字段比较题名、有序作者、年份、来源、卷期页和标识符。输出 `match`、`mismatch`、`conflict` 或 `unverified`；外部记录未提供的字段列入 `uncompared_fields`，不视为冲突。`unverified` 表示所给独立材料不足以判断，不表示文献伪造。字段差异必须返回原始两侧值，由 Agent 读取真实来源后修正；不能用本地值覆盖外部记录后再宣称一致。

## 论断支持性审查

`/app/work/reviews.json`：

```json
{
  "reviews": [
    {
      "occurrence_id": "cite-0001",
      "support_status": "supported",
      "evidence_quote": "short verbatim source passage",
      "evidence_location": "section/page/paragraph",
      "source_id": "publisher-or-input-source-id",
      "rationale": "why this passage supports this exact claim"
    }
  ]
}
```

允许值为 `supported`、`partially_supported`、`unsupported`、`unverified`。前三种必须同时提供证据原文、位置、source ID 和理由；`unverified` 必须说明具体缺口。综述转述不能冒充原始研究证据，相关不能自动推出因果，文献主题相近不能替代对具体论断的支持。

## 编号与格式转换

数字引用支持 `[1]`、`[1,3-5]`、中文逗号、短横线/连接号、HTML 上标和 Markdown `^1^`。重编号先完成精确归并，再按首次出现顺序分配新号；同组引用排序并压缩连续区间。文末未引用条目保留在已引用条目之后并显式报告。存在缺号、重复列表号或正文无对应条目时拒绝自动重排。

BibTeX 解析使用括号深度而非逐行切分，支持嵌套花括号和常见 `\cite`/natbib/biblatex 命令。RIS 支持多作者、续行和 `ER` 终止检查。GB/T 7714 与 APA 7 渲染覆盖常见期刊、会议、图书、学位论文和报告；CSL JSON 保留常见作者、编辑、译者、ISBN、版次、出版地和非数字日期，便于下游 CSL 工具处理。复杂类型或非标准字段需人工复核。运行时导出的 `.ris` 只能留在 `/app/work` 或 `/app/output`。

## 测试边界

`scripts/test_skill.py` 的 40 项测试与 `scripts/test_workflow.py` 的 24 项测试共同验证正常、边界和失败路径。除核心解析、幂等重编号、输出契约与提交拦截外，还覆盖决定驱动的插入/移动/删除、同句多引用证据隔离、审核后版本合并、拒绝传递归并、元数据修正回写、多章节、自动发现、多库 ID 和失败重跑。测试不包含组织方固定案例，不产生官方分数。
