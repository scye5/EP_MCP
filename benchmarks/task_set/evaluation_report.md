# EP MCP task set evaluation report

- task set: `ep-mcp-taskset-v1` version `1.0` (synthetic=True)
- evaluated at: 2026-12-24T11:48:29.698623+00:00
- mode: `fixture` / `fixture`

## Metrics

| metric | value | passed/total | target | status | definition |
| --- | --- | --- | --- | --- | --- |
| tool_call_success_rate | 100.00% | 27/27 | 95% | PASS | 步骤级：返回状态符合期望，且错误标志与期望一致（含预期的 invalid_input 分支）。 |
| data_correctness | 100.00% | 85/85 | 95% | PASS | 关键字段一致率：所有步骤内检查项通过比例（含合成标记与 provenance 字段存在性）。 |
| parameter_extraction_rate | 100.00% | 27/27 | - | - | 参数经工具 inputSchema（JSON Schema 2020-12）校验后与期望有效性一致的比例；离线环境中参数由任务条目给定，属可验证代理。 |
| end_to_end_success_rate | 100.00% | 24/24 | - | - | 任务级：一条任务的全部步骤均通过状态、参数与字段检查。 |

## Groups

| group | tasks passed | call success | data correctness | parameter proxy | end-to-end |
| --- | --- | --- | --- | --- | --- |
| core | 9/9 | 100.00% | 100.00% | 100.00% | 100.00% |
| demo_b | 6/6 | 100.00% | 100.00% | 100.00% | 100.00% |
| demo_c | 9/9 | 100.00% | 100.00% | 100.00% | 100.00% |

## Tasks

| id | group | passed | tools | failed checks |
| --- | --- | --- | --- | --- |
| CORE-01 | core | yes | list_ep_candidates | - |
| CORE-02 | core | yes | get_ep_candidate | - |
| CORE-03 | core | yes | validate_ep_measurements | - |
| CORE-04 | core | yes | search_catalog_counterparts | - |
| CORE-05 | core | yes | search_xray_counterparts | - |
| CORE-06 | core | yes | get_historical_xray_constraints | - |
| CORE-07 | core | yes | search_gcn_context | - |
| CORE-08 | core | yes | check_ep_coverage | - |
| CORE-09 | core | yes | get_data_product_reference | - |
| DEMO-B-01 | demo_b | yes | list_ep_candidates, get_ep_candidate | - |
| DEMO-B-02 | demo_b | yes | search_catalog_counterparts, search_xray_counterparts | - |
| DEMO-B-03 | demo_b | yes | get_historical_xray_constraints | - |
| DEMO-B-04 | demo_b | yes | search_gcn_context | - |
| DEMO-B-05 | demo_b | yes | search_fxt_observations, check_ep_coverage | - |
| DEMO-B-06 | demo_b | yes | get_ep_observation | - |
| DEMO-C-01 | demo_c | yes | screen_ep_candidates | - |
| DEMO-C-02 | demo_c | yes | screen_ep_candidates | - |
| DEMO-C-03 | demo_c | yes | screen_ep_candidates | - |
| DEMO-C-04 | demo_c | yes | screen_ep_candidates | - |
| DEMO-C-05 | demo_c | yes | screen_ep_candidates | - |
| DEMO-C-06 | demo_c | yes | screen_ep_candidates | - |
| DEMO-C-07 | demo_c | yes | screen_ep_candidates | - |
| DEMO-C-08 | demo_c | yes | screen_ep_candidates | - |
| DEMO-C-09 | demo_c | yes | screen_ep_candidates | - |

## Notes

- 所有任务在本地 fixture 模式下执行，不代表真实 EP 数据或在线服务状态。
- 参数抽取在当前离线评测中以输入 Schema 校验作为代理；接入 Agent 后可将模型生成的参数直接送入同一检查。
- tool_call_success_rate 与 data_correctness 的 0.95 阈值取自申请书摘要；另两项当前只记录结果。
