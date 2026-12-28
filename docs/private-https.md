# 多用户 HTTPS 与临时 TDIC 授权

适用于受信任的服务器运营方和使用个人授权的科研用户。云端进程可以读取上传的 TDIC Token 及其授权的数据，管理员也有这种能力。运营方控制网页脚本，请仅在可信部署输入凭据。上线前应人工复核证书、授权页面、数据访问许可和出站档案查询政策。

## 推荐方式 · 浏览器自助授权

无需安装 EP MCP、提交摘要或单独申请 MCP 账号。浏览器和 MCP 客户端都要能访问同一 HTTPS 服务。客户端须能配置 Bearer Token 或自定义请求头。当前流程不支持只接受 OAuth 自动发现的客户端。

1. 确认管理员已部署 HTTPS 服务后，用浏览器打开 `https://159.226.170.75:30765/authorize`，核对地址和证书。输入 TDIC 登录邮箱和 API 密码，点击「登录并获取 MCP 密钥」。已有 Token 时可展开「已有 TDIC Token？直接授权」。不要将任何凭据发给聊天助手。
2. 浏览器仅向 `https://ep.bao.ac.cn/ep/api/get_tokenp` 发送邮箱和 API 密码，禁止携带 Cookie 和跟随重定向。取得 Token 后只将 Token 提交到同源授权接口。服务器通过 EP 的 `check_auth` 核验身份和 WXT 或 FXT 权限。页面显示远程 `/mcp` 地址及新生成的短期密钥。只将此密钥放入客户端秘密存储，配置 Bearer 认证或 `X-EP-MCP-Access-Token`，二选一。
3. 每次签发均创建独立绑定，最长一小时。到期后重新授权并更新客户端密钥。关闭页面不等于解绑。点击「立即解除本次授权」，或重新打开页面，在「解除已有授权」中输入已签发的 MCP 密钥。无法找回丢失的密钥。

若浏览器无法直连 EP 或官方跨域政策变化，请使用已有 Token。页面不会将密码转交云端代登录。部署时不要注入第三方脚本或表单采集工具。服务端只保留 MCP 密钥摘要和临时 TDIC 凭据。每分钟每个直接来源 IP 最多尝试签发 10 次，每个进程最多 60 次。多人共享出口时请注意限额。密钥泄露时立即解绑，无法解绑时由运营方停止服务并重启清空所有绑定。

## 可选方式 · 管理员名单

仅有额外审批要求的部署使用这一模式。将下方的 `--http-self-service` 替换为 `--http-user-keys /run/ep/users.sha256`，只读挂载名单。两种方式互斥。名单每行一个不同的 64 位小写十六进制摘要，最多 128 个。变更后重启。

1. 在密码管理器中独立生成并保存个人 MCP 密钥，推荐 64 位随机字母数字。严禁使用邮箱密码、TDIC Token、他人提供的共享密钥或可猜测的字符串。
2. 运行 `ep-mcp cloud-key-digest`，在隐藏提示中输入个人 MCP 密钥。经身份核实的渠道将输出的 SHA-256 摘要交给管理员。每位用户独享一个密钥和一个绑定。相同密钥代表相同权限。
3. 管理员配置服务后，在本机终端运行 `ep-mcp login`，完成 TDIC 登录。再运行 `ep-mcp cloud-bind`，输入个人 MCP 密钥、经核实的 HTTPS 来源（如 `https://mcp.example.org:30765`），确认上传。源码安装时在命令前加 `uv run`。本机已有有效 TDIC 登录时可直接绑定。此流程需要本地命令行工具，无需常驻本地 MCP 服务器。
4. MCP 客户端连接同一来源的 `/mcp`。使用客户端的秘密存储注入 `Authorization: Bearer <个人 MCP 密钥>` 或 `X-EP-MCP-Access-Token`，只选一种。所有请求均需认证。不要把凭据写入 URL、聊天、工具参数或共享配置。
5. 用完后运行 `ep-mcp cloud-unbind`，按提示解除云端绑定。需要清除本地副本时另行运行 `ep-mcp logout`。这两个操作都不会撤销 EP 上游 Token，也不会收回已经交付的数据。

## 通用 MCP 连接参数

EP MCP 独立部署。任何支持 Streamable HTTP 和下列任一认证请求头的客户端均可按自身配置格式连接。确认 HTTPS 证书有效，在客户端的密钥存储中保存授权页签发的个人临时 MCP 密钥。

