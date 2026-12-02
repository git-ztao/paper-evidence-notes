# 输出样例（示例，非正式答案）

> **这是示例。** 语料是 `tests/fixtures/` 下两份为测试编写的短文，不是赛事案例，
> 也不是任何论文的结论。数值仅用于说明字段用法。

## 命令

```bash
python scripts/kg_extract.py  --input tests/fixtures/paper_a.md tests/fixtures/paper_b.md --out out
python scripts/kg_validate.py --graph out/graph.json --input tests/fixtures/paper_a.md tests/fixtures/paper_b.md
python scripts/kg_query.py    --graph out/graph.json conflicts
```

## 抽取与校验

```
blocks=9 nodes=12 edges=4 merges=2 candidates=0
validate: PASS  nodes=12 edges=4 direct=4
```

## 冲突查询（跨文献最重要的一个）

```
query=conflicts answered=True
  conflict: YOLOv9 <> YOLOv10
      YOLOv10→YOLOv9  paper_a.md p1 “YOLOv10 优于 YOLOv9，在 COCO 数据集上达到
                       53.4 AP，并使用一致双分配（CDA）去掉 NMS 后处理延迟。”
      YOLOv9→YOLOv10  paper_b.md p1 “本文认为 YOLOv9 优于 YOLOv10 在大模型尺度上
                       成立，但小模型尺度上结论相反。”
```

这份输出正好示范了本题的关键点：**两篇文献给出相反结论，图谱并列保留，不选边**，
而且两段原文都能点回去（`doc + page + quote`）。

## 回答应该怎么写

```
结论：两篇文献对 YOLOv9 与 YOLOv10 的优劣结论相反，不能合并成一句"后者更好"。
证据：paper_a.md p1 称 YOLOv10 优于 YOLOv9（53.4 AP，去掉 NMS）；
      paper_b.md p1 称该结论仅在大模型尺度成立，小模型上相反。
限制：两处的模型尺度与评测条件不同，图谱只记录"同句有相反表述"，
      具体适用条件需回原文第 1 页核对。
```

## 别名处理示例

`可编程梯度信息（PGI）` 被合并为一个节点，合并依据留在 `alias_merges`：
"全称与缩写在同一句原文中并列出现"，并附该句作为证据。

相反，`YOLO` 与 `YOLOv8` **不合并**：包含关系不是同一对象，`validate` 会以
`ambiguous_bare_name` 提醒——查询时必须写全称。

## 数值归属示例

```
python scripts/kg_query.py --graph out/graph.json metrics --node YOLOv9
  AP = 53.0   (paper_a.md p1)
  AP = 53.4   (paper_a.md p1)  [同句上下文，主语待核]
  AP = 1.1    (paper_a.md p1)  [同句上下文，主语待核]
```

53.0 的主语是 YOLOv9，可直接引；53.4 属于同句里的 YOLOv10，1.1 是比较差值。
三者混用就是"数字搬家"，这是文献综述最典型的错误之一。
