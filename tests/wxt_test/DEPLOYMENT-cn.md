# 通过 SCOW 部署和验收 EP_MCP

服务器在 Docker 中运行 Streamable HTTP。SCOW 的 VS Code 端口代理把服务器回环端口转发为 HTTPS 地址。客户端使用 [远程测试脚本](run_http_first_five.py) 查询真实 WXT 候选体，无需在本地启动服务或使用 stdio。

| 操作位置 | 工作 |
| --- | --- |
| SCOW 的 VS Code 终端 | 准备真实导出，运行 [启动脚本](start_ep_mcp.sh)，转发端口 |
| 已登录 SCOW 的浏览器 | 核对 HTTPS 地址，获取个人会话 Cookie |
| 本地 WSL 或 Linux 终端 | 运行前五个候选体的远程测试，审阅科学报告 |

以下 Bash 命令均从项目根目录执行。

## 1. 在服务器准备数据和令牌

确认所在节点允许 Docker 作业，且 VS Code 可访问 Docker 宿主机的回环端口。服务器需要能拉取构建依赖并访问天文档案。只有在获准向相关档案服务发送坐标、源名等查询信息后，才运行实时查询。

将当前项目版本同步到服务器，包括根目录的 Dockerfile、.dockerignore、pyproject.toml、uv.lock、README.md 以及 src/ep_mcp 和 xray_archive/ep_survey_contract。通过获准的私有通道将真实导出放入 tests/wxt_test/candidates.json。该文件由 Git 忽略，镜像构建也不包含它。**服务能读取挂载文件中的全部候选体**，前五条仅是本次客户端的测试范围。

```bash
bash tests/wxt_test/start_ep_mcp.sh --check
```

预检会检查 Docker、curl、Python 3、数据来源标记及前五个 ID，并打印 SHA-256。它不构建镜像，也不启动容器。在本地执行以下命令，确认摘要与服务器一致。

```bash
sha256sum tests/wxt_test/candidates.json
```

用密码管理器生成并保存一个随机的 64 位字母数字令牌。服务端和客户端使用同一个令牌。不要把令牌写入仓库、命令历史、作业日志或聊天。脚本也接受由作业系统注入的 EP_HTTP_ACCESS_TOKEN，支持 32–256 个字母、数字、下划线和短横线。仅在可信 Docker 环境中运行，有 Docker 管理权限的用户可以读取容器环境。

## 2. 在服务器一键构建和启动

```bash
bash tests/wxt_test/start_ep_mcp.sh
```

按提示输入令牌，输入时不回显。脚本会构建镜像、验证容器用户能读取文件、启动服务，并等待未认证请求返回 HTTP 401。此时仅确认鉴权入口可达。

| 配置 | 默认值及含义 |
| --- | --- |
| 镜像和容器 | `ep-mcp:wxt-test` 和 `ep-mcp-wxt` |
| 端口 | Linux Docker 使用 host 网络，仅监听宿主机 `127.0.0.1:8765`。需平台允许容器共享主机网络，仅适用于受信任主机和 SCOW HTTPS 入口 |
| 数据文件 | 只读挂载到 `/data/candidates.json` |
| EP 数据 | `--http-allow-real-offline-export --ep-mode offline --ep-observation-mode offline` 使用真实导出，无需 TDIC 凭据 |
| 外部档案 | `--archive-mode live --archive-timeout 60 --archive-concurrency 8`，档案缓存设为 0 秒 |
| 代理来源 | `https://science.china-vo.org`，仅适用于该站点 |

不要省略启动参数直接运行镜像，当前 Dockerfile 默认使用个人 HTTPS 授权，EP 为 offline，档案为 live。脚本不会覆盖同名容器。若要保留旧实例，可同时指定新的容器名和宿主机端口。

```bash
EP_CONTAINER_NAME=ep-mcp-wxt-2 EP_HOST_PORT=8766 bash tests/wxt_test/start_ep_mcp.sh
```

以下示例使用默认名称和端口。启动失败时先检查状态。

```bash
docker ps -a --filter name=ep-mcp-wxt
docker logs --tail 100 ep-mcp-wxt
docker port ep-mcp-wxt
curl --noproxy '*' -s -o /dev/null -w 'HTTP %{http_code}\n' http://127.0.0.1:8765/mcp
```

## 3. 从 SCOW 获取远程地址

1. 在当前 SCOW 作业的 VS Code 底部打开 **端口 / PORTS**，选择 **转发端口 / Forward a Port**，输入宿主机端口（默认 8765）。
2. 复制实际的 HTTPS 转发地址。保留节点名和两层代理路径，去掉末尾斜杠后追加一次 `/mcp`。地址结构可参照[项目的 SCOW 连接示例](../../examples/Connect-EP-MCP.ps1)。
3. 在已登录的浏览器中打开开发者工具的 **Network**，访问完整 MCP 地址。选择该站点的 `mcp` 请求，在 **Request Headers** 中复制 Cookie 的完整值，去掉字段名。此时尚未携带 MCP 令牌，可能返回 401。

