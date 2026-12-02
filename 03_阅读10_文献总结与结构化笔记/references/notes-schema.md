# 笔记字段与锚点

本结构适用于会话笔记和被案例契约许可的证据索引。文件为 UTF-8 JSON，`schema_version` 为 `"1.0"`。准备时复制 [空模板](../assets/notes-template.json)，替换真实值。适用规则见 [输出契约](output-contract.md)。

| 顶层字段 | 含义 |
|---|---|
| `schema_version` | 固定字符串 `"1.0"`。 |
| `case_id` | 比赛复制案例 ID，保持值和类型。会话用用户给定 ID，或可辨认的本地标识。 |
| `status` | `success`、`partial`、`unable_to_determine` 或 `refused`。 |
| `sources` | 来源列表。每项至少有 `source_id`，可含 `path`、`title`、`sha256`、`format`、`version`、`backend`、`backend_version`、`coverage` 和 `status`。只记录观察到的信息。 |
| `sections` | 原章结构。每项含 `id`、`source_id`、`heading`、`order`，并按原件记录 `parent_id`、`start_locator`、`start_anchor_id`。同一来源从 1 按原文先后编号。有原章索引时复用 `manifest.sections`；自创阅读分区标 `inferred: true`。 |
| `notes` | 可核验的独立条目。必须有 `id`、`section_id`、`field`、`statement`、`state`、`evidence`。可用 `conditions` 和 `terms`（字符串数组）记录范围条件和标准术语、同义词。`voice` 区分 `author_statement`、`grounded_paraphrase`、`reader_inference`；`task_ref` 指向用户任务项。 |
| `uncertainties` | 未覆盖、未读、缺失或判断受限的事项。记录 `note_id` 或 `task_ref`、`reason`、实际 `checked_scope`、影响和可接管位置。相关条目可关联多个事项。 |
| `change_log` | 实际运行事件和变更。每项可写 `step`、`detail`、`affected`。注明哪些字段因原件复核而修改。 |

`field` 优先使用 `research_question`（问题和假设）、`data`（样本、数据集、时间范围）、`method`（方法及必要参数）、`result`（观察结果、量值与对照）、`conclusion`（作者的主要解释）、`limitation`（适用边界与局限）、`concept`（术语、变量与同义词）和 `answer`（指定问题或任务结果）。按案例要求命名的字段放入正式结果。笔记保留适用项，题目不要求的项可按必要性省略。

| `state` | 要求 |
|---|---|
| `supported` | 至少一个可复核证据，并能支撑相应断言。关键条件另有出处时增加 `condition` 证据。 |
| `not_reported` | 相关范围确已查过，使用 `checked_scope`（一句文字或文字数组）写明实际章、块或补充材料。仅未收到原件时应使用 `uncertain` 或整体无法判断。 |
| `uncertain` | 当前证据不足、只推得部分结论或提取结果可疑，说明不确定性。 |
| `conflicting` | 至少两个不同位置，分别用 `support`、`counterevidence` 并说明分歧源及为何不能合并；重复录同一块不算两处证据。 |
| `not_applicable` | 原因来自论文明示范围、研究类型或题目边界；记 `checked_scope` 与原因。 |

`notes[].evidence` 为数组。机器可核验证据填写 `source_id`、`anchor_id`、索引中完整的 `locator`、短 `quote`，明确 `role: support|condition|counterevidence|context`。保留否定、方向、比较符和单位；跨块分开引用。主要证据放在当前章；必须跨章或跨来源时写 `cross_section_reason` 指明为何引用该处。

`--strict` 下给每条 `supported` / `conflicting` 写 `review: {"assessment":"aligned","reason":"实际核过的主体、结论强弱、数据和限定"}`；冲突用 `assessment: "conflicting"`。审核报告只记录判断存在，不能证明文本蕴含。来源须填写索引原件 `sha256`；机器审计重读原始字节及锚点清单，原件移动后可显式传 `--source 源ID=新路径`。若要覆盖完整单篇，加 `--require-core` 检查六类字段；定向读取不加。该开关检查笔记文件总体覆盖；多篇论文时逐篇复核 `paper-cards.json` 里的字段状态，补充材料本身不必有全套字段。

- PDF 示例为 `{"page":5,"block":3,"printed_page":"112","label":"Table 2","row":"Follow-up"}`。物理页、行或段的判断以源文件为准。`block` 等机器定位必须与对应索引一致。`page_label` 来自 PDF 元数据。`printed_page` 从实际原页确认，可与 `page_label` 不同。表格细节也可在核验后补充。
- 文本例：`{"line_start":21,"line_end":23}`。DOCX 例：`{"paragraph":7}`。表格、数据或附录保留更细粒度的行、列、字段路径或 JSON Pointer，前提是实际存在。
- JATS/XML 有 `xml_path`（同名元素序号从 1 起）和原文存在时才给的 `jats_id`，题注、表头、单元格另可有 `label`、`row`、`column` 等。XML 不是 PDF，不为它补页码。结构记录的物理含义以原 XML 为准。
- 对已从原页视觉核验、索引无法复查的证据，填写 `source_id`、精确的 `locator`、`verification: "manual"`、`reason` 和可用时的原文短摘 `quote`。例如 PDF 物理页 + 子图 + 具体位置，或公式页 + 式号。无法读出精确值时不得补造。审计会将其列为待人工回看。

`S1-p0005-b0003` 类锚点便于在 JSONL 回找。索引或后端更新时，不在不同版本间借用旧锚点。可复用输出同时保留可读定位和原文短摘，便于使用者只有原件和笔记时也能复核。工具能核对摘录存在性，语义支持、数据条件和图表解释需要逐项复核。
