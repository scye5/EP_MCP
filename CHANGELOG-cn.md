# 变更日志

英文版（权威版本）：[CHANGELOG.md](CHANGELOG.md)。

每条末尾标注「日期 · Git 作者 · 引入提交」，格式为 `（YYYY-MM-DD · author · commit）`；
作者使用 Git 提交作者名，可与 `git log` 直接对应。

## 未发布（Unreleased）

## 未发布（Unreleased）

**修复**

- 回复超过 24 KB 内联上限时，状态改为 `partial`，并在警告里给出资源 URI。此前数据
  其实一直能通过资源取到，但状态仍是 `ok`、`result` 为 `null`，只读 `result.items`
  的调用方会误以为"没有匹配结果"。（2026-12-08 · dengxiangwen · 待提交）
- `list_ep_candidates` 的默认页大小由 10 改为 5，并在描述里说明大页可能超过内联上限。
  真实窗口动辄上千条候选体，50 条一页必然退化成资源。（2026-12-08 · dengxiangwen · 待提交）

- 由坐标算出的标识（`request_id`、`dossier_sha256`）改为先保留 12 位有效数字再计算。
  此前直接对原始浮点做哈希，同一查询在 macOS 与 Linux 上即使数值前 15 位一致，
  算出的标识也完全不同。12 位足以抹平机器噪声，同时远比任何 EP 物理量精细。
  （2026-12-08 · dengxiangwen · 待提交）

## v0.1.0-beta.2（2026-12-08）

**修复**

- 回放与基准比较现在容忍 `libm`、BLAS 与 `scipy.integrate.quad` 在不同平台上的浮点差异：
  回放几何按 1 微角秒比较，残差类诊断量按 0.1% + 1 微角秒比较，角度字段按 10 纳角秒比较，
  其余数值按 1e-9 相对误差比较。此前的做法是对冻结产物做逐字节相等比较，导致同一份代码
  在 macOS arm64 上失败、在 Linux x86-64 上通过。
  （2026-12-07 · dengxiangwen · 37448da）
- 示例档案比对改为先掩掉派生摘要再比较。`request_id` 与 `dossier_sha256` 都是对原始浮点
  几何做哈希，因此 macOS 与 Linux 之间 1 个 ulp 的差异就会让摘要完全不同，即使数值本身一致。
  结构仍逐字段比对。
  （2026-12-07 · dengxiangwen · 68e6e26）
- 用当前输出重新生成 `docs/examples/sim-001-dossier.json`。旧示例早于 2026-12-06 的参考系
  变更，且缺少新增的 `ta_records_url` 字段。
  （2026-12-07 · dengxiangwen · 37448da）

**变更**

- 工具描述改为说明「何时使用、需要什么、返回什么、不可用于什么」。`vet_ep_candidate` 明确
  记录它已内置候选体检索、星表搜索、GCN 上下文、历史约束以及恒星耀发/AGN 评估，调用方
  不必再用原子工具重新拼同一条链路。
  （2026-12-07 · dengxiangwen · f9f7d71）
- 当调用方只给出显式位置、没有给出定位误差时，现在会被告知：自行选择一个保守半径，并在
  `rationale` 中说明理由。此前的「attributed radius」措辞会让 agent 停下来反问。
  （2026-12-07 · dengxiangwen · 4a5d915）
- `.env.example` 现在记录代码实际读取的每一个环境变量，包括
  `EP_TDIC_TOKEN_EXPIRES_AT`、`EP_ARCHIVE_MODE` 与 `EP_LIVE_TIMEOUT`，以及各类 opt-in
  测试开关。空间过滤依然只能通过命令行传入，并在文件中写明。
  （2026-12-07 · dengxiangwen · f9f7d71）
- 启动契约测试现在允许 `.env.example` 含注释与空行，不再要求该文件必须是纯键值行。
  （2026-12-07 · dengxiangwen · f9f7d71）
- 包元数据现在报告 `0.1.0b2`，与 `v0.1.0b2` 标签一致。此前 `pyproject.toml` 里仍是 beta.1，
  导致 `serverInfo.version` 与已发布的标签对不上。
  （2026-12-08 · dengxiangwen · 16bb9b8）
- 长期分支改名为 `release/0.1`。用具体版本号命名分支，版本一推进名字就过期。
  （2026-12-08 · dengxiangwen · 16bb9b8）

**新增**

- CI 工作流：在 Linux 与 macOS 上使用锁定环境运行 ruff、mypy 与 pytest。之所以包含 macOS，
  是因为本次修复的浮点问题在 Linux 上通过、在 macOS 上失败，只跑 Linux 的流水线抓不到。
  （2026-12-07 · dengxiangwen · 8ad0eae）
- CI 在失败时把出错的用例号输出为注解（annotation），因为公开仓库的作业日志需要登录才能查看，
  而注解无需登录即可阅读。
  （2026-12-07 · dengxiangwen · 22c07fe）
- `scripts/regenerate_sim001_example.py`，以及根目录 `conftest.py`，让测试可以导入
  `benchmarks` 包中的辅助函数。
  （2026-12-07 · dengxiangwen · 37448da）
- 在 `docs/testing/` 下新增第一阶段测试计划与记录/缺陷模板，使验收可以由作者之外的人执行并
  留下记录。
  （2026-12-07 · dengxiangwen · 307dbf2）

## v0.1.0-beta.1（2026-12-06）

- 引入只读的 stdio MCP 服务，用于已处理的爱因斯坦探针（EP）候选体研判，提供无需凭据的合成
  示例与本地导出模式。
  （2026-12-06 · scye5 · 2e7091b）
- 汇总星表、历史 X 射线与 GCN 证据，并保留每个 provider 的独立结论；同时给出对应体、恒星耀发
  与 AGN 的临时性评估。
  （2026-12-06 · scye5 · 2e7091b）
- 提供机器可读的 EP 测量验证报告，覆盖科学元数据、可视化产品引用、TA 审核 schema、跨产品
  一致性与可选的可访问状态。
  （2026-12-06 · scye5 · 2e7091b）
- 将可选的实时 TDIC 候选体元数据与无需凭据的流程隔离。
  （2026-12-06 · scye5 · 2e7091b）
- 把内嵌的 stdio 实例及其结果资源绑定到单条连接，检查响应是否回显 TDIC 凭据，并通过只接受
  identity 编码来约束归档响应体的处理量。
  （2026-12-06 · scye5 · 2e7091b）
- 新增面向研究者的安装指南与工具指南、不可编辑安装的冒烟测试，以及公开 beta 版本审计报告。
  （2026-12-06 · scye5 · 2e7091b）
- 候选体搜索现在按项目约定的赤道 J2000（归档变换中为 FK5 J2000）解释存储的 EP 坐标；
  显式输入的位置仍保留其给定参考系。这样点查询的回放不再依赖搜索策略的参考系。
  （2026-12-06 · scye5 · 0bb02e6）