地址结构如下，尖括号中的内容以当前作业为准。

```text
https://science.china-vo.org/sp/portal/api/proxy/cluster_admin01/relative/<节点名>/<VSCode端口>/proxy/8765/mcp
```

**发送 Cookie 前核对域名和路径。** Python 客户端接受自定义 HTTPS 地址，不会替你验证 SCOW 域名。不要把个人 Cookie 交给其他用户或第三方智能体。URL 依赖作业及登录会话，作业重启后重新确认。长期共享需要独立的访问授权方案。

## 4. 在本地 WSL 运行端到端测试

确认本地有 uv、同版本脚本和相同的真实导出。以下命令在子 Shell 中运行，退出时清除该子 Shell 内的凭据。按提示粘贴地址、令牌和 Cookie。

```bash
uv sync --frozen
RUN_DIR="tests/wxt_test/runs/remote-$(date +%Y%m%d-%H%M%S)"
(
  read -rp 'SCOW MCP HTTPS URL: ' EP_MCP_URL
  [[ "$EP_MCP_URL" =~ ^https://science\.china-vo\.org/sp/portal/api/proxy/cluster_admin01/relative/[A-Za-z0-9-]+/[0-9]+/proxy/[0-9]+/mcp$ ]] || {
    echo '地址与当前 SCOW 路径不符，停止发送凭据'
    exit 1
  }
  read -rsp 'MCP Token: ' EP_HTTP_ACCESS_TOKEN
  echo
  read -rsp 'SCOW Cookie: ' EP_SCOW_COOKIE
  echo
  export EP_MCP_URL EP_HTTP_ACCESS_TOKEN EP_SCOW_COOKIE
  uv run --frozen python tests/wxt_test/run_http_first_five.py \
    --scow --export tests/wxt_test/candidates.json --output "$RUN_DIR"
)
rc=$?
echo "退出码 $rc，报告目录 $RUN_DIR"
```

每次运行使用新的输出目录。脚本按文件顺序取前五条记录，仅向 MCP 发送候选体 ID。请根据预检输出核对实际 ID。每个候选体依次执行以下检查。

1. `get_ep_candidate` 核对 ID、观测号、关联 ID、坐标、通量与来源。若失败，跳过该候选体后续步骤。
2. `validate_ep_measurements` 读取测量报告，检查校验结论。当前服务允许返回 partial，需审阅 findings 中的未核实项。
3. `vet_ep_candidate` 读取科学档案，对照评估摘要和对应体数量，检查 SIMBAD、NED、GCN、ROSAT、eROSITA 与 HiLIGT 查询情况。若摘要提供 SHA-256，脚本会校验详细报告。

| 退出码 | 处理 |
| --- | --- |
| 0 | 自动检查通过，继续审阅科学证据 |
| 1 | 检查会话、工具调用、候选体一致性或报告完整性 |
| 2 | 已运行的科学检查存在证据缺口。若尚未进入测试，先检查命令行参数和凭据提示 |

## 5. 审阅报告

```bash
python3 - "$RUN_DIR" <<'PY'
import json
import sys
from pathlib import Path

with (Path(sys.argv[1]) / "results.jsonl").open(encoding="utf-8") as report:
    for line in report:
        row = json.loads(line)
        print(row["id"], row["tool"], row["check"], row.get("error", ""), row.get("gaps", []))
        for query in row.get("provider_outcomes", []):
            outcome = query["outcome"]
            print("  ", outcome["provider"], outcome["status"], outcome.get("coverage"),
                  query["returned_count"], "complete", query["query_complete"])
PY
```

结合每个 ID 的 `*-validate_ep_measurements.json` 和 `*-vet_ep_candidate.json` 复核来源、能段、误差、时间、候选对应体、历史通量约束、假设和局限。区分空结果、未探测、无覆盖和服务不可用。不要仅凭目录缺失认定新源，也不要仅凭软 X 射线通量判断 AGN。固定调用顺序的测试无法评价智能体自主选择工具的能力。私有报告保留在 runs/ 下，不提交到 Git。

## 6. 排障与结束作业

| 现象 | 检查 |
| --- | --- |
| 挂载失败或权限不足 | 确认数据位于 Docker 宿主机，并为实际容器用户（镜像默认 UID 10001）授予最小只读权限，避免向所有人开放文件 |
| 401 或登录页面 | 更新 SCOW Cookie，确认客户端与容器使用相同令牌 |
| 403 或 421 | 检查 SCOW 权限和代理传递的 Host、Origin |
| 404 或 502 | 核对作业、节点、转发端口、容器状态和末尾的 /mcp |
| 504 或多档案不可用 | 检查代理超时、节点 DNS 和外网访问权限 |
| 候选体不一致 | 比对两端导出文件摘要。替换导出文件后重新创建容器 |

停止测试时关闭端口转发。确认容器属于本次作业后，可执行以下命令停止并移除该实例。需要更新镜像或轮换令牌时，再运行第 2 节的启动命令。

```bash
docker stop ep-mcp-wxt
docker rm ep-mcp-wxt
```
