# 文体与语域

先确定目标文体，再动手。文体判断依据优先级：`task.md` 的明示 > 稿件自身的标题与结构 > 默认"同行评审的期刊论文"。

## 五种文体对照

| 文体 | 允许的第一人称 | 时态惯例 | 语气 | 典型禁忌 |
|---|---|---|---|---|
| 期刊论文（IMRaD） | we（方法/结果） | 方法过去时，结论现在时 | 克制、可证伪 | 宣传词、绝对化、口语连接词 |
| 学位论文 | 本文/笔者 | 混合，方法与结果过去时 | 谦抑、交代完整 | 过度自信、省略推导 |
| 基金申请书 | 申请人/我们 | 现在时为主 | 有说服力但不夸张 | "填补空白""国际领先"等无据表述 |
| 审稿回复 | we thank / the authors | 现在时、过去时混用 | 礼貌、逐条对应 | 情绪化、回避问题、不复述原意见 |
| 英文摘要 | 通常不用 | 现在时（结论）+ 过去时（方法） | 信息密度高、无背景铺陈 | 首次出现的缩写、引用、图表号 |

## 口语化替换表

| 口语 | 学术 |
|---|---|
| a lot of / lots of | many / numerous / a substantial number of |
| big / huge | large / substantial |
| really / pretty / quite | （直接删）或 markedly |
| get / got | obtain / acquire / receive |
| kind of / sort of | somewhat（能删就删） |
| make sure | ensure |
| nowadays / these days | currently / in recent years |
| so far | to date |
| we all know / it is well known that | （删；该给引用） |
| obviously / of course | （删；有据则给引用） |

中文：`很多`→`较多`、`搞/弄`→`开展/实施`、`挺/蛮`→`较为`、`大家`→`研究者/学界`、`众所周知`→删或补引用。

## 绝对化与宣传化

| 危险表述 | 处置 |
|---|---|
| 首次 / the first | 需有检索依据；否则改 `据我们所知（to our knowledge）` |
| 唯一 / the only | 同上 |
| 完全 / 彻底 / completely | 改 `substantially` 或给出量化 |
| 从未 / never | 改 `has not been reported in our sample` |
| 国际领先 / world-leading | 删除或改为可测指标 |
| 显著提升（无检验） | 给出 p 值或改 `improved` |

审计脚本把**新增**的绝对化词判为 `ABSOLUTE_ADDED`（high）；原文已有的不算新增，但应在 `reason` 建议作者补依据。

## 中式英语与直译腔

| 症状 | 例 | 改法 |
|---|---|---|
| 名词化堆叠 | the improvement of the accuracy of the model | the model's improved accuracy |
| 无主句直译 | Through experiments, it was found that... | We found that... / Experiments showed that... |
| 逻辑连接词滥用 | Moreover, Furthermore, In addition 每句开头 | 保留真正转折处，其余删除 |
| 冗余动词 | carry out an investigation of | investigate |
| 信息重心错位 | 长状语前置，结论压到尾 | 结论前置，条件后置 |
| 逐字对译术语 | 深度学习模型被直译为 deep learning model（若领域惯用则保留） | 以领域惯例为准，写进术语表 |

## 段落与句长

- 单句超过 40 词（英文）/ 80 字（中文）时考虑切分，但**切分不得丢失限定成分**
- 段落首句承担主题句功能，末句承接下一段；润色不改这段功能
- 连续三句以上同一句式（如均为 `We + 动词`）可换句式，但属 `clarity` 而非 `grammar`

## 双语与混排

- 中英混排：术语首次出现给"中文（English）"，其后按术语表统一
- 全角/半角：中文正文用全角标点，英文与数字用半角，公式与代码保持原样
- 中英之间是否加空格：按目标期刊要求；未指定时全文统一，不加不算错
