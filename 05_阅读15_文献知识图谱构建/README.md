# paper-knowledge-graph ｜ 文献知识图谱构建

从几篇论文里抽出实体与关系，**只在同一句原文里建边**，把每个节点与每条边绑回
页码与原文片段，并支持"冲突 / 邻居 / 数值 / 路径"四类可引用的查询。

适配 2026 玻尔高校挑战赛 · 郑大分站赛第一期「阅读15｜文献知识图谱构建」。
技能不绑定赛事：任何"跨文献比较、找矛盾结论、导出可读图谱"的场景可直接用。

## 它解决什么

| 要求 | 常见失败 | 本技能的做法 |
|-|-|-|
| 抽得准 | 模型按常识补出原文没有的实体 | 只抽字面串；清洗前置虚词；每节点必带证据 |
| 连得对 | 把共现、综述转述当成结论 | 关系必须同句含两端；`direct`/`coincident` 分级；主语不取数据集 |
| 对得齐 | 缩写与全称变两个节点，或把 `YOLO` 并进 `YOLOv8` | 只合并可说出理由的别名；其余进候选待人工 |
| 回得去 | 图好看但问不出处 | 节点/边带 doc+page+offset；`validate` 重读原文逐条比对 |

## 快速开始

无需安装、无需联网、无需 API key：Python 3.9+ 标准库，PDF 读取自带（含 AES 解密）。

```bash
python scripts/kg_extract.py  --input paper_a.pdf paper_b.md --out out
python scripts/kg_validate.py --graph out/graph.json --input paper_a.pdf paper_b.md
python scripts/kg_query.py    --graph out/graph.json conflicts
python scripts/kg_export.py   --graph out/graph.json --out out
```

评测环境一条命令：`python scripts/harness_entry.py`（`/input` → `/app/output`）。

## 三件产物 + 三条查询

- `graph.json`：主产物（节点、边、别名合并、候选）
- `graph.graphml`：Gephi/yEd 可开
- `graph.html`：单文件、无外链，评审直接打开就能看
- 查询：`conflicts`（方向相反的结论并列）、`neighbors`、`metrics`、`path`

## 验证情况

```
tests/selftest.py      24/24 passed  实体/关系/别名/冲突/数值归属/路径/导出
tests/negative_test.py 10/10 passed  篡改引文、悬空边、无依据合并、坏输入
scripts/audit.py       PASS          包体、编码、编译、无本地路径
```

自测语料包含一对**结论相反**的文献，用来证明"冲突不选边、两句都留证"。

## 已知边界

- 只处理能给出字面串的抽取：隐喻、代词回指（"该方法"）不建节点，宁缺不猜。
- 跨文献同名不同物（如 `CDA`）不自动合并，交人工。
- PDF 若为扫描件（无文本层）会读不出，`input.documents[].error` 会说明。
- 表内数值目前从整句抽取，跨行表格的单元格归属需人工复核。

详细规则见 `references/extraction-rules.md`，引用写法见 `references/query-guide.md`。

## 许可

脚本与文档为本次参赛原创，不含第三方代码与论文原文。
