# introduction-related-work

写作08：引言与相关工作写作。赛题 ID：`product-arena-04-4b82ad21`。版本：3.0.0（2026-12-03）。

本 Skill 将科研材料转换为可入稿的研究背景、相关工作、研究空白和本文贡献，并交付来源—段落—短引证据链、分组比较矩阵、空白推导链、贡献对照和参考文献表。正式事实依据仅为实际输入；示例均为合成接口测试。

## 1. 主要行为

- 按问题、方法或技术路线分组，在同一维度比较数据条件、结论、取舍和限制。
- 元数据、方法、结论、限制分别绑定到所声明论文的具体段落，不允许跨来源或跨段匹配。
- 空白复用已引工作的限制证据，区分共同限制、单一研究限制、冲突结论和未覆盖场景。
- 贡献只能绑定本文材料中的方法、图表或实验结果，并记录适用范围。
- 内部审计标记可渲染为数字、著者—年份或 LaTeX 引用，生成 `references.md`，LaTeX 模式另生成 `.bib`。
- 未核验、冲突或缺失证据会阻断总体 `success`；脚本以非零退出码报告校验失败。
- 自动填充已知语义的 `output_contract` 字段，核对受检 JSON 与交付 JSON 一致，并记录文件 SHA-256。

## 2. 依赖与目录

Python 3.9+ 标准库，无网络、第三方包或凭据依赖。PDF 可使用运行环境已有的 PyMuPDF 或 `pdftotext`；DOCX 正文使用标准库 ZIP/XML 解析。

```text
SKILL.md
references/
  method.md                    数据模式、写作规则、阻断码与语义边界
  output-contract.md           Harbor 路径、状态、合同字段和文件校验
  evaluation-alignment.md      评分细则与证据定位
  benchmark-protocol.md        配对对照、盲评与消融方法
scripts/
  pipeline.py                  盘点、领域校验、引用渲染、组装和自测
  specialist.py                来源限域与跨产物证据门控
  benchmark.py                 no-Skill/Skill 配对运行及盲评汇总
examples/
  minimal.json                 合成接口示例
  end_to_end.md                合成端到端调用说明
GITHUB_URL.txt
```

## 3. 快速验证

在本目录运行：

```bash
python -B scripts/specialist.py --selftest
python -B scripts/pipeline.py selftest
python -B scripts/benchmark.py self-check
python -B scripts/pipeline.py demo --work /tmp/intro-demo/work --output /tmp/intro-demo/output
```

Windows 可将 `/tmp/intro-demo` 换成一个不存在的工作目录。`demo` 会真实写出合成产物；`self-check` 只验证 benchmark 的执行与聚合逻辑，不是写作质量对照。

三条自测分别覆盖：

| 工具 | 验证范围 |
|-|-|
| `specialist.py` | 正向证据图；跨来源/错段落短引、空语料、未决状态绕过、重复支撑、错误元数据、非本文贡献、数值篡改、缺字段、缺章节、无锚点和自定义语言标题 |
| `pipeline.py` | 盘点到最终稿的完整流程、合同字段填充、全部文件存在、重复渲染一致、错误来源降级和缺输入阻断 |
| `benchmark.py` | 配对目录、顺序平衡、日志和用量采集、盲评聚合、失败退出传播；全部使用合成进程 |

退出码：0 通过；1 运行/自测错误；2 校验未通过或 `partial`；3 `blocked`。非零结果会保留结构化报告，不应被忽略。

## 4. Harbor 调用

```bash
# 1. 盘点并写出保底 result.json
python /skills/weekly-skill/scripts/pipeline.py inspect \
  --input /input --work /app/work --output /app/output

# 2. Agent 阅读 task.md、case.json、manifest.json 和 source_blocks.json，
#    按 references/method.md 写 related_work_matrix.json
python /skills/weekly-skill/scripts/specialist.py prewrite \
  --matrix /app/work/related_work_matrix.json \
  --blocks /app/work/source_blocks.json \
  --report /app/work/gate_prewrite.json

# 3. Agent 写 gap_and_contribution_map.json、evidence_map.json、introduction_draft.md
python /skills/weekly-skill/scripts/specialist.py postwrite \
  --matrix /app/work/related_work_matrix.json \
  --gap-map /app/work/gap_and_contribution_map.json \
  --evidence /app/work/evidence_map.json \
  --draft /app/work/introduction_draft.md \
  --blocks /app/work/source_blocks.json \
  --report /app/work/gate_postwrite.json

# 4. 修正报告后，直接校验规范工作文件、渲染引用并组装
python /skills/weekly-skill/scripts/pipeline.py finalize \
  --work /app/work --output /app/output
```

不再需要手工构造 `draft.json`。最终读取 `/app/output/result.json`、`introduction_related_work.md`、`references.md` 和两份报告。门控报告只证明可机器判定的事项；仍须逐句核对短引是否支持转述。

## 5. 最终产物

| 文件 | 内容 |
|-|-|
| `introduction_related_work.md` | 可入稿的四部分正文，无内部审计标记 |
| `references.md` / `references.bib` | 与正文一致的参考文献 |
| `introduction_draft.md` | 保留证据标记的审计稿 |
| `related_work_matrix.json` | 文献覆盖、分组和逐字段来源短引 |
| `gap_and_contribution_map.json` | 空白支持者、推论、适用范围和贡献链接 |
| `evidence_map.json` | 正文句级证据、来源角色和未决事项 |
| `citation_map.json` | 工作 ID—最终引用—元数据来源映射 |
| `result.json` | 合同字段、状态、来源、未决项、变更与产物 |
| `validation_report.json` / `domain_report.json` | 本地检查，不是官方分数 |

## 6. 配对增益评估

```bash
python -B scripts/benchmark.py run \
  --case-dir /data/cases/case-001 \
  --baseline-command 'agent --input "{case_dir}" --output "{output_dir}" --work "{work_dir}"' \
  --skill-command 'agent --skill /skills/weekly-skill --input "{case_dir}" --output "{output_dir}" --work "{work_dir}"' \
  --runs 3 --config @benchmark-config.json --output results/case-001
```

命令占位符为 `{case_dir}`、`{output_dir}`、`{work_dir}`、`{run_dir}`。每组运行可写 `usage.json`，记录模型请求、输入/输出 token、重试和人工修正。随后按 `references/benchmark-protocol.md` 进行独立盲评，并用 `aggregate` 在不重跑 Agent 的情况下汇总。

门控通过率只是过程指标，不能作为“写得更好”的循环证据。没有真实配对运行与盲评时，本包只声明提供评估工具，不声明已经取得质量或效率增益。

## 7. 异常与限制

- 空文献库或全部材料不可读：`blocked`，不生成正文。
- 缺本文稿件、元数据、原文或实验依据：保留可完成部分，`partial`，不补造。
- 只有一项相关工作：可记录 `single_limitation`，但不虚构共同空白或第二组。
- 未知目标期刊：默认数字引用并注明未按特定期刊样式核验。
- 非中英文：使用 `section_headings` 配置实际标题，原文短引保持原语言。
- 扫描 PDF 需要外部 OCR；DOCX 复杂文本框、公式和批注不在保证范围内。
- 数值检查不等于完整语义核验；文献代表性和写作质量需要独立评审。

## 8. 公开提交

`GITHUB_URL.txt` 第一行为本题目录，第二行为 `SKILL.md`。本地修改必须同步到该公开地址，并在未登录窗口检查。不要提交固定官方案例答案、虚构分数、凭据、二进制文件或隐藏测试材料。
