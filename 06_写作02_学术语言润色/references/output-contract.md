# 输出契约

`/app/output/result.json` 是唯一被判分读取的结构化结果。字段含义、枚举、空值规则如下。

## 顶层

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `case_id` | string | 是 | 必须与 `/input/case.json` 的 `case_id` 逐字一致；输入缺失时用输入目录名并记入 `uncertainty` |
| `status` | enum | 是 | `ok` / `partial` / `unable_to_determine` / `failed` |
| `artifact` | object | 是 | 交付文件相对路径 |
| `changes` | array | 是 | 逐句修改记录，可为空数组但须解释 |
| `terms` | array | 是 | 术语表裁定结果 |
| `evidence` | object | 是 | 源文件与中间件位置 |
| `invariants` | object | 是 | 不变量校验结论 |
| `manual_review` | array | 是 | 需作者/评审确认的条目 |
| `uncertainty` | array | 是 | 材料缺口与假设 |
| `change_log` | array | 是 | 本轮做了什么，逐轮追加 |
| `summary` | object | 否 | 计数与统计，供快速判读 |
| `skill` | object | 否 | 技能名、版本、自报模型 |

## status 语义

| 值 | 何时用 | 后果 |
|---|---|---|
| `ok` | 全部指定范围已处理，审计无 FAIL | 正常判分 |
| `partial` | 部分段落因乱码/截断/不可读跳过，已逐段标注 | 需在 `manual_review` 说明缺口 |
| `unable_to_determine` | 找不到稿件，或稿件无文字层且无法 OCR | 不应伪造结果 |
| `failed` | 脚本或环境异常导致无法产出 | 附实际错误信息 |

`partial` 与 `unable_to_determine` 不是失败，隐瞒缺口才是。

## changes[]

| 字段 | 类型 | 说明 |
|---|---|---|
| `unit_id` | string | `P03-S02` 形式，来自 `units.json`；整段级改动用 `P03` |
| `orig` | string | 原文片段，逐字复制，不得改写后再当原文 |
| `new` | string | 改后片段 |
| `type` | string | 见 `edit-types.md`；不得为空 |
| `reason` | string | 为什么改。只写"更通顺"不合格，须指到具体规则或术语条目 |
| `term_ids` | array | 涉及术语时填 `T03` |
| `confidence` | string | `high` / `medium` / `low` |
| `needs_human` | bool | 需作者拍板的改动 |

## terms[]

```json
{"term_id": "T03", "canonical": "mitochondrial membrane potential",
 "variants": ["mitochondria membrane potential", "MMP"],
 "status": "locked", "issue": "case_variant"}
```

`status`：`locked`（已定，全文强制） / `waived`（不处理，须在 `suggestion` 写原因）。`proposed` 的行不进最终结果——扫描候选未裁定等于没做。

## invariants

```json
{"status": "pass", "counts": {"total": 0, "high": 0}, "violations": []}
```

`status=fail` 时**不应提交**。若因原文本身有误必须保留，把该条写入 `manual_review` 并说明依据，同时把 `invariants.status` 如实标为 `fail`——如实比好看重要。

### violations[].code

`invariants.py` 分三层判定。前两层看全篇词表与自报改动，第三层 `alignment` 直接拿源文和改文重做一遍段落/句子对齐，**不依赖 `changes.tsv`**——改动没登记、或登记了但内容与文件对不上，都在这一层暴露。

| code | 严重度 | 含义 |
|---|---|---|
| `NUM_LOST` / `NUM_ADDED` | high | 数字丢失 / 凭空新增数字 |
| `UNIT_LOST` / `UNIT_ADDED` | high / medium | 单位丢失 / 新增单位 |
| `CITE_LOST` / `CITE_ADDED` | high | 引用编号丢失 / 补引 |
| `FIGREF_LOST` / `FIGREF_ADDED` | high / medium | 图表指向丢失或改号 / 新增指向 |
| `MATH_LOST` / `MATH_ADDED` | high / medium | 行内公式被改写 / 新增公式 |
| `TAG_LOST` | medium | 上标/斜体等标记丢失 |
| `HEDGE_STRENGTHENED` | high | 限定强度被加强（could → significantly、demonstrates → proves） |
| `HEDGE_WEAKENED` | medium | 限定强度被削弱（demonstrates → may） |
| `NEGATION_SHIFT` | high | 否定词数量变化，否定范围可能移动 |
| `ABSOLUTE_ADDED` | high | 新增绝对化表述（always / 从未 / 唯一） |
| `LOG_MISMATCH` | high | `changes.tsv` 的 `new` 与改文实际内容不一致（登记失效） |
| `UNLOGGED_EDIT` | medium | 有改动但没有任何 `changes.tsv` 行覆盖该句 |
| `MAJOR_REWRITE` | medium | 相似度 < 0.45 的整句重写，违背最小编辑原则 |
| `SENTENCE_DROPPED` | medium | 整句消失（合并进相邻句的不算） |
| `BLOCK_DROPPED` | medium | 整段消失，或段落数不匹配 |

`invariants.json` 另存 `alignment[]`，逐段记录 `unchanged` / `diffed` 与未登记改动条数，供评审回查；`result.json` 只保留前 20 条 violation 以控制体积。

## status 与输入的下限

`build_result.py` 会拿 `units.json` 的实际状况兜底：输入缺失（`unable_to_determine`）或仅部分可读（`partial`）时，即使命令写 `--status ok` 也会被下调，并在 `change_log` 记一条 `status_downgraded`、在 `uncertainty` 写明原因。空文本配 `ok` 是评审唯一看不出来的造假方式，所以脚本直接拒绝。

## 与 case 自带 output_contract 的关系

`case.json` 若提供 `output_contract`，`build_result.py` 按字段名自动映射：

| 契约字段名含 | 映射到 |
|---|---|
| polished / revised / final_text / text | `polished_text` |
| change / edit / diff | `changes` |
| term / glossary | `terms` |
| status / state | `status` |
| evidence / source / provenance | `evidence` |
| uncertainty / limit | `uncertainty` |
| manual / review | `manual_review` |
| summary / stats | `summary` |

未命中的**必填**字段会置 `null`，并自动写入 `manual_review`；此时 `status` 降为 `partial`。看到脚本打印 `WARN unmapped contract field(s)` 就必须补齐内容再重跑，不能留着 null 交付。

完整技能层始终保存在 `skill_layer` 键下，不会因为契约字段名不同而丢失证据。

## 提交前自查

```bash
python3 -m json.tool /app/output/result.json > /dev/null   # 语法
python3 scripts/audit.py --work /app/work --output /app/output
```

九项全 PASS；`C8 result` 非 PASS 时先看打印的 `problems` 列表，逐条对应上面的字段表。
