# GitHub 公开 Skill 借鉴记录

| 项目 | 可借鉴之处 | 当前实现中的落点 |
|---|---|---|
| [Nullius Literature Graph Builder](https://github.com/fkguo/nullius/blob/main/skills/literature-graph-builder/SKILL.md) | 先对齐文献身份与来源，再组织关系及图谱结构；图谱条目保留通往证据的路径。 | `corpus.py` 以来源注册表区分两份论文，按来源与段落 ID 重新定位；独立论文和汇总索引重复出现只引用一次。 |
| [K-Dense PrimeKG](https://github.com/K-Dense-AI/scientific-agent-skills/blob/main/skills/primekg/SKILL.md) | 命名空间、同名歧义和方向要参与查询验证，不能将启发式路径当作事实证明。 | `source_id::对象` 唯一定位；同名跨论文保留各自节点，路径只走可重放的肯定关系，并区分正向和反向遍历。 |
| [Wskillw Research Reports](https://github.com/stohox/wskillw/blob/main/skills/research-reports/SKILL.md) | 来源登记和可核验短摘分开，保留引文范围、材料变动和相互冲突。 | 节点、关系、数值和别名均保存原始定位与文件摘要；比对整条引文，拒绝尾部篡改；反向比较保留两篇各自条件。 |

只参考工作流与拆分方法，不复制代码、不调用上游运行时、不从联网知识库补入比赛材料。当前规则优先保证可回放与来源隔离，需要 Agent 从实际文献核对更复杂的指代、因果关系与跨篇对齐。
