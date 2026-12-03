# 变更记录

## 3.0.0

**新增修复阶段**：从"只诊断"变成"诊断 + 可证明的修复 + 复检"。

- `scripts/repair.py`：7 类 `safe` 规则、2 类 `review`、5 类 `manual`；三种操作
  （字符替换、行插入、整行移动）；两阶段应用顺序（先不增删行的，按行号从大到小；
  再插入行，按内容锚点从大到小）。
- `harness_entry.py`：新增 `--no-repair`、`--include-review`、`--no-verify-repair`、
  `--repair-project`、`--allow-static-success`；产出 `repaired/`、`repair_plan.json`、
  `repair.md`，并把 `change_log` 从 `staged_project` 升级为逐条 `repair_applied`。
- **状态语义重构**：`status` 改由 `verification.level` 决定（4 编译 / 3 修复复检 /
  2 静态干净 / 1 有问题）。原来"无引擎一律 `partial`"的结构性天花板被移除——修好并
  复检干净的工程可以判 `success`，但 level 2（没产物）仍需显式授权。
- 新增 `examples/fixable/`（4 个 error 全部可证明可修）与 4 条 selftest 用例，
  测试数 48 → 54。
- 新增 `references/repair-playbook.md`、`references/benchmark.md`。

修掉的两个真实缺陷：

1. 修复应用顺序错误，导致插入行后行号漂移，字符替换落到错的偏移（`bad` 只从 8 降到 6）；
2. 修复副本最初命名为 `project-001`，与 `project.stage()` 的暂存目录撞名，
   会把未改动的暂存副本覆盖掉。

## 2.0.0

- `run()` 开头统一 `os.path.realpath`：Windows 8.3 短路径或符号链接会让
  `Path.relative_to` 在运行中途抛 `ValueError`（真实崩溃过）。
- 输入目录不存在时先落盘契约形状的 `result.json` 再返回，不再只留 stderr。
- 多文件工程：字面 `\input/\include` 按出现位置展开为事件流，统一推演图/表/公式编号，
  证据位置仍取原文件行号；尊重 `includeonly` 与 `iffalse`。
- `selftest.py` 覆盖正常、边界、故障注入与 Harbor 包体规则（48 项）。

## 1.0.0

- 26 类结构检查、引用与编号推演、`.bib` 校验、编译驱动与日志解析、改稿语义比对、
  复现清单；全部结论落到 `文件:行:列` 并附根因与改法。
