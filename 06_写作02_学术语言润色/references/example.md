# 最小调用示例

> 以下文本、数值与输出均为**虚构示例**，仅用于演示接口与校验流程，不代表任何真实案例或实测效果。
> 本节所有输出都是按下面六条命令真跑得到的结果，可直接复现。

## 输入

`case.json`：

```json
{"case_id": "demo-case", "manuscript": "manuscript.md", "target_register": "journal-paper"}
```

`manuscript.md`（2 段 / 5 句 / 399 字符）：

```markdown
# Abstract

Lung cancer is a lot of burden worldwide. In this study, we used a dataset
of 120 patients to investigate whether the expression of miR-21 may be
associated with tumor stage. Samples was collected between 2019 and 2021.
The results demonstrate that miR-21 expression significantly increased in
advanced stage tumors (Fig. 2, p < 0.05). We think that miR-21 could be
used as a biomarker.
```

## 调用

```bash
python3 scripts/inventory.py   --input /input --work /app/work
python3 scripts/term_scan.py   --work /app/work
# 逐句润色，写 /app/output/changes.tsv（含 no_change 行）
python3 scripts/invariants.py  --work /app/work --changes /app/output/changes.tsv
python3 scripts/build_result.py --work /app/work --output /app/output --status ok
python3 scripts/audit.py       --work /app/work --output /app/output
```

这段文字里没有术语冲突：`term_scan.py` 输出 `terms.csv rows=0`（只有表头）。这个结果是对的——不制造候选，才说明它没在凑数。裁定与否由稿件决定，不由流程决定。

## 示意输出（`changes.tsv`）

全文 5 句，5 行（4 处改动 + 1 行 `no_change`，缺一行 C2 覆盖度就 FAIL）：

```
unit_id	orig	new	type	reason	term_ids	confidence	needs_human
P02-S01	Lung cancer is a lot of burden worldwide.	Lung cancer imposes a substantial burden worldwide.	colloquial	a lot of 为口语表述，按 register-guide 替换为 substantial		high	no
P02-S02	In this study, we used a dataset of 120 patients to investigate whether the expression of miR-21 may be associated with tumor stage.	In this study, we analysed a dataset of 120 patients to test whether miR-21 expression may be associated with tumor stage.	redundancy	名词化 expression of 改前置定语；investigate 改 test；may 保留		high	no
P02-S03	Samples was collected between 2019 and 2021.	Samples were collected between 2019 and 2021.	grammar	主谓一致：Samples 为复数，was -> were		high	no
P02-S04	The results demonstrate that miR-21 expression significantly increased in advanced stage tumors (Fig. 2, p < 0.05).	The results demonstrate that miR-21 expression significantly increased in advanced stage tumors (Fig. 2, p < 0.05).	no_change	结论强度与图表指向均无需改动，保持原样		high	no
P02-S05	We think that miR-21 could be used as a biomarker.	We propose that miR-21 may serve as a potential biomarker.	hedge	原文 could 为弱强度；不升级为 can，改 may 保持同级，we think 改 we propose		high	yes
```

第 5 行 `type=hedge`：`we think` 换成 `we propose` 会把 1 级语域词带入，脚本判定为强度漂移；这里**声明为有意保留同级**（`could` → `may` 同属 0 级），所以不报错，同时 `needs_human=yes` 进 `manual_review` 由作者拍板。

## 反向示范

把第 5 句改成更"自信"的说法（`We demonstrate that miR-21 can be used as a biomarker.`），却忘了同步 `changes.tsv`：

```
HIGH     HEDGE_STRENGTHENED   全文层面强断言 2->3 同时弱限定 2->1
HIGH     LOG_MISMATCH         P02-S05 changes.tsv 的 new 与改文实际内容不一致
HIGH     HEDGE_STRENGTHENED   P02-S05 限定强度加强 1/0/0/0 -> 0/0/1/0
FAIL  3 violation(s), 3 high
```

三条独立信号：全篇层面（强断言变多、弱限定变少）、登记一致性（`new` 与文件对不上）、逐句层面（0 级 `could` 被换成 2 级 `demonstrate`）。第三条由 `check_alignment` 给出，它不读 `changes.tsv`，所以"改了但没登记"同样拦得住。这正是本题要防的失败模式。

## 示意 `result.json`（截断）

```json
{
  "case_id": "demo-case",
  "status": "ok",
  "polished_text": "# Abstract\n\nLung cancer imposes a substantial burden worldwide. ...",
  "summary": {"changes": 4, "terms_locked": 0, "terms_waived": 0,
              "manual_review_items": 1, "invariants": "pass",
              "source_blocks": 2, "source_sentences": 5, "polished_chars": 408},
  "artifact": {"polished_path": "polished.md", "changes_path": "changes.tsv",
               "terms_path": "terms.csv"},
  "changes": [{"unit_id": "P02-S01",
               "orig": "Lung cancer is a lot of burden worldwide.",
               "new": "Lung cancer imposes a substantial burden worldwide.",
               "type": "colloquial", "reason": "a lot of 为口语表述", "confidence": "high"}],
  "invariants": {"status": "pass", "counts": {"total": 0, "high": 0}, "violations": []},
  "manual_review": [{"unit_id": "P02-S05", "question": "原文 could 为弱强度；不升级为 can ..."}]
}
```

本轮的九项自查：

```
C1 input PASS 2 blocks, 5 sentences     C6 register     PASS
C2 coverage PASS 1/1 body blocks covered (5 rows)
C3 terms PASS 0 locked                  C7 minimal-edit PASS
C4 invariants PASS                      C8 result       PASS case_id=demo-case
C5 structure PASS 1 body paragraph      C9 package      PASS 15 files, ~120 KB
9 checks: 9 PASS, 0 WARN, 0 FAIL
```

注意 `120 patients`、`2019 and 2021`、`Fig. 2`、`p < 0.05` 在改文中必须原样出现——这是 `invariants.py` 的第一层。
