# 统一决定文件与证据登记

## 两步执行

`workflow.py prepare` 读取真实输入，生成 `decisions.template.json`、初始审查、证据登记和早期部分结果。Agent 只编辑这份决定文件；`workflow.py complete` 执行已审核决定并生成最终交付。

```bash
python /skills/weekly-skill/scripts/workflow.py prepare \
  --input /input --work /app/work --output /app/output \
  --online --target-format bibtex

python /skills/weekly-skill/scripts/workflow.py complete \
  --work /app/work --output /app/output --decisions /app/work/decisions.json
```

输入自动发现不适用于多个无语义命名的稿件时，按阅读顺序重复 `--manuscript`；多个文献库重复 `--library`。自动发现会排除元数据快照、证据登记、审查和结果 JSON，主稿与 `chapter-1.md` 等章节文件会一并载入。无 DOI 或网络不可用时仍保留 `unverified`，不得伪造来源。

## decisions.json

四个顶层数组共同描述本次修改：

- `citation_edits`：插入、移动或删除引用；
- `duplicate_decisions`：批准、拒绝或保留重复候选；
- `metadata_corrections`：按独立记录修正字段；
- `reviews`：每个初始引用点的论断支持性结论。

### 引用插入与移动

```json
{
  "edit_id": "insert-method-source",
  "action": "insert",
  "target_anchor": "The exact sentence that needs a citation.",
  "record_ids": ["record-a"],
  "rationale": "The sentence contains a checkable method claim.",
  "support": {
    "support_status": "supported",
    "source_id": "publisher:10.xxxx/actual",
    "evidence_quote": "A verbatim passage from the registered source.",
    "evidence_location": "Section 2, paragraph 3",
    "rationale": "This passage supports the exact method claim."
  }
}
```

`action` 可为 `insert`、`move`、`remove`。移动还需 `source_anchor`，可用 `marker` 限定原标记；删除只需 `source_anchor` 和理由。锚点必须在当前稿件中恰好出现一次。插入标记置于目标句末标点前，而不是统一堆到段末。移动或插入到已有引用的句子时，工具按文献 ID 匹配支持性审核，不能共用同句另一文献的证据。

### 重复候选

```json
{
  "candidate_id": "dup:preprint-a:published-a",
  "decision": "approve_merge",
  "source_id": "publisher:10.xxxx/actual",
  "evidence_quote": "The publisher page explicitly identifies the earlier preprint.",
  "evidence_location": "Publication history",
  "rationale": "The independent publication history establishes this version relationship."
}
```

决定为 `approve_merge`、`reject_merge` 或 `pending`。精确身份重复可依据记录本身批准；预印本—正式版、翻译题名和其他非自动候选必须提供登记来源中的直接证据。拒绝合并需要理由，被拒绝的一对记录不能通过第三条记录传递归并。`pending` 保持候选并阻止无保留的 `success`。

### 元数据修正

```json
{
  "record_id": "record-a",
  "source_id": "publisher:10.xxxx/actual",
  "fields": {"year": "2025", "venue": "Actual Journal"},
  "evidence_quote": "Actual Journal, 2025",
  "evidence_location": "Publisher metadata",
  "rationale": "Correct the year and venue using the independent publisher record."
}
```

允许修正题名、有序作者、年份、来源、卷期页、DOI、arXiv、URL、出版者及 ISBN。每个新值必须与指定独立记录一致；修正后重新渲染顺序编码文献表。字段未被独立来源提供时不能推测补齐。

### 论断支持性

`reviews` 使用 `occurrence_id` 连接初始审查。状态为 `supported`、`partially_supported`、`unsupported`、`unverified`。前三者必须给出 `source_id`、`evidence_quote`、`evidence_location` 和 `rationale`；未核验必须说明缺口。综述转述、题名相似或元数据匹配不能替代原文证据。

## evidence_registry.json

```json
{
  "sources": [
    {
      "source_id": "publisher:10.xxxx/actual",
      "url": "https://publisher.example/actual-record",
      "retrieved_at": "2026-01-01T00:00:00Z",
      "independent": true,
      "text": "Verbatim source text containing the quoted evidence.",
      "metadata": {
        "title": "Actual retrieved title",
        "authors": ["Family, Given"],
        "year": "2025",
        "doi": "10.xxxx/actual",
        "source_id": "publisher:10.xxxx/actual",
        "retrieved_at": "2026-01-01T00:00:00Z"
      }
    }
  ]
}
```

`text` 也可命名为 `raw`，用于保存 Crossref 原始 JSON。`source_id` 唯一，`retrieved_at` 为实际检索时间，`independent=true` 表示该材料独立于待核文献库，而非复制本地记录。支持性引文必须能在所声明来源文本中逐字回查；元数据比对同时核对最终记录与登记来源的结构化字段。

`metadata.py fetch` 仅为有 DOI 的记录获取 Crossref 元数据，缓存原始响应并保存来源 URL 和时间。Crossref 元数据不能自动证明正文论断；论断审核仍需论文原文、摘要或题面提供的科研材料。

## 完成状态

只有结构审查、全部引用点支持性审核、最终记录独立元数据比对、来源绑定、原始合同及实际产物均通过时才为 `success`。仍有未核验项或候选待审时交付 `partial`；执行中断或不安全改写写为 `blocked`。每次完成运行开始即作废旧结果，防止失败重跑保留上一轮成功状态。
