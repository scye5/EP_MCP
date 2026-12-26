# 任务级测试集与四项指标

对应申请书预期成果第 3 条：一套 20—30 条任务级测试集，以及数据正确性、工具调用成功率、参数抽取和端到端任务成功率的评测结果。当前任务集为离线本地 fixture 回放，用于 MCP 服务的回归与接口评测，不代表真实 EP 数据或在线服务的准确率。

## 文件与运行

- 任务集：`benchmarks/task_set/tasks.json`（`ep-mcp-taskset-v1`，24 条任务）
- 评测脚本：`examples/evaluate_task_set.py`
- 评测报告：`benchmarks/task_set/evaluation_report.json`、`evaluation_report.md`

```bash
.venv/Scripts/python.exe examples/evaluate_task_set.py
```

脚本在内存中启动 fixture 模式的 `ep-mcp` 服务，通过真实 MCP 客户端会话逐条执行任务中的工具调用，先用每个工具的 `inputSchema` 校验参数，再比对返回状态与关键字段。任一任务失败或指标低于阈值时退出码为 1。

## 任务构成（24 条，27 个工具调用步骤，85 个字段检查）

| 分组 | 条数 | 覆盖内容 |
| --- | --- | --- |
| `core` | 9 | 候选列表、候选详情、测量校验、目录/ X 射线/历史高能对应体、GCN 上下文、FXT 覆盖、产品缺参提示 |
| `demo_b` | 6 | Demo B 信息包链路：事件信息、多波段上下文、历史高能、GCN、FXT 后随观测 + 覆盖、缺参错误处理 |
| `demo_c` | 9 | Demo C 筛选：完整排名、标签/分数过滤、CV-like、AGN 排除、耀发排除、证据不足拒判、档案地址、非法参数与未知 ID 错误分支 |

每个任务条目包含 `id`、`group`、`prompt`、`steps`；每个步骤给出 `tool`、`arguments`、`expect`（期望状态、是否预期错误、参数 Schema 是否应通过、字段检查列表）。失败时报告会列出具体字段与缺失原因。

## 四项指标定义

| 指标 | 定义 | 申请书目标 |
| --- | --- | --- |
| `tool_call_success_rate` | 步骤级：返回状态符合期望，且错误标志与期望一致（含预期的 `invalid_input` 分支） | ≥ 95%（申请书摘要“调用成功率”） |
| `data_correctness` | 所有步骤内字段检查通过的比例，含关键字段值、合成标记与 provenance 字段存在性 | ≥ 95%（对应“关键字段一致率”） |
| `parameter_extraction_rate` | 参数通过工具 `inputSchema` 校验且与期望有效性一致的比例 | 未给定数值，只记录 |
| `end_to_end_success_rate` | 一条任务的全部步骤均通过状态、参数与字段检查的比例 | 未给定数值，只记录 |

## 当前结果（2026-12-19，fixture 模式）

| 指标 | 结果 | 通过数/总数 |
| --- | --- | --- |
| `tool_call_success_rate` | 100.00% | 27/27 |
| `data_correctness` | 100.00% | 85/85 |
| `parameter_extraction_rate` | 100.00% | 27/27 |
| `end_to_end_success_rate` | 100.00% | 24/24 |

分组结果：`core` 9/9、`demo_b` 6/6、`demo_c` 9/9，三项比率均为 100%。

## 对应申请书与当前边界

- 对应预期成果第 3 条中的“20—30 条任务级测试集”和四项评测指标；数量为 24 条，落在要求区间内。
- 本评测**没有调用大模型 Agent**：`prompt` 仅作为任务说明，工具与参数由任务条目直接给出，因此 `parameter_extraction_rate` 是“参数经 Schema 校验并符合预期有效性”的代理指标，不是模型从自然语言抽取参数的真实准确率。接入 Agent 后，只需把模型输出的工具名与参数替换进同一执行链即可得到真实抽取率。
- 24 条任务全部在 `ep_mode=fixture`、`archive_mode=fixture` 下执行，依赖仓库内置的 `SIM-001` 快照、Demo C 合成数据集和合成覆盖/观测夹具；不依赖网络，也不证明真实 EP 数据上的科学准确率。
- 任务集与 Demo C 的 30 条合成筛选评测是两套东西：前者评测 MCP 工具调用与返回字段；后者评测 Demo C 科学规则在合成样本上的自洽性。两者都标注为合成数据，不能互相替代。
- `tool_call_success_rate` 与 `data_correctness` 的 95% 目标取自申请书摘要；参数抽取与端到端成功率在申请书中未给数值，报告只记录结果，不擅自设定目标。
