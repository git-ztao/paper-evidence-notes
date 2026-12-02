# 第 4 题｜阅读14 Nanopublication

技能版本：1.0.0。题目编号：`product-arena-09-0e8befd4`。本包解决“给定科研材料中的原子断言拆解、最小证据绑定和结构化导出”，不要求调用论文数据库或公开发布服务。

将本目录作为一个技能交给具备本地文件及 Python 运行能力的 Agent，使用 `$nanopublication`，或明确指定读取这里的 `SKILL.md`。运行时 Python 3.9+，JSON/JATS/XML/Markdown/文本/表格文本走 Python 标准库，不用联网安装。文本型 PDF 使用已安装的 `pdftotext`，或在找不到该程序时使用 `pypdf`；实际安装和版本由执行环境管理。读不到 PDF 文本时记录页号；有 OCR/渲染工具可认读后再核查，脚本不自动校正 OCR 或把空文本生成为证据。

| 原始材料 | 定位方式 |
| --- | --- |
| 结构化文章 JSON | 原始文件＋RFC 6901 JSON Pointer＋块内字符跨度，材料给出的段落/页码等可同时保留 |
| JATS / XML | 原始文件＋带同名序号的 XML 元素路径＋JATS ID（若提供）＋块内字符跨度；按 XML 文本节点顺序拼接，表格记录原行组和格位置 |
| Markdown / TXT / CSV / TSV | 原始文件＋行区间＋块内字符跨度；由原文行定位，不将行区间冒充页码 |
| PDF（文本层） | 文件物理页（从 1 开始）＋提取页内行区间＋提取文字的块内字符跨度；外观和字符顺序应独立看原页核对 |

主文本和元数据独立存储时，用一次 `--source 'paper.md::metadata.json#/paper'`：前半部分是原始文本，后半部分指向确实属于该文献的元数据对象。多篇论文须独立提供路径/JSON 选择范围，不能把第一篇元数据复用给其余文献。文件必须在指定原始输入目录下。图表表示为标题、表头、行列与可定位单元格；如缺少表头、图像分辨率、单位、关键条件或版本，保留未知并列可接管位置。材料的哈希证明所引用的是这份本地资产，并不保证论文内容或作者身份真实，因此元数据歧义仍需复查。

使用 [SKILL.md](SKILL.md) 的三步命令调用，记得按实际根目录替换路径。正常运行输出：

| 文件 | 内容 |
| --- | --- |
| `result.json` | 保留原 `case_id` 和 `output_contract` 字段；断言、来源、状态、边界、范围及变更记录 |
| `assertions.jsonl` | 稳定 ID 的断言，一行一个 JSON 对象，可直接批量查询 |
| `nanopublications.trig` | 有可用断言时生成；每条四个 RDF 命名图，适合传给下游 RDF 数据集解析器 |
| `review.json` | 被拒候选、去重理由、元数据/工具异常、范围及语义复核记录 |

退出码 0 表示工具写入/复跑成功，请同时看运行状态（仍可能是 `partial`）。退出码 2 表示输入或重放失败，缺失语料也可留下索引问题清单；3 表示未满足原始输出契约，先对照 `review.json` 补齐后重跑。正常核验顺序为：读来源并核对断言蕴含 → 重新读取输入复跑哈希和引文定位 → 解析结果 JSON 和 RDF → 检查状态及合同字段。全文检查以题面给定作用域为准，处理长材料时分批产生已核实的中间草稿。

## 最小调用示例

从技能目录运行（把 `../nano-example` 换成一个不存在的输出目录）：

```sh
python3 -B examples/demo.py --out ../nano-example --one
```

**示例输入（合成）**：“在 4 °C 时，样品甲的响应时间为 6 ms。”示例脚本建立索引、填入示意草稿、调用真实导出器并重放。**示意输出节选**：

```json
{
  "case_id": "synthetic-nano-demo",
  "status": "completed",
  "nanopublications": [
    {"subject":"样品甲响应时间","relation":"has_value","object":"6 ms",
     "qualifiers":{"温度":"4 °C"}}
  ]
}
```

去掉 `--one` 可执行 [20 条合成断言练习](examples/practice.json) 及机械回归。[参考键](examples/answer-key.json) 用于练习验收。运行会检查段落逐字对齐、跨段落的联合证据、严格重复归并、不同引文和错误跨度拒绝、输出契约缺失、原始资产改变以及回复核验。合成题没有真实实验结果，不作官方案例答案或增益对照。建议练习时先隐藏参考键：独立从源中提取，再对照受控方向、范围、否定、归因及限定字段。

## 借鉴与边界

- [nanopub-py](https://github.com/Nanopublication/nanopub-py/blob/main/docs/getting-started/what-are-nanopubs.md) 和 [Nanopublication Guidelines](https://nanopub.net/docs/guidelines/)：采用断言、证据来源和包发布信息分离，并由 Head 链接；本包增加引文原文重定位、元数据原字段定位和拒绝未绑定引文的流程。
- [nanopub-rs](https://github.com/Nanopublication/nanopub-rs)：借鉴可验证、可序列化的思路；这里使用局部内容哈希，产物是未签署的本地草案，没有冒用 Trusty URI、发布状态或作者身份。
- [Agent-Native-Research-Artifact 编译 Skill](https://github.com/ARA-Labs/Agent-Native-Research-Artifact/blob/main/skills/compiler/SKILL.md)：借鉴“原文明确”与“推断”的分层；本包将其落实为机器可读的证据角色、置信度理由和字符回放。

上述链接供维护和设计参考，无第三方项目代码或运行依赖。牵涉关系方向、文意、统计限度和图像的判断仍由 Agent 或读者复核；脚本检测等值的原子主键和可能异常的数值，不宣称能形式化证明科学断言。
