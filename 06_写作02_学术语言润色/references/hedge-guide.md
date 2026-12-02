# 限定强度守恒

润色最常见的隐性破坏：把"可能"改成"证明"。读者看不出语法问题，但作者的论断被悄悄加强了。评审会专门查这一项，本技能用脚本逐句比对。

## 四级强度表

| 级别 | 英语 | 中文 | 含义 |
|---|---|---|---|
| 0 弱 | may, might, could, possibly, perhaps, presumably, it is conceivable, suggest, appears to, seems to, tentative | 可能、或许、也许、似乎、推测、有待、尚不清楚、不太清楚 | 不排除其他解释 |
| 1 中 | likely, probably, indicate, consistent with, tend to, we argue, we propose | 提示、倾向、初步 | 证据支持但非定论 |
| 2 强 | demonstrate, show, confirm, establish, clearly, definitively, significantly | 证明前一步：显示、显著、明确表明 | 断言成立 |
| 3 最强 | prove, conclusively | 证明、证实、确证、确立了 | 排除其他解释 |

`prove / 证明` 单列一级，因为它是润色中最常被越级塞进去的词：`demonstrates` 改 `proves` 只动一个词，却把"支持"变成"排除"。脚本按词表计数，不判断上下文——`significantly increased (p < 0.05)` 里的 `significantly` 也计入 2 级，这种"伴随检验的事实陈述"应保留原词并在 `reason` 说明，不必当成过度断言删掉。

## 守恒规则

1. **同级互换允许**：`may` ↔ `might`、`suggest` ↔ `indicate`
2. **跨级必须声明**：0→2、2→3、3→0 等，`type` 填 `hedge`，`reason` 写明依据；否则审计报 `HEDGE_STRENGTHENED` / `HEDGE_WEAKENED`
3. **同句多强度词时看总体**：脚本算加权均值（级别 × 次数 再除以词数），均值变化 < 0.25 视为稳定；某个级别的词全被删光则直接判加强
4. **全篇也要看**：强断言变多、弱限定同时变少，即使逐句都"说得过去"，全篇层面也会报 `HEDGE_STRENGTHENED`
5. **不得为了"更学术"而升级**：`we think` → `we demonstrate` 是升级，正确做法是 `we think` → `we argue`（同级）
6. **不得为了"更谨慎"而降级**：`we show` → `we tentatively suggest` 属于削弱作者结论，除非作者要求

## 否定范围

否定词数量变化会触发 `NEGATION_SHIFT`（high）。以下改动**都是错的**：

| 原文 | 错误改法 | 为什么错 |
|---|---|---|
| not all samples | all samples not | 部分否定变全部否定 |
| does not support | does not contradict | 否定对象换了 |
| no significant difference | no difference | 删掉"显著"，结论变强 |
| failed to detect | did not detect | 前者暗示检出限问题，后者只是没看到 |
| 未能排除 | 排除了 | 否定丢失 |

`fail to` / `unable to` / `cannot` 三者不可互换：`fail to` 含"尝试过"的语用，`unable to` 指能力，`cannot` 指不可能。

## 因果与相关

| 原文 | 禁止改成 | 说明 |
|---|---|---|
| associated with | causes / leads to | 相关≠因果 |
| correlated with | predicts | 相关≠预测 |
| may contribute to | contributes to | 去掉 may 即成因果断言 |
| 伴随 | 导致 | 同上 |

## 量词与范围

`some` / `most` / `all` / `the majority of` 不可互相替换；`generally` / `in most cases` / `always` 是三个不同的覆盖范围。删除 `generally` 等于把有例外的结论说成普适结论。

## 条件与前提

`under these conditions` / `in this cohort` / `for this dataset` 这类限定短语是结论的适用边界，**不得删除**。删除后被审计判为 `meaning` 类未声明改动。

## 操作口诀

改完一句，回读三问：

1. 这句话比原文更确定了吗？→ 是，改回去
2. 否定的是同一件事吗？→ 不是，改回去
3. 适用条件还在吗？→ 不在，补回去
