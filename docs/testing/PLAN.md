# Stage 1 测试计划（v0.1.0b1）

## 1. 目标与边界

**目标**：确认 `v0.1.0b1` 在**新环境**里能被安装、连接、调用，并稳定产出可复核的结果。

**不在本轮**：

- 真实 EP 授权数据的端到端验证（缺 token / 时间窗 / 获准 SO）
- 科学结论的准确性验收（缺独立评审基准，见 `benchmarks/`）
- 性能与并发压测（无部署目标）

## 2. 分层与准入

| 层 | 内容 | 准入条件 | 本轮要求 |
|---|---|---|---|
| **A1 安装** | `uv sync --frozen` → `ep-mcp --help` | 无 | 必须全过 |
| **A2 连接** | 在 DSH / Codex / 通用客户端中启动 stdio 服务 | A1 通过 | 至少 1 种客户端 |
| **A3 首次调用** | `list_ep_candidates` → `validate_ep_measurements` → `vet_ep_candidate` → 读资源 | A2 通过 | 必须全过 |
| **A4 错误处理** | 非法参数、不存在的 ID、越界 limit | A3 通过 | 必须全过 |
| **B 离线回放** | `benchmarks/*/evaluate.py` 三套 | A1 通过 | 建议执行 |
| **C 真实 EP** | `--ep-mode live` | EP 授权 | 本轮跳过 |

## 3. 用例清单

### A1 安装

| ID | 步骤 | 预期 |
|---|---|---|
| A1-1 | `git clone` 后在干净环境中执行 `uv sync --frozen --python 3.12` | 成功，生成 `.venv` |
| A1-2 | `uv run --frozen ep-mcp --help` | 打印参数说明，退出码 0 |
| A1-3 | 检查 `.venv` 中是否生成 `ep-mcp` 可执行文件 | 存在（Windows 为 `Scripts\ep-mcp.exe`） |

### A2 连接

| ID | 步骤 | 预期 |
|---|---|---|
| A2-1 | 按 `INSTALLATION.md` 在客户端配置 stdio 服务器 | 服务出现在客户端列表中 |
| A2-2 | 启动会话，查看工具列表 | 恰好 **10** 个工具，均标注只读 |
| A2-3 | 查看资源列表 | 至少 `ep://capabilities` |

### A3 首次调用

| ID | 步骤 | 预期 |
|---|---|---|
| A3-1 | `list_ep_candidates {"limit":2}` | 返回两条候选与 cursor；`synthetic: true` |
| A3-2 | `validate_ep_measurements {"candidate_id":"SIM-001"}` | 返回摘要 + `details.uri`；`report_sha256` 存在 |
| A3-3 | 用上一步的 URI 执行 `resources/read` | 拿到完整报告 JSON |
| A3-4 | `vet_ep_candidate {"candidate_id":"SIM-001"}` | 有 triage、计数、`dossier_sha256` |
| A3-5 | 连续两次 A3-4，比较 `dossier_sha256` | **完全相同** |

### A4 错误处理

| ID | 步骤 | 预期 |
|---|---|---|
| A4-1 | `list_ep_candidates {"limit":999}` | `isError: true`，`status: invalid_input` |
| A4-2 | `get_ep_candidate {"candidate_id":"NOT-EXIST"}` | 明确「不存在」，不编造记录 |
| A4-3 | `search_catalog_counterparts {"position":{...}}`（不给 radius） | 被拒，提示需要 `search.radius_override_arcsec` |

### B 离线回放

| ID | 步骤 | 预期 |
|---|---|---|
| B1 | `uv run python benchmarks/counterparts/evaluate.py` | 与 `results.json` 一致 |
| B2 | 同上（historical_xray / physical_hypotheses） | 一致 |

## 4. 退出条件

- A1–A4 全部通过；
- 缺陷清单中的**阻塞级**问题全部关闭或明确降级；
- 每条结论都记录了提交哈希与环境信息；
- 未解决问题写入 `docs/limitations.md`，不只留在聊天记录里。

## 5. 记录方式

每位测试者复制 `RECORD_TEMPLATE.md`，存到仓库外的测试工作区；缺陷用 `BUG_TEMPLATE.md`。