| 参数 | 值 |
| --- | --- |
| 传输方式 | Streamable HTTP |
| 服务地址 | `https://159.226.170.75:30765/mcp` |
| 授权页面 | `https://159.226.170.75:30765/authorize` |
| 认证方式（二选一） | `Authorization: Bearer <个人临时 MCP 密钥>` 或 `X-EP-MCP-Access-Token: <个人临时 MCP 密钥>` |

不要向客户端提供 TDIC Token。客户端自行配置超时和重试策略。

客户端从 URL 自动生成 `Host: 159.226.170.75:30765`。只允许裸 IP 不会匹配此非标准端口。若提示 Invalid Host header，先核对运行中容器的镜像及实际环境。以下命令只显示镜像标识和白名单设置，避免打印凭据。

```sh
docker inspect ep-mcp-private --format '{{.Image}}'
docker inspect ep-mcp-private --format '{{.Config.Image}}'
docker inspect ep-mcp-private --format '{{range .Config.Env}}{{println .}}{{end}}' | grep '^EP_HTTP_TRUSTED_PROXY_ORIGINS='
```

镜像默认包含 `https://159.226.170.75:30765` 和 `https://159.226.170.75`。部署环境中同名变量会覆盖镜像默认值。若使用了任一 `--http-trusted-proxy-origin`，命令行列表会替代整个环境变量列表，请显式加入 `--http-trusted-proxy-origin https://159.226.170.75:30765`。更换镜像或启动参数后需重建容器。连接超时发生在收到 HTTP 响应前，先核对网络、端口映射和 TLS 监听。

## 会话模式与缓存

默认候选体模式为 `offline`，外部档案为 `live`。个人授权实例不加载共享候选体文件，因此初始会话没有本地快照，可直接按坐标查询公共档案。TDIC 登录本身不会自动查询私有候选体。档案联网时仅提交已获准向第三方披露的坐标、时间和名称。

| MCP 工具 | 可以对智能体说的话 |
| --- | --- |
| `get_runtime_config` | 查看本会话默认值、当前模式、快照和已核验的 TDIC 权限。 |
| `set_runtime_config` | 把当前会话的 EP 切换为实时查询，保持档案模式不变。 |
| `reset_runtime_config` | 恢复管理员的默认模式。 |

支持 `ep_mode` 和 `archive_mode` 分别选择 `offline` 或 `live`。切换到 WXT 实时快照要求已核验的 WXT 权限。可由管理员预设 `EP_LIVE_START_TIME` 和 `EP_LIVE_END_TIME`，否则切换时提供 `window`，包含带时区的 `start` 与 `end`，精确到秒，跨度不超过三天。保留的快照沿用原窗口。切换前先询问用户是否清理当前缓存。没有选择时工具返回 `confirmation_required` 且保持原模式。确认后按用户选择重试，`clear_cache=true` 清除离开的模式及结果，`false` 在本会话隔离保留。切回有权限的原模式才可重新读取。断开会话后需重建状态。

科学响应的 `configured_ep_mode` 表示会话设置，`ep_mode` 表示实际路由，`archive_mode` 表示档案模式。`data_sources`、`provider_outcomes` 和原始 provenance 记录来源与状态。没有可用快照时返回 unavailable，不能当作未探测。

## 管理员部署

先停止旧的公网 HTTP 监听并关闭转发，在网络边界为本服务仅开放 TLS 端口。不要把明文端口作为重定向入口。应用直接终止 TLS，不信任转发标头。若要限制来源且平台做了源地址转换，请在保留原地址的入口执行限制。不要将网关地址当成最终用户身份。限制连接速率并关闭请求头、正文、调试和崩溃转储采集。证书与来源须匹配，包括采用 IP 地址时的 IP SAN。

### 发布者准备生产镜像

约定生产标签为 `ghcr.io/scye5/ep-mcp:https`。由发布者在人工审核通过后，从仓库根目录使用已获 GHCR 写权限的 Docker 账号执行。将输出中的镜像摘要随发布说明交给管理员。首次发布完成前无法拉取此标签，禁止用 `latest` 或 `http-test` 代替。

```sh
docker buildx build --platform linux/amd64 --target production \
  -t ghcr.io/scye5/ep-mcp:https --push .
docker buildx imagetools inspect ghcr.io/scye5/ep-mcp:https
```

### 管理员拉取并启动

私有包需先使用具有读取权限的账号登录 GHCR。在仓库外准备 `/srv/ep-mcp/tls`，仅放入受信任证书链 `fullchain.pem` 和对应私钥 `privkey.pem`。文件必须可由容器 UID 10001 读取并限制其他账号访问。不要注入 `EP_TDIC_TOKEN` 或共享 `EP_HTTP_ACCESS_TOKEN`，也不要挂载候选体文件。使用域名时须同步更新证书、`EP_HTTP_TRUSTED_PROXY_ORIGINS` 和客户端地址。

