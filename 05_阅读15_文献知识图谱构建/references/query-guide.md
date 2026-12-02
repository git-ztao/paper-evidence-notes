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

只找**同一对对象、方向相反**的 `outperforms`。这是跨文献阅读最容易漏掉的东西：两篇
都说自己更好，而两段原文常常分处两页。输出并列两段引文，回答时**不要选边**，要写
"文献 A（p2）称…，文献 B（p5）称…，条件分别为…"。

### 4. path — 两点之间有没有证据链

```bash
python scripts/kg_query.py --graph out/graph.json path --from YOLOv8 --to YOLOv10
```

最多 3 步。`answered=false` 只说明"图上没有有证据的路径"，**不等于**"两者无关"。

### 5. ask — 用自然语言问

```bash
python scripts/kg_query.py --graph out/graph.json ask --query "哪个方法优于 YOLOv9"
```

按词找锚点；词不全时返回 `answered=false` 与 `missing_terms`。这时应在回答里写
"材料中未出现 X"，而不是替换成相近的词。

## 引用写法

```
YOLOv10 在 COCO 上报告 53.4 AP（paper_a.pdf p1：“YOLOv10 优于 YOLOv9，在 COCO
数据集上达到 53.4 AP”）。
```

规则：

- 关系引用写 `A —关系→ B`，并在括号里给 `doc p页码` 与原文片段；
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
