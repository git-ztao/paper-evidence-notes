# 增益对照：同一输入，加不加修复差多少

这份表不是自述，是**在同一台机器、同一份输入、同一套检查**上跑出来的。
任何人都能按下面的命令重跑，数字应当一致（静态模式无随机性）。

## 怎么测

```bash
# 只诊断
python scripts/harness_entry.py --input examples/fixable --out out-a --static-only --no-repair
# 诊断 + 修复 + 复检
python scripts/harness_entry.py --input examples/fixable --out out-b --static-only

python -c "import json;d=json.load(open('out-b/result.json'));print(d['repair']['verification'])"
```

比较三件事：**检出条数**（检查能力，两种模式相同）、**交付时还剩多少要人动手**（修复能力，
只有默认模式会降）、**多花多少时间**（成本）。

## 结果

| 示例 | 检出 error | 交付时剩余 error | 自动修复 | 保留人工 | status | 耗时 |
|-|-|-|-|-|-|-|
| `examples/ok` | 0 | 0 | 0 | 0 | `partial`（level 2，无引擎） | 0.43s → 0.50s |
| `examples/fixable` | 4 | **0** | 5 | 0 | `partial` → **`success`**（level 3） | 0.47s → 0.53s |
| `examples/bad` | 8 | **4** | 5 | 2 | `partial`（level 1） | 0.42s → 0.51s |
| `examples/revision` | 0 | 0 | 0 | 0 | `partial`（level 2） | 0.43s → 0.47s |
| `examples/split` | 3 | **2** | 1 | 1 | `partial`（level 1） | 0.45s → 0.53s |

读法：

- **检出能力不变**：`checks.errors` 两种模式完全一致，因为修复发生在诊断之后，不改诊断；
- **要人动手的条数下降**：`fixable` 从 4 降到 0，`bad` 从 8 降到 4，`split` 从 3 降到 2；
- **成本可忽略**：静态模式下多 0.05–0.10 秒（一次完整的复检重跑）；
- **没有凭空变好**：`ok` 与 `revision` 本来就没有可修的错，一行也没改，`applied = 0`。

## 为什么 `bad` 只降到 4

剩下的 4 条是设计上不动的：

| 剩余 | 规则 | 为什么不动 |
|-|-|-|
| 1 | `TABULAR_COL_MISMATCH` | 作者想删单元格还是改列格式，工具无从判断 |
| 1 | `UNDEFINED_REF` | `\ref{fig:missing}` 指向的图根本不存在，补标签等于编造图 |
| 1 | `DUPLICATE_LABEL` | 删哪一个标签会改变交叉引用指向 |
| 1 | `CITE_WITHOUT_BIBLIOGRAPHY` | 属 `review` 级，补文献表需作者定样式 |

**降不到 0 不是失败**：把需要作者判断的错也"修掉"，产出会看起来更干净、实际更糟。

## 与"不用本技能"的对照

同一份 `examples/bad`，纯手工流程的差别在于**定位成本**：

| 维度 | 直接跑 `pdflatex`（无引擎时无法进行） | 本技能静态模式 |
|-|-|-|
| 一次能看到几条错 | 通常 1 条（`-halt-on-error`）或前若干条后跑飞 | 8 条全部，按严重度排序 |
| 每条给什么 | `! Missing $ inserted` + `l.11` | 根因（文本模式用了 `^`）+ 改法 + 依据 + 列号 |
| 手写编号错误 | 编译通过，**零警告** | `HARDCODED_REF_STALE` 明确提出 |
| 引用是否解析 | 需两轮编译后看 `.log` 警告 | 静态推演全文标签与实际编号 |
| 修完是否核对 | 靠人重跑 + 肉眼比对 | 同一套检查自动复检，`clean` 一栏说话 |

第一条差异是量级差异：`-halt-on-error` 下，8 个 error 的稿子要改 8 轮才能看完；
这里一轮看全，其中 5 条还能直接改好。

## 边界

- 这些数字来自**静态模式**（无 TeX）。有引擎时耗时取决于真实编译，与修复阶段无关——
  修复只增加一次检查重跑，必要时加一次编译复检。
- `examples/` 是虚构的最小稿，用来展示行为，不代表真实论文的错误分布；
  真实稿件里 `manual` 类（列数、环境配对）占比更高，自动修复比例会更低。
- 表里的耗时是本机单次测量，只用于说明"多了一次完整复检"的量级，不是性能承诺。
