# EP MCP 临时 HTTP 测试

仅在受控网络中验证客户端连接、会话工具和公开档案查询。HTTP 无传输加密，查询、结果和会话 ID 均可能被截获或篡改。禁止发送任何密钥、Cookie、私有候选体、未公开的坐标或测量。不要挂载数据或传入生产环境文件。正式部署使用[个人 HTTPS 服务](private-https.md)。

## 管理员

从 GHCR 拉取测试镜像 `ghcr.io/scye5/ep-mcp:http-test`。在宿主机防火墙限制来源，确认 30765 未被占用，并务必将 `EP_HTTP_ALLOWED_NETWORKS` 设为服务端实际看到的 MCP 客户端出口 IP 或获准网段，多个来源用逗号分隔。留空、未设置或指定 /0 均会导致启动失败。

```sh
docker pull ghcr.io/scye5/ep-mcp:http-test
docker run -d --rm --name ep-mcp-http-test --cap-drop ALL \
  --security-opt no-new-privileges --ulimit core=0 \
  -e EP_HTTP_ALLOWED_NETWORKS="${EP_HTTP_ALLOWED_NETWORKS:?Set approved client IP or CIDR}" \
  -p 30765:8765 ghcr.io/scye5/ep-mcp:http-test
```

来源按 TCP 对端地址校验，忽略 X-Forwarded-For。若网关做地址转换，应在网关处限制真实客户端来源。测试完成后运行 `docker stop ep-mcp-http-test` 并关闭测试端口。

## 通用 MCP 连接参数

| 参数 | 值 |
| --- | --- |
| 传输方式 | Streamable HTTP |
| 服务地址 | `http://159.226.170.75:30765/mcp` |
| 认证 | 无，禁止发送凭据 |

客户端按自身格式配置连接和超时。`EP_HTTP_ALLOWED_NETWORKS` 仅由服务器管理员设置。

无需设置 Host 或认证请求头。调用 `get_runtime_config` 检查 EP 为 offline、档案为 live。可切换档案模式，无法启用私有实时 EP，未开放登录或绑定接口。此入口不能用于真实私有候选体验收。
