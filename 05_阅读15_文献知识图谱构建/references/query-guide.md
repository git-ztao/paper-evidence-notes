# 查询指南与引用写法

## 四类查询

### 1. neighbors — 一个对象周围有什么

```bash
python scripts/kg_query.py --graph out/graph.json neighbors --node YOLOv9
```

返回关系列表，每条带 `strength` 与首条证据。用来回答"这篇讲了哪些改进""这个方法和
谁一起出现"。注意区分：`out` 表示该对象是主体，`in` 表示它是客体。

### 2. metrics — 数值及其主语

```bash
python scripts/kg_query.py --graph out/graph.json metrics --node YOLOv10
```

`scope=subject` 的数值主语明确，可直接引用；`scope=sentence` 表示"同句中出现但主语
不是它"，必须回原文确认后再用；`scope=delta` 是比较差值，不能当作该对象的指标。

### 3. conflicts — 相互矛盾的结论

```bash
python scripts/kg_query.py --graph out/graph.json conflicts
```

从有证据的 `direct` 边找名称相同的一对对象字面方向不同的关系，以候选返回两个证据和原有条件。它不证明对象身份、样本和测试条件相同；不能写成科学矛盾或作胜负判断。没有候选时只说明在这批材料和规则下未检出。

### 4. path — 两点之间有没有证据链

```bash
python scripts/kg_query.py --graph out/graph.json path --from YOLOv8 --to YOLOv10
```

最多 3 步，只用 `direct` 边。返回 `traversal`（沿边或逆边），连接路径不构成传递关系，也不能倒置任一因果或比较。`answered=false` 不等于“两者无关”。

### 5. ask — 用自然语言问

```bash
python scripts/kg_query.py --graph out/graph.json ask --query "哪个方法优于 YOLOv9"
```

自然语言入口是基于空格的检索，未识别或歧义则返回 `answered=false` 与 `missing_terms`，这不证明材料无该对象。正式作答应先转换为明确的源限定查询。多论文同名请用 `--node "source_id::对象名"`，或用图谱实际节点 ID。

在评测入口执行面向实际论文的三条或更多查询：

```json
[
  {"id":"q1","type":"neighbors","node":"source-a::HypotheticalMethod"},
  {"id":"q2","type":"metrics","node":"source-a::HypotheticalMethod"},
  {"id":"q3","type":"path","from":"source-a::HypotheticalMethod","to":"source-b::HypotheticalMethod"}
]
```

将实际查询写为 `/app/work/queries.json`，传 `harness_entry.py --queries /app/work/queries.json`；示例 ID 与对象仅说明接口，不是答案。每个查询都保留结果子图或缺口，不用猜测替换失败的问题。

## 引用写法

```
YOLOv10 在 COCO 上报告 53.4 AP（paper_a.pdf p1：“YOLOv10 优于 YOLOv9，在 COCO
数据集上达到 53.4 AP”）。
```

规则：

- 关系引用写 `A —关系→ B`，括号给实际位置（JATS 段落 ID、真实 PDF 物理页或文本行）与原文片段；
- 只引用 `direct`；`coincident` 必须写成"同一段提到"；
- 数值必须带单位；原文没写单位就写"单位未报告"；
- 冲突必须两段都引，且指出各自的条件（模型尺度、数据集、预算）。

## 回答模板

```
结论：<一句话，指明依据的边>
证据：<A —rel→ B（doc pN：“…”）>
冲突/限制：<若有相反结论或 strength=coincident，写在这里>
缺口：<alias_candidates 或缺失术语；没有就写"未发现">
```
