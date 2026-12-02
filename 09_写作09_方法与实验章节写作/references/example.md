# 输出样例（示例，非正式答案）

> **这是示例。** 底稿与草稿都位于 `examples/`，是为演示编写的假数据，
> 不对应任何真实实验。下面两段输出可由该目录直接复跑得到。

## 合格草稿

```
check: PASS  numbers=13 citations=7 errors=0 warns=2
  [warn] LIMIT_BOUNDARY_UNSOURCED L24  限制条件中的边界 1000 没有底稿来源
```

片段（节选）：

```
实验在 COCO v2017 上进行，划分沿用官方设置：训练集 118287 张、验证集 5000 张 `[config.yaml:5]`。
优化器为 SGD，学习率 0.01，批大小 64，训练 300 个 epoch `[config.yaml:9]`。
训练在 A100-80G 上完成，PyTorch 2.1.0、CUDA 12.1 `[config.yaml:15]`。
相比基线设置，本配置在验证集上把 mAP50 提升到 0.512，mAP50_95 为 0.371 `[train.log:4]`。
```

两处 `warn` 是对的：限制里的"1000 张""4000 像素"是作者设定的边界，配置里不会有，
标出来让作者确认依据，而不是逼他编一个来源。

## 不合格草稿

```
check: FAIL  numbers=8 citations=0 errors=8 warns=3
  [ERR] INVENTED_NUMBER      L9   数值 0.05 不在事实底稿中
  [ERR] MISSING_PARAM        L-   底稿里有「随机种子」，正文没有写到
  [ERR] REPRO_INCOMPLETE     L-   复现清单缺少「运行命令」
  [ERR] VERSION_DRIFT        L-   底稿中的版本 v2017（dataset.version）没有出现在正文
  [ERR] CLAIM_UNSUPPORTED    L17  比较性表述缺少指标
  [warn] LIMIT_VAGUE         L19  限制条件像套话（出现“由于时间/未来工作”等）
```

对应的坏句子与改法：

| 坏句子 | 问题 | 改成 |
|-|-|-|
| 学习率 0.05 | 底稿是 0.01 | 学习率 0.01 `[config.yaml:9]` |
| 在 COCO v2021 上 | 版本漂移 | 在 COCO v2017 上 `[config.yaml:5]` |
| 本方法优于基线，效果提升明显 | 无指标、无基线 | 相比基线 X（同预算），mAP50 从 0.489 升到 0.512 `[train.log:4]` |
| 由于时间有限，未做更多实验 | 套话 | 当训练集少于 1000 张时，批大小 64 使迭代数不足，学习率调度无法收敛 |

## 用法要点

1. 先跑 `facts.py` 拿到 `gaps`，再动笔；
2. 每个数值后写 `[文件:行号]`；
3. 交付前 `check_draft.py` 的 ERROR 必须为 0；
4. `warn` 逐条判断并在正文说明，不要静默忽略。
