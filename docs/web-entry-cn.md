# 网页与 HTTP MCP 入口（ep-mcp-web）

本入口在原有 stdio MCP 服务之外新增一条可上传、可公网访问的形态：同一进程里提供浏览器页面、只读 JSON API 和 MCP Streamable HTTP 端点。原有 `ep-mcp` stdio 服务、23 个工具与报告产物保持不变。

## 新增文件

| 路径 | 作用 |
| --- | --- |
| `src/ep_mcp/web.py` | Starlette 应用：页面、`/api/*` JSON 接口、`/mcp` Streamable HTTP 端点与命令行入口 |
| `src/ep_mcp/web_ui.py` | 页面 HTML/CSS/JS，单文件内嵌，无外部 CDN 与字体 |
| `tests/integration/test_web.py` | 5 个集成测试：页面/元数据、工具清单、筛选正常与过滤、非法输入、真实 Streamable HTTP MCP 握手与调用 |
| `pyproject.toml` | 增加 `ep-mcp-web` 启动脚本与 `starlette`、`uvicorn` 依赖 |
| `src/ep_mcp/server.py` | `open_server` 增加 `single_connection` 参数，HTTP 会话管理器传 `false`，stdio 行为不变 |

## 本地启动

在项目根目录执行：

```powershell
.venv\Scripts\python.exe -m ep_mcp.web --host 127.0.0.1 --port 8000
```

打开 `http://127.0.0.1:8000/` 即可看到页面。安装后也可用 `ep-mcp-web` 命令，支持环境变量 `PORT` 与 `EP_WEB_HOST`。

**固定为 fixture 模式**：只用内置 30 条 WXT-only 合成评测集和仓库夹具，不连接真实 EP、不读凭据、不写外部系统。所有返回与页面都标明合成数据边界。

## 页面内容

- 顶部概览：23 个 MCP 工具、30 条合成评测案例、1006 行真实 WXT 表对照、24 条任务集。
- Demo C 筛选：按标签筛选与返回数量下拉，点击“运行筛选”后通过内存 MCP 会话调用 `screen_ep_candidates`；展示排名、标签、档位、得分、完整度、匹配判定、P_chance、P_id 与建议动作；点击任意一行展开支持/反向证据与匹配元数据。
- 接入区：显示当前站点下的 MCP 端点地址、MCP 客户端配置片段与 JSON API 列表。
- 工具清单：23 个工具的名称、描述与输入 JSON Schema，可搜索展开。

## HTTP JSON API

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/screen` | 将 JSON 请求体交给 `screen_ep_candidates`；字段为 `candidate_ids`、`labels`、`minimum_score`、`limit`，空对象等价于全量筛选。非法输入返回 400 与 `error: invalid_input` |
| GET | `/api/tools` | 23 个 MCP 工具的名称、描述、`input_schema` |
| GET | `/api/meta` | 服务版本、传输方式、模式、数据集编号/版本、规则版本、案例数 |
| GET | `/healthz` | 健康检查，返回 `{"status":"ok"}` |
| POST | `/mcp` | MCP Streamable HTTP（JSON-RPC）；GET/DELETE 用于流式通知与会话结束 |

示例：

```bash
curl -s http://127.0.0.1:8000/api/meta
curl -s -X POST http://127.0.0.1:8000/api/screen \
  -H "Content-Type: application/json" \
  -d '{"labels":["XRB-like"],"limit":5}'
