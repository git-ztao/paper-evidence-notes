# 章节与逐行证据计划（1.1）

先依据实际目标把正文写成 UTF-8 Markdown。正文应可并入稿件，保持指定语言；把需要作者确认的缺口和追问留在 JSON，必要时在稿中用可删的编辑注释标出。科学叙述由 Agent 完成，工具执行定位、来源哈希回读与有限的保真检查。默认不运行实验命令或安装环境。

用一个句子/主张单元对应一个实际 Markdown 行。说明数值属于哪一个参数、实验阶段、比较组或版本。在同一条行中采用多个证据时，分别标明主要事实、条件或对照。审查比较时核对同一评价口径、划分、指标及公平性；只支持描述性差异时，不写显著、因果或泛化。对配置默认值和实际运行值冲突，保留两个出处并追问；没有确认时标 partial。

`evidence-plan.json` 最小格式片段（合成示例，不是正式案例结果）：

```json
{
  "claims":[
    {"line":3,"text":"训练采用随机种子 11。","field":"setup","phase":"train","review":"aligned",
     "rationale":"所选运行日志直接记录训练阶段及随机种子，未引用验证配置。",
     "evidence":[{"source":"logs/run A.log","line":2,"quote":"训练：随机种子 11","role":"support"}]}
  ],
  "coverage":{
    "procedure":{"state":"missing","reason":"运行日志未给出预处理步骤；需提交数据说明。"},
    "setup":{"state":"covered"},
    "parameters":{"state":"missing","reason":"未看到参数配置文件。"},
    "dataset":{"state":"missing","reason":"运行日志只给输入目录未给数据版本。"},
    "comparison":{"state":"not_required","reason":"示例任务只要求整理设置。"},
    "reproducibility":{"state":"missing","reason":"未提供实际入口命令。"},
    "limitations":{"state":"not_required","reason":"示例任务未要求重写局限。"}
  },
  "contract_values":{}
}
```

- `line` 从 1 起计，`text` 与编辑稿对应物理行逐字相同。章节字段为 `procedure/setup/parameters/dataset/comparison/reproducibility/limitations`；阶段为 `train/validation/test/simulation/field/general`。分开定标、测试与训练或模拟，只有非阶段特定事实才标 `general`。复核完才把 `review` 写成 `aligned`，并保留理由。
- 来源相对本次输入根目录。证据使用 `line`、可选 `end_line` 或 JSON 字段的 RFC 6901 `pointer`。选定定位内 `quote` 需逐字且唯一；行范围保持最短。若原料提供校验和，也可填 `sha256`。角色：`support`、`condition`、`comparison`、`boundary`、`contradiction`。比较句需写 `comparator` 并附原文对照证据。PDF 或工作提取文本需保留可复查的原 PDF 页或原件位置及真实转换记录，不能把提取行号冒充原页。
- `coverage` 覆盖完整性按实际任务报告，`missing/conflict/not_required` 需要解释。一个研究案例可以有多个运行；代码不会替你认定哪个运行是代表结果。`contract_values` 只填写从相应制品或证据记录得到的实际字段。
- 量值按所选来源的原表示和单位匹配，故同值不同表述或换算应先保留源表示。参数角色与阶段有有限内置词表，复杂口径仍需实际匹配出处。所有关键步骤、值、命令、数据与边界都要主动做计划；没有数字的未覆盖事实并不都能机械检测。不要依赖 `review: aligned` 字面来证成科学语义。
- 若只有草稿或自动索引只输出了骨架、原件读不出、有实质缺口/冲突或必需输出未适配，结果保留真实的 partial/error。指定 DOCX、LaTeX 等时实际生成并检查，必要时附真实 PDF/PNG 预览；严格放行的 Markdown 是编辑源。

参考 [NeurIPS Paper Checklist](https://neurips.cc/public/guides/PaperChecklist) 将可复现条件附在真实方法和试验运行后。可为主张加 `run_id`；有日志内 `run=...` 或 `run_id=...` 时核对明示标识，冲突时保留两个原件并拒绝将该行标成已验证。`comparison` 证据也检查阶段；可报告 `fairness` 为 `different_budget/different_metric/different_split`，差异可描述，禁止直接写为提升。最终 `reproduction.json` 按验证通过的运行与阶段列设置、命令出处、对照与缺口，只记录命令。