HTTPS 默认允许任意来源 IP 访问授权页。所有 `/mcp` 请求仍须携带有效的个人 MCP 密钥。默认启动命令省略 `EP_HTTP_ALLOWED_NETWORKS`，留空也表示不限制来源。若要限制来源，在 `docker run` 的镜像参数之前增加 `-e EP_HTTP_ALLOWED_NETWORKS="192.0.2.18/32,198.51.100.0/28"`，将示例值替换为实际允许的 IP 或网段。浏览器与云端智能体的出口可能不同，需同时放行。请勿填写 `0.0.0.0/0` 或 `::/0`，这会导致启动失败。HTTP 测试版仍要求受限来源。

先拉取并核对输出的 Digest 和生产启动参数。应包含 `--http-self-service` 和 `--http-allow-live-ep`。核对通过后在同一终端按镜像 ID 启动，避免标签变动影响本次部署。

```sh
image=ghcr.io/scye5/ep-mcp:https
docker pull "$image" &&
  image_id=$(docker image inspect "$image" --format '{{.Id}}') &&
  docker image inspect "$image_id" --format '{{json .RepoDigests}} {{json .Config.Cmd}}'
```

```sh
docker run -d --restart unless-stopped --name ep-mcp-private --cap-drop ALL \
  --security-opt no-new-privileges --ulimit core=0 \
  --mount type=bind,src=/srv/ep-mcp/tls,dst=/run/ep,readonly \
  -e EP_HTTP_TLS_CERT=/run/ep/fullchain.pem -e EP_HTTP_TLS_KEY=/run/ep/privkey.pem \
  -p 30765:8765 "${image_id:?Verify the production image first}"
```

从外部客户端验证证书和匿名访问限制。以下请求分别应返回 200 和 401。不要跳过证书校验。更新镜像时记录原镜像摘要，拉取并核对新版，再停用旧容器并重建。重启或替换实例后用户需要重新授权。

```sh
base=https://159.226.170.75:30765
curl -sS --max-time 10 -o /dev/null -w '%{http_code}\n' "$base/authorize"
curl -sS --max-time 10 -o /dev/null -w '%{http_code}\n' -X POST "$base/mcp"
```

`--http-allowed-network` 可重复指定。来源参数校验 Host 及存在的 Origin，网络限制使用 TCP 对端 IP。仅运行一个进程和副本。名单与证书在启动时读取，变更后重启。若个人密钥疑似泄露，先阻断访问，删除该摘要并重启，再换新密钥。若 TDIC Token 疑似泄露，还需通过上游处理撤销。

## 生命周期与限制

自助模式通过同源 `POST /authorize`，名单模式通过已认证的 `POST /tdic-session` 提交二进制请求体，仅含 TDIC Token。云端使用固定的 EP HTTPS 接口校验账号与权限，通过后才创建独立的 MCP 会话管理器。绑定在内存中最多保留一小时，服务重启、解绑或到期后须重新绑定并重新连接。此期限独立于 TDIC Token 有效期。每个绑定最多四个 MCP 会话，空闲五分钟回收，整个进程同时最多十六个绑定或绑定申请。普通 `DELETE /mcp` 只关闭当前 MCP 会话。

HTTP 401 表示个人密钥无效或缺失。403 可能表示网络、来源、TDIC 权限或绑定状态不符合要求。409 表示已有绑定或操作进行中，切换账号请先解绑。429 表示绑定容量已满。503 时检查上游可用性。个人 MCP 密钥是持有者凭据，取得该密钥且能连接服务的人可以在有效绑定期间以用户身份查询。上传接口不提供读回 TDIC Token 的功能。

上线前使用两名独立授权用户检查跨账号访问拒绝、到期及解绑行为。对真实授权的 HTTPS 地址按 [验收说明](../tests/wxt_test/DEPLOYMENT-cn.md) 运行前五条真实 WXT 验收脚本。个人 HTTPS 服务使用 `--live-ep` 在新会话中切换并保留初始缓存。若管理员没有指定窗口，需设置 `EP_LIVE_START_TIME` 和 `EP_LIVE_END_TIME`。直接 TLS 模式无需 SCOW Cookie 或 `--scow`。若单个授权窗口无法覆盖这些记录，应使用独立的真实导出服务并省略 `--live-ep`。