```

## 接入支持 MCP 的平台或客户端

`/mcp` 使用 MCP Streamable HTTP（stateful 会话）。支持远程 MCP 服务器的客户端或平台可直接配置 URL：

```json
{
  "mcpServers": {
    "ep-mcp": {
      "url": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

不同客户端对传输类型的字段名略有差异（如 `url`、`type: "http"`、`type: "streamableHttp"`），按所用客户端文档填写即可。工具清单与本地 stdio 版一致，共 23 个，含 `screen_ep_candidates`。会话内先调用 `screen_ep_candidates`，再按返回的 `details.uri` 读取档案；`details.uri` 的存储与会话生命周期绑定。

官方 Python 客户端等价写法：

```python
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

async with streamable_http_client("http://127.0.0.1:8000/mcp") as (read, write, _):
    async with ClientSession(read, write) as session:
        await session.initialize()
        tools = await session.list_tools()
        reply = await session.call_tool("screen_ep_candidates", {"limit": 3})
```

## 上传与公网部署

本入口是一个常驻 Python Web 进程，适合能运行 Python 或容器的托管平台（云服务器、容器服务、Docker 型应用平台等）；纯静态网页托管无法运行它，需要后端平台或容器。

启动要点：

```bash
python -m ep_mcp.web --host 0.0.0.0 --port 8000
# 或由平台注入端口
PORT=8000 EP_WEB_HOST=0.0.0.0 python -m ep_mcp.web
```

- 未显式指定 `--host` 时按环境选择：`EP_WEB_HOST` 优先；若设置了平台注入的 `PORT`，自动绑定 `0.0.0.0`；否则绑定 `127.0.0.1`。因此托管平台上直接运行 `python -m ep_mcp.web`（或 `ep-mcp-web`）即可，无需拼 `$PORT` 参数。
- 托管平台若在链接上附加分享码（如 `?sharecode=...`），页面和 `/mcp` 都必须保留这个查询串；页面“接入信息”显示的 MCP 地址会自动带上它。被平台拦截时会返回 403「链接不完整」，不是服务故障。
- 平台提供 HTTPS 时在其反向代理终止 TLS，并把请求转发到本进程端口即可；`location.origin` 会随公网域名生效，页面里的 MCP 地址自动对应。
- 反向代理需要允许流式响应（关闭响应缓冲、放宽读取超时），否则 `/mcp` 的 SSE 响应会卡住。
- 平台若只支持静态文件，本入口不适用；可退回“交付包 + 报告”方式展示。
- 当前无登录与限流，任何人都能调用只读筛选；数据全为合成夹具，无敏感信息。若公网访问量不可控，建议在平台或代理层加访问控制。

也可直接上传已构建好的离线 wheel（`dist/ep_mcp_server-0.1.0b1-py3-none-any.whl`，平台无关，已含全部源码与 8 个内置数据文件），安装后启动：

```bash
pip install ep_mcp_server-0.1.0b1-py3-none-any.whl
ep-mcp-web --host 0.0.0.0 --port 8000
# 等价于 python -m ep_mcp.web --host 0.0.0.0 --port 8000
```

- 依赖（astropy、astroquery、mcp、starlette、uvicorn 等）由 `pip install` 按 wheel 元数据自动拉取，需要平台能访问包索引，或自行预装依赖后加 `--no-deps`。
- 若平台改为从源码构建，注意先清理本机仓库遗留的 `build/` 目录（否则 Windows 上 `pip wheel .` 会报 `WinError 183`），或在干净目录中构建。

## 验证

```powershell
.venv\Scripts\python.exe -m pytest tests/integration/test_web.py -q
```

实测 5 passed：页面与元数据、工具清单、`/api/screen` 全量与过滤、非法输入 400、启动真实 uvicorn 后经 MCP Streamable HTTP 握手、列工具、调用 `screen_ep_candidates` 并读取档案资源。

## 边界

- 固定 fixture 模式，不提供真实 EP 在线筛选；真实 WXT 源表除耀发外多为 `insufficient`（缺实测局地密度与硬度/光变/光谱），按已确认的 `confidence=0.90` 补值后的对照见 `benchmarks/demo_c/filled_comparison_report.md`。
- `/mcp` 为 stateful 会话，单进程内保存会话与结果存储，多副本部署时需会话粘滞。
- 页面与 API 不接收凭据，也不暴露 `live` 或外网查询开关；需要 live 模式时仍用 stdio 版 `ep-mcp` 的配置方式。
