# 第 7 题 · 参考文献与引用管理

版本 1.0.0 · 题目 `product-arena-03-429cc14d`。需要 Python 3.10+，核心流程不需 `pip`、账户、密钥或联网。把本目录作为完整 Skill 加载；入口为 `SKILL.md`，脚本通过相对同目录的导入工作。可按下面的源码方式复跑。

```sh
python -B scripts/citations.py prepare --plan examples/plan.json --to work/prepared.json
python -B scripts/citations.py apply --plan examples/plan.json --case examples/case.json --out work/example-output
python -B scripts/citations.py check --out work/example-output --case examples/case.json
```

这里的 `examples` 是专门构造、带虚构书目信息的最小演示，不是三份官方案例，也不能用其材料支持真实论文。**示意输出**：原文 `At 20 °C the release rate fell [7].` 在核对实验条件、同文献不同导出后成为 `At 20 °C the release rate fell [1].`；同一论文在附录再次出现仍为 `[1]`。编辑另外一个有据可循的句子后，新文献是 `[2]`。演示没有真正的外部登记记录，因此预期 `case_status: partial`；`check` 验证的是实际制品内部一致性。

实际使用先读任务与稿件，按 [字段契约](references/plan.md) 做运行计划，准备后查看原始定位和候选引用，再逐句读支持材料。核心输出是 `manuscript.md`（可继续编辑）、`references.csl.json`（顺序编码制时按首次引用排列）、`citation-audit.json`（原始库快照、合并依据、来源曲线与未用条目、定位与逐条操作）、`changes.diff`（原稿到修改稿）和 Harbor `result.json`。选择精确 CSL 时还提供保留 cite key 的 `manuscript-keyed.md`。参考文献条目只从真正用到的 work ID 生成，不用的库记录仍在审计中。

判重脚本只识别同 DOI 且无明显冲突，或同标准化标题、第一作者、年份、类型且无书刊名冲突；不凭同一作者、关键词或相似度并库。显式同一工作/出版版本合并另记准确凭据、来源与旧条目；不会把预印本的页码或结果复制到出版版。证据文件用行号与 SHA-256 锁定版本，程序复核引文字符与引用位置，Agent 负责科学语义判断。DOI 能找到只代表可发现；联合标题与作者或年份才允许填缺，原始冲突保持可见。

来源核验可使用同步登记快照，也可在许可时运行 `python -B scripts/lookup_doi.py --out work/registry.json DOI...`，最多传送 20 个 DOI，不上传稿件。联网错误、错配和缺失与“无法核对支持”分别报告。旧编号未检查时以 cite key 先出安全草稿；损坏或不可读的库记录、缺源、未知字段和无法渲染都要明确给出边界。见 [格式与依赖](references/formats.md)。

参考思路与实现差异：从 [K-Dense Citation Management](https://github.com/K-Dense-AI/claude-scientific-writer/blob/main/.claude/skills/citation-management/SKILL.md) 借鉴登记元数据核验和文献库清洗；从 [EricssonResearch Bibliography Management](https://github.com/EricssonResearch/academic-writing-review/blob/main/skills/bibliography-management/SKILL.md) 借鉴引用与文献表双向一致性及标识符身份交叉核对；从 [CiteCheck](https://github.com/color4-alt/CiteCheck) 借鉴格式、可检索性与语义相关分开判定。这里增加原稿精确锚点、源段落锁定、当前稿件的确定性编号重排、逐字段来源和变更记录。上述仓库不参与运行，未复制上游代码，也不存在以这些项目或合成示例自称已获得白板增益的结果。

打包说明：演示库以 `library-ris.txt` 保存原始 RIS 纯文本，并在计划中显式声明 `format: ris`；真实输入仍可直接使用 `.ris`。提交只选择本题 Skill 根目录，转出的文献库与测试产物另存工作区。
