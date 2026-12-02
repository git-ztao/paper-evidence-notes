# 导出、检索和跨论文复用

Agent 按原章写证据笔记后，先用 `audit_notes.py` 产生匹配这份 JSON 的审计报告。正式案例优先用 `--strict`，全篇报告再加 `--require-core`。两个子命令都核对原始笔记文件 SHA-256 与通过的报告是否一致；编辑笔记后需要重新审计。使用普通审计报告也可以导出，但卡片中的 `audit_scope` 保留为 `standard`。自动检查通过不证明语义成立。

```sh
python scripts/audit_notes.py notes.json --index demo-index --report demo-audit.json
python scripts/reuse_notes.py export notes.json --audit demo-audit.json --out demo-export
python scripts/reuse_notes.py query notes.json --audit demo-audit.json --field result --term "mean latency"
```

- `reading-notes.md`：每篇来源独立成组；保持原章顺序和父子关系。逐条列出证据 ID、来源位置、引文、条件和状态。分区与人工核验保持可辨。
- `paper-cards.json`：按每篇来源拆分六个字段。数组若空只表示该字段没有导出笔记，不能当“论文未报告”。保留用来判断可比性的原条件、证据、声称者和人工判断。下游先核对条件和指标口径，不能拿两张卡片上的数字直接比较。
- `notes-index.jsonl`：一行一个条目，保留条目 ID、章节、证据来源、定位及别名。按 `--source`、`--field`、`--state`、`--section` 筛选，多个 `--term` 要求全部匹配；术语可命中条目的 `terms` 或条件。用 `--in-evidence` 才把原文短摘一起纳入检索。全半角与大小写统一用于匹配，原文展示保持原样。

论文卡片的每一条保留原条目 ID，不合并跨论文的不同实验或版本，也不生成没有来源的补充事实。导出不会修改正式的 `result.json`。如果任务限制最终文件名、字段或数量，在工作目录留这套侧车，并按运行契约选择哪些需要交付。
