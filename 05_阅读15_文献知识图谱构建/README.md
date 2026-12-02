# paper-knowledge-graph ｜ 文献知识图谱构建

从科研文献抽出有来源的实体和关系，把节点和边绑回实际 JATS 段落、PDF 物理页或文本行；支持反向比较、邻居、数值与路径查询。

适配 2026 玻尔高校挑战赛 · 郑大分站赛第一期第 5 题「阅读15｜文献知识图谱构建」（`product-arena-10-760d1a0b`），当前 Skill 版本 1.1.0。
技能不绑定赛事：任何"跨文献比较、找矛盾结论、导出可读图谱"的场景可直接用。

## 它解决什么

| 要求 | 常见失败 | 本技能的做法 |
|-|-|-|
| 抽得准 | 模型按常识补出原文没有的实体 | 只抽字面串；清洗前置虚词；每节点必带证据 |
| 连得对 | 把共现、综述转述当成结论 | 关系机械核验两端和方向；否定、假设、转述只作背景，比较保留条件 |
| 对得齐 | 缩写与全称变两个节点，或把 `YOLO` 并进 `YOLOv8` | 只合并可说出理由的别名；其余进候选待人工 |
| 回得去 | 图好看但问不出处 | 节点、边和指标保存真实段落/页/行、引文与定位；`validate` 重读原件 |

## 快速开始

无需安装、无需联网、无需 API key：Python 3.9+ 标准库，PDF 读取自带（含 AES 解密）。

```bash
python scripts/kg_extract.py  --input paper_a.pdf paper_b.md --out out
python scripts/kg_validate.py --graph out/graph.json --input paper_a.pdf paper_b.md
python scripts/kg_query.py    --graph out/graph.json conflicts
python scripts/kg_export.py   --graph out/graph.json --out out
```

评测环境一条命令：`python scripts/harness_entry.py`（`/input` → `/app/output`）。

对含 `corpus-manifest.json` 的案例用 `python scripts/harness_entry.py --input corpus --out out --queries queries.json`；也可用 `kg_extract.py --corpus corpus` 和 `kg_validate.py --corpus corpus` 分步。普通 Markdown 示例保留原来命令。

## 三件产物 + 三条查询

- `graph.json`：主产物（节点、边、别名合并、候选）
- `graph.graphml`：Gephi/yEd 可开
- `graph.html`：单文件、无外链，评审直接打开就能看
- 查询：`conflicts`（方向相反的结论并列）、`neighbors`、`metrics`、`path`

## 验证情况

1.1.0 本地用两篇合成 JATS 段落索引做全流程复跑：两篇独立作者身份、重叠段落 ID、同词不同实验、同缩写不同全称、正负向和转述。3 条有据查询获得结果，另有 1 条跨实验路径明确未找到。以更换来源、倒置关系、篡改 60 字符后缀等反例验证拒绝。另复跑下方原有 Markdown 示例。上述是开发验证，非官方固定案例，也不主张平台分数或基线增益。

包内 `examples/` 就是那对**结论相反**的语料，可直接复跑：

```bash
python scripts/kg_extract.py  --input examples/paper_a.md examples/paper_b.md --out out
python scripts/kg_validate.py --graph out/graph.json --input examples/paper_a.md examples/paper_b.md
python scripts/kg_query.py    --graph out/graph.json conflicts
```

其中关于大/小模型尺度的混合表述不能充当无条件结论，应回看原句；没有可比条件的双方比较不应被定性为论文矛盾。

## 已知边界

- 只处理能给出字面串的抽取：隐喻、代词回指（"该方法"）不建节点，宁缺不猜。
- 跨文献同名不同物（如 `CDA`）不自动合并，交人工。
- PDF 若为扫描件（无文本层）会读不出，`input.documents[].error` 会说明。
- 表内数值目前从整句抽取，跨行表格的单元格归属需人工复核。

详细规则见 `references/extraction-rules.md`，引用写法见 `references/query-guide.md`，借鉴来源见 [GitHub 公开 Skill 借鉴记录](references/github-comparison.md)。

## 许可

脚本与文档为本次参赛原创，不含第三方代码与论文原文。
