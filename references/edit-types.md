# 修改类型标签与最小编辑原则

## 最小编辑原则

润色的目标是**让原文正确且得体**，不是让原文变成你写的。判定顺序：

1. 能改一个词，不改一个短语
2. 能改一个短语，不改整句
3. 改整句时，`reason` 必须说明"为什么局部修改不够"（如语序错误导致歧义、信息重心错位）
4. 整段重写只在两种情况下允许：原文存在结构性错误（论证顺序断裂）、或任务明确要求改写（如"改写成投稿信"）

审计脚本按 `difflib` 相似度判定：相似度低于 0.45 而标签是局部修正类（grammar/punctuation 等），会报 `C7 WARN`，评审可据此质疑"说是改语法，实际重写了"。

## type 取值

### 局部修正类（不得改变句意）

| type | 适用 | 例子 |
|---|---|---|
| `grammar` | 主谓一致、时态、语态、非谓语 | `samples was` → `samples were` |
| `article` | 冠词缺失/误用 | `in vitro model` → `an in vitro model` |
| `preposition` | 介词搭配 | `depend of` → `depend on` |
| `plural` | 单复数 | `datas` → `data` |
| `spelling` | 拼写、大小写 | `mitochondira` → `mitochondria` |
| `punctuation` | 标点、连字符、空格 | `well known` → `well-known` |
| `agreement` | 指代一致 | `each sample ... their` → `its` |

### 词汇与术语类

| type | 适用 | 注意 |
|---|---|---|
| `terminology` | 按术语表统一写法 | 必须填 `term_ids` |
| `abbreviation` | 缩写首次出现给全称 | 只改首次出现处 |
| `word-choice` | 搭配不当、用词不准 | 不得换成更强的断言词 |
| `redundancy` | 冗余、重复、名词化滥用 | `perform an analysis of` → `analyze` |

### 语域与风格类

| type | 适用 | 注意 |
|---|---|---|
| `register` | 口语化、宣传化、绝对化 | 只降调，不升调 |
| `colloquial` | 口语词替换 | `a lot of` → `many` |
| `clarity` | 长句切分、指代明确化 | 切分后不得丢失限定成分 |
| `cohesion` | 连接词、段落衔接 | 不得新增因果 |
| `chinese-english` | 中式英语、直译腔 | 见 register-guide |

### 必须显式声明的类别

| type | 何时用 | 为什么单列 |
|---|---|---|
| `hedge` | 动过限定强度相关词 | 审计会独立复核，未声明即判 high |
| `meaning` | 主动改变表述范围或断言 | 默认禁止，必须写清依据 |
| `structure` | 拆分/合并句子或段落 | 影响段落数比对 |
| `format` | LaTeX/HTML 标记、编号格式 | 不得改标记语义 |
| `no_change` | 逐句看过但无需改动 | 覆盖度检查依赖此行 |

## 一处改动涉及多类时

按**主导动机**选一个 type，次要类型写进 `reason`。例：既统一术语又改单复数，主导是术语就填 `terminology`，`reason` 写"统一为 locked 术语 mitochondria；顺带修正复数"。

## 不许改的

- 数字、单位、百分比、范围、显著性水平
- 引用编号与作者-年份格式
- 图表编号与指向（`Fig. 2` 不能变 `Figure 2` 以外的形式，除非全文统一且同步改）
- 公式内容
- 作者姓名、机构、基金号
- 否定词的位置与数量
