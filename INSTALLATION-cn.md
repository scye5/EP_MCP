# 连接与安装 EP MCP

## 远程使用

按[授权指南](docs/private-https.md)在客户端添加 HTTPS Streamable HTTP 服务，无需安装本地服务器。公开查询可直接连接。需要 TDIC 数据时，使用客户端 OAuth 或个人 Bearer 密钥。授权后建立新会话，调用 `get_runtime_config` 核对权限。

用 `get_ep_products` 查询公开产品，例如

```json
{"action":"inventory","query":{"target_name":"EP241101a"}}
```

从结果中选择 `manifest_queries` 条目作为 `action="manifest"` 的 `query`。保留 ObsID 和版本的前导零。[工具与资源](docs/tools_reference-cn.md)

## 本地安装

安装 [uv](https://docs.astral.sh/uv/)，在仓库根目录运行

```sh
uv sync --frozen --python 3.12
uv run --frozen ep-mcp --help
```

## 准备候选体快照

[候选体快照](docs/examples/candidates.json)包含五条真实的 WXT 已处理记录。文件以 `context` 描述来源，以 `records` 保存候选体。教程从快照中选用 HD 14784（`3181374`）演示完整流程。

同结构的原生 WXT 候选表可以用以下命令在本地转换。脚本支持 UTF-8 CSV 和 XLSX。

```sh
uv run --frozen python examples/convert_candidates.py /path/to/wxt_so.csv --output candidates.json
```

多工作表 XLSX 加 `--sheet "WXT"`，将 `WXT` 替换为实际表名。重复传入 `--candidate-id` 可选取指定记录。脚本保留原始列值和标识符，要求输出记录的 EP `id` 有效且唯一。`--origin` 和 `--release` 可补充来源与数据版本。[转换脚本](examples/convert_candidates.py)


## 连接本地 stdio 客户端

本例读取本地快照并向外部档案发送坐标、名称或时间窗。仅检查导入时将 `--archive-mode` 设为 `offline`。

在支持 stdio 的本地客户端中添加以下配置，把可执行文件和候选文件替换成绝对路径。Windows 的 JSON 路径需要转义反斜杠。换用自己的表时，把最后一个参数改成转换生成的 `candidates.json`，然后重启服务。

```json
{
  "mcpServers": {
    "ep-mcp": {
      "command": "/absolute/path/EP_MCP/.venv/bin/ep-mcp",
      "args": [
        "--ep-mode", "offline",
        "--archive-mode", "live",
        "--offline-record-path", "/absolute/path/EP_MCP/docs/examples/candidates.json"
      ]
    }
  }
}
```

## 检查示例快照

| 工具 | 参数 | 检查内容 |
| --- | --- | --- |
| `list_ep_candidates` | `{"limit":2}` | 候选体 ID 和分页信息 |
| `validate_ep_measurements` | `{"candidate_id":"3181374"}` | HD 14784 的测量、缺项和默认值 |
| `vet_ep_candidate` | `{"candidate_id":"3181374","gcn":{"name":"HD 14784","literal_name":true}}` | 对应源、历史约束、通报和证据缺口 |

### 保存并阅读完整查证档案

在仓库根目录运行以下命令。示例客户端调用 `vet_ep_candidate`，随即在同一 MCP 连接中读取 `details.uri`，将完整 JSON 保存到本地。

```sh
uv run --frozen python examples/vet_candidate.py docs/examples/candidates.json 3181374 --gcn-name "HD 14784" --archive-mode live --output data/hd14784-dossier.json
```

打开 `data/hd14784-dossier.json` 阅读证据。查看 `association` 中的候选对应体、`history` 中的 X 射线测量和覆盖、`gcn_queries` 中的通报查询，以及 `hypotheses` 和 `limitations` 中的评估与限制。脚本同时显示 MCP 状态和保存路径。状态为 `partial` 时，文件仍包含已取得的证据和未完成查询的诊断。[示例客户端](examples/vet_candidate.py)


## Docker 部署

正式部署从 GHCR 拉取经审核发布的 `ghcr.io/scye5/ep-mcp:https`。发布、摘要核对和启动步骤见[多用户 HTTPS 部署指南](docs/private-https.md)。仅在开发时需要从源码构建本地镜像。

```sh
docker build --target production -t ep-mcp:runtime-local .
```

容器默认使用个人 HTTPS 服务，须配置证书并启用个人认证，来源 IP 限制可选。Linux 下仅供本机测试时可共享主机网络，以下命令在宿主机 `127.0.0.1:8765` 提供公开档案查询。

```sh
docker run --rm --network host \
  ep-mcp:runtime-local --transport streamable-http --http-bind-host 127.0.0.1 --http-public-archives
```

监听 `0.0.0.0` 时必须提供 TLS 证书、私钥和认证配置。多用户服务禁止共享 TDIC Token。

```sh
docker run --rm -i ep-mcp:runtime-local --transport stdio --ep-mode offline
```

Altair 的 OCI 容器运行时和公网接入方式需按平台配置确认。


## 使用 MCP Inspector

安装 Node.js 和 npm 后，在仓库根目录启动 Inspector。Windows 使用 `.venv\Scripts\ep-mcp.exe`。

```sh
npx --yes @modelcontextprotocol/inspector@2.17.0 \
  "$PWD/.venv/bin/ep-mcp" --ep-mode offline --archive-mode live \
  --offline-record-path "$PWD/docs/examples/candidates.json"
```

打开 Inspector 显示的本地 URL，连接后在 Tools 中运行上面的调用，并在同一连接的 Resources 中读取档案。[MCP Inspector](https://github.com/modelcontextprotocol/inspector) · [故障排查](docs/troubleshooting-cn.md)
