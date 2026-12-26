"""Self-contained HTML page for the EP MCP web entry.

The page calls only the local JSON endpoints of ``ep_mcp.web``; there are no
external assets, fonts or scripts, so it also works offline and behind any
reverse proxy that forwards this single application.
"""

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>EP 暂现源筛选 · MCP 服务</title>
<style>
:root {
  --bg: #f2f5fa;
  --surface: #ffffff;
  --ink: #16213a;
  --muted: #5c6b84;
  --line: #dde4ef;
  --accent: #174ea6;
  --accent-soft: #e8f0fd;
  --ok: #0f766e;
  --warn: #b45309;
  --danger: #b91c1c;
  --radius: 14px;
  --shadow: 0 1px 2px rgba(16, 32, 64, .05), 0 10px 30px rgba(16, 32, 64, .06);
  --mono: ui-monospace, SFMono-Regular, Menlo, Consolas, "Liberation Mono", monospace;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  background: var(--bg);
  color: var(--ink);
  font: 14px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
        "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  -webkit-font-smoothing: antialiased;
}
a { color: var(--accent); }
code, pre { font-family: var(--mono); }
.wrap { width: min(1180px, calc(100% - 40px)); margin: 0 auto; }

.top {
  background: linear-gradient(120deg, #0e2a5c 0%, #17458f 55%, #1d5fb8 100%);
  color: #fff;
  padding: 26px 0 30px;
}
.brand { display: flex; align-items: center; gap: 16px; }
.mark {
  width: 48px; height: 48px; flex: 0 0 48px;
  border-radius: 12px;
  background: rgba(255, 255, 255, .14);
  border: 1px solid rgba(255, 255, 255, .35);
  display: grid; place-items: center;
  font-weight: 700; letter-spacing: .06em; font-size: 17px;
}
.top h1 { margin: 0; font-size: 22px; font-weight: 650; letter-spacing: .01em; }
.top p { margin: 4px 0 0; color: #c9d8f2; font-size: 13px; }
.top-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 18px; flex-wrap: wrap; }
.tags { display: flex; gap: 8px; flex-wrap: wrap; padding-top: 4px; }
.tag {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 5px 11px; border-radius: 999px; font-size: 12px;
  background: rgba(255, 255, 255, .13); border: 1px solid rgba(255, 255, 255, .28);
  color: #eef4ff;
}
.tag.warn { background: rgba(255, 196, 87, .18); border-color: rgba(255, 196, 87, .55); color: #ffe4b0; }

main { padding: 24px 0 10px; }
.stat-grid {
  display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin-top: -44px;
  position: relative; z-index: 2;
}
.stat {
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius);
  padding: 18px 18px 15px; box-shadow: var(--shadow);
}
.stat .value { font-size: 26px; font-weight: 700; letter-spacing: -.01em; line-height: 1.2; }
.stat .label { color: var(--muted); font-size: 12.5px; margin-top: 4px; }

.card {
  background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius);
  box-shadow: var(--shadow); padding: 22px 22px 18px; margin-top: 18px;
}
.card-head { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; flex-wrap: wrap; }
.card h2 { margin: 0; font-size: 17px; font-weight: 650; }
.card .sub { color: var(--muted); font-size: 12.5px; margin-top: 4px; }
.card .sub code { background: #f2f5fa; padding: 1px 6px; border-radius: 5px; color: #27416e; }

.controls { display: flex; flex-wrap: wrap; align-items: end; gap: 12px; margin: 16px 0 4px; }
.control { display: flex; flex-direction: column; gap: 5px; font-size: 12px; color: var(--muted); }
select {
  appearance: none; -webkit-appearance: none;
  background: #fff url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6'%3E%3Cpath d='M1 1l4 4 4-4' fill='none' stroke='%235c6b84' stroke-width='1.5'/%3E%3C/svg%3E") no-repeat right 10px center;
  border: 1px solid #c8d3e3; border-radius: 9px; padding: 8px 30px 8px 11px;
  font: inherit; color: var(--ink); min-width: 150px; cursor: pointer;
}
select:focus, button:focus { outline: 2px solid #8db2ec; outline-offset: 1px; }
button.primary {
  border: 0; border-radius: 9px; padding: 9px 18px; font: inherit; font-weight: 600;
  color: #fff; background: var(--accent); cursor: pointer;
  box-shadow: 0 1px 2px rgba(23, 78, 166, .35);
}
button.primary:hover { background: #123f88; }
button.primary:disabled { opacity: .55; cursor: wait; }
.hint { color: var(--muted); font-size: 12px; margin-left: auto; }
.hint.error { color: var(--danger); }

.chips { display: flex; flex-wrap: wrap; gap: 8px; margin: 14px 0 2px; min-height: 26px; }
.chip {
  display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px;
  border-radius: 999px; font-size: 12px; border: 1px solid transparent; cursor: pointer;
  background: #f0f3f8; color: #3a4a64;
}
.chip b { font-weight: 700; }
.chip.active { box-shadow: 0 0 0 2px #fff, 0 0 0 4px #9db9e8; }

.table-wrap { overflow-x: auto; margin-top: 12px; border: 1px solid var(--line); border-radius: 10px; }
table { border-collapse: collapse; width: 100%; font-size: 13px; min-width: 980px; }
thead th {
  text-align: left; font-weight: 600; color: #42526b; font-size: 12px;
  background: #f7f9fc; padding: 9px 10px; border-bottom: 1px solid var(--line);
  white-space: nowrap; position: sticky; top: 0;
}
tbody td { padding: 9px 10px; border-bottom: 1px solid #edf1f7; vertical-align: middle; }
tbody tr.data-row { cursor: pointer; }
tbody tr.data-row:hover td { background: #f7faff; }
tbody tr.data-row.open td { background: #f1f6ff; }
.num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
.cid { font-family: var(--mono); font-size: 12px; }
.cname { color: var(--muted); font-size: 11.5px; }
.badge {
  display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 11.5px;
  font-weight: 600; white-space: nowrap; border: 1px solid transparent;
}
.badge[data-label="XRB-like"] { color: #1d4ed8; background: #e9f0ff; border-color: #c9dafc; }
.badge[data-label="known-XRB"] { color: #1e40af; background: #e4ebfd; border-color: #b9cdf8; }
.badge[data-label="CV-like"] { color: #6d28d9; background: #f2eafe; border-color: #ddc9fb; }
.badge[data-label="known-CV"] { color: #5b21b6; background: #ece2fc; border-color: #d2bdf8; }
.badge[data-label="ambiguous-type"] { color: #92400e; background: #fff4dc; border-color: #f5d69b; }
.badge[data-label="insufficient"] { color: #475569; background: #eef1f6; border-color: #d8dee9; }
.badge[data-label="excluded-AGN"] { color: #9a5b06; background: #fff1dd; border-color: #f3d2a6; }
.badge[data-label="excluded-flare"] { color: #b42318; background: #feeae8; border-color: #f6c6c1; }
.tier { font-size: 12px; color: #42526b; white-space: nowrap; }
.action { font-size: 12px; color: #2d4364; white-space: nowrap; }
.expand { color: var(--accent); font-size: 12px; white-space: nowrap; user-select: none; }
tr.detail-row td { background: #f8fafd; padding: 0 12px 14px; border-bottom: 1px solid var(--line); }
.detail-box { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; padding-top: 12px; }
.detail-col h4 { margin: 0 0 6px; font-size: 12px; color: #42526b; font-weight: 650; }
.detail-col ul { margin: 0; padding-left: 18px; color: #2c3d59; font-size: 12.5px; }
.detail-col li { margin: 3px 0; }
.detail-meta { grid-column: 1 / -1; color: var(--muted); font-size: 12px; display: flex; flex-wrap: wrap; gap: 6px 18px; }
.empty { color: var(--muted); text-align: center; padding: 26px 0; }
.foot { color: var(--muted); font-size: 12px; margin: 10px 2px 0; }

.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; align-items: start; }
.two-col .card { margin-top: 18px; }
.endpoint {
  display: flex; align-items: center; justify-content: space-between; gap: 10px;
  background: #f5f8fc; border: 1px dashed #b9c8de; border-radius: 10px; padding: 10px 12px;
  margin-top: 12px;
}
.endpoint code { font-size: 12.5px; word-break: break-all; color: #1e3a66; }
.copy-btn {
  border: 1px solid #c8d3e3; background: #fff; color: #27416e; border-radius: 7px;
  padding: 4px 10px; font-size: 12px; cursor: pointer; white-space: nowrap;
}
pre.snippet {
  background: #0f1f3a; color: #dbe7fb; border-radius: 10px; padding: 12px 14px;
  overflow-x: auto; font-size: 12px; line-height: 1.55; margin: 10px 0 0;
}
.api-list { margin: 12px 0 0; padding: 0; list-style: none; font-size: 12.5px; }
.api-list li { display: flex; gap: 8px; align-items: baseline; padding: 4px 0; border-bottom: 1px dashed #e6ebf3; }
.api-list li:last-child { border-bottom: 0; }
.api-list .method { font-family: var(--mono); font-size: 11px; font-weight: 700; color: var(--accent); min-width: 40px; }
.api-list code { color: #27416e; }
.api-list span.desc { color: var(--muted); margin-left: auto; font-size: 12px; text-align: right; }
.tool-search {
  width: 100%; margin-top: 12px; border: 1px solid #c8d3e3; border-radius: 9px;
  padding: 8px 11px; font: inherit; color: var(--ink);
}
.tool-list { margin: 10px 0 0; padding: 0; list-style: none; max-height: 430px; overflow-y: auto; }
.tool-item { border-bottom: 1px solid #edf1f7; }
.tool-item:last-child { border-bottom: 0; }
.tool-item summary {
  cursor: pointer; padding: 8px 2px; list-style: none; display: flex; align-items: baseline; gap: 8px;
}
.tool-item summary::-webkit-details-marker { display: none; }
.tool-item summary::before { content: "+"; color: #8a99b0; font-family: var(--mono); width: 10px; }
.tool-item details[open] summary::before { content: "-"; }
.tool-name { font-family: var(--mono); font-size: 12px; color: #17356a; }
.tool-desc { color: var(--muted); font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; }
.tool-body { padding: 0 2px 10px 20px; }
.tool-body p { margin: 4px 0 8px; color: #3c4d68; font-size: 12.5px; }
.tool-body pre {
  background: #f5f8fc; border: 1px solid #e2e9f3; border-radius: 8px; padding: 9px 10px;
  font-size: 11.5px; overflow-x: auto; margin: 0; color: #2c4164; max-height: 220px;
}
.notes { margin: 12px 0 0; padding-left: 20px; color: #364863; font-size: 13px; }
.notes li { margin: 5px 0; }
.notes code { background: #f2f5fa; border-radius: 5px; padding: 1px 5px; font-size: 12px; }
footer { padding: 18px 0 34px; color: #7b8aa1; font-size: 12px; text-align: center; }

@media (max-width: 900px) {
  .stat-grid { grid-template-columns: repeat(2, 1fr); }
  .two-col { grid-template-columns: 1fr; }
  .detail-box { grid-template-columns: 1fr; }
  .wrap { width: calc(100% - 26px); }
  .hint { margin-left: 0; width: 100%; }
}
</style>
</head>
<body>
<header class="top">
  <div class="wrap top-row">
    <div class="brand">
      <div class="mark">EP</div>
      <div>
        <h1>EP 暂现源筛选 · MCP 服务</h1>
        <p>爱因斯坦探针 WXT 单一载荷口径 · Demo C（XRB / CV 候选筛选）</p>
      </div>
    </div>
    <div class="tags">
      <span class="tag warn">fixture 模式 · 合成数据回放</span>
      <span class="tag">只读</span>
      <span class="tag">MCP Streamable HTTP</span>
    </div>
  </div>
</header>

<main class="wrap">
  <section class="stat-grid" aria-label="服务概览">
    <div class="stat"><div class="value" id="statTools">—</div><div class="label">MCP 工具</div></div>
    <div class="stat"><div class="value" id="statCases">—</div><div class="label">Demo C 合成评测案例</div></div>
    <div class="stat"><div class="value">1006</div><div class="label">真实 WXT 源表行（对照，均 insufficient）</div></div>
    <div class="stat"><div class="value">24</div><div class="label">MCP 任务集任务（四项指标 100%）</div></div>
  </section>

  <section class="card" id="screen">
    <div class="card-head">
      <div>
        <h2>Demo C 候选筛选</h2>
        <div class="sub">通过 MCP 工具 <code>screen_ep_candidates</code> 调用；贝叶斯对应体匹配 + 特征 F00–F12 + YAML 规则 v0.1</div>
      </div>
      <div class="sub" id="datasetTag"></div>
    </div>
    <div class="controls">
      <label class="control">标签筛选
        <select id="labelFilter">
          <option value="">全部标签</option>
        </select>
      </label>
      <label class="control">返回数量
        <select id="limitSelect">
          <option value="30">全部（最多 30）</option>
          <option value="10">前 10 条</option>
          <option value="5">前 5 条</option>
        </select>
      </label>
      <button class="primary" id="runBtn" type="button">运行筛选</button>
      <div class="hint" id="runHint">点击“运行筛选”，或点击下方标签统计条筛选。</div>
    </div>
    <div class="chips" id="counts" aria-label="标签计数"></div>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>候选体</th>
            <th>标签</th>
            <th>档位</th>
            <th class="num">得分</th>
            <th class="num">完整度</th>
            <th>匹配判定</th>
            <th class="num">P_chance</th>
            <th class="num">P_id</th>
            <th>建议动作</th>
            <th></th>
          </tr>
        </thead>
        <tbody id="rows">
          <tr><td colspan="11" class="empty">正在加载…</td></tr>
        </tbody>
      </table>
    </div>
    <p class="foot">点击任意候选体行可展开支持证据、反向证据与匹配元数据。标签分布与逐条对照见交付包 <code>benchmarks/demo_c/</code>。</p>
  </section>

  <div class="two-col">
    <section class="card" id="connect">
      <h2>接入 MCP 与 HTTP API</h2>
      <div class="sub">支持 Streamable HTTP 的 MCP 客户端直接连接下方端点；浏览器则使用本页面与只读 JSON API。</div>
      <div class="endpoint">
        <code id="mcpUrl">/mcp</code>
        <button class="copy-btn" type="button" id="copyMcp">复制</button>
      </div>
      <pre class="snippet" id="clientSnippet"></pre>
      <ul class="api-list">
        <li><span class="method">POST</span><code>/mcp</code><span class="desc">MCP Streamable HTTP（JSON-RPC）</span></li>
        <li><span class="method">POST</span><code>/api/screen</code><span class="desc">调用 screen_ep_candidates</span></li>
        <li><span class="method">GET</span><code>/api/tools</code><span class="desc">23 个 MCP 工具与输入 Schema</span></li>
        <li><span class="method">GET</span><code>/api/meta</code><span class="desc">服务模式与数据集信息</span></li>
        <li><span class="method">GET</span><code>/healthz</code><span class="desc">健康检查</span></li>
      </ul>
    </section>

    <section class="card" id="toolsCard">
      <div class="card-head">
        <h2>MCP 工具清单</h2>
        <div class="sub" id="toolCount"></div>
      </div>
      <input class="tool-search" id="toolSearch" type="search" placeholder="筛选工具名或描述" aria-label="筛选工具">
      <ul class="tool-list" id="toolList">
        <li class="empty">正在加载…</li>
      </ul>
    </section>
  </div>

  <section class="card">
    <h2>结果口径与限制</h2>
    <ul class="notes">
      <li>Demo C 合成评测集 30 条（WXT-only）：标签一致 30/30，8 项评测指标全部 PASS；最近邻基线 80%，提升 20 个百分点。合成数据只验证实现与规则自洽，不代表真实天空准确率。</li>
      <li>真实 WXT 源表 1006 行（60 个 obs_id）对照：<code>pos_err</code> 未注明包含概率，全部 <code>confidence=null</code> 进入 <code>confidence_undetermined</code> 并判 <code>insufficient</code>；仅 187 条 <code>stellar_flare</code> 判为 <code>excluded-flare</code>。这是 EPSC 确认口径前的既定行为。</li>
      <li>源表还缺局地源密度、硬度比、数值光变与光谱；原始 CSV 不入库。等 EPSC 确认 <code>pos_err</code> 包含概率并补齐数据后，同一管线才不会停留在 <code>insufficient</code>。</li>
      <li>本服务固定 <code>fixture</code> 模式且只读，不连接真实 EP 或外部在线服务，不接收凭据，不执行任何写入或外部动作；公网演示前请评估访问控制。</li>
    </ul>
  </section>
</main>
<footer>
  EP_MCP · Demo C 中文展示入口 · 数据边界见交付包 <code>docs/demo_c-cn.md</code> 与 <code>docs/epsc-open-questions-cn.md</code>
</footer>

<script>
(function () {
  "use strict";
  var ALL_LABELS = ["XRB-like", "CV-like", "ambiguous-type", "insufficient", "known-XRB", "known-CV", "excluded-AGN", "excluded-flare"];
  var state = { meta: null, tools: [], screens: [] };
  var $ = function (id) { return document.getElementById(id); };

  function esc(v) {
    return String(v).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function fmtNum(v, digits) {
    if (v === null || v === undefined || v === "") return "—";
    var n = Number(v);
    if (!isFinite(n)) return "—";
    return n.toFixed(digits);
  }
  function badge(label) {
    return '<span class="badge" data-label="' + esc(label) + '">' + esc(label) + "</span>";
  }

  function initLabelFilter() {
    var sel = $("labelFilter");
    ALL_LABELS.forEach(function (label) {
      var opt = document.createElement("option");
      opt.value = label;
      opt.textContent = label;
      sel.appendChild(opt);
    });
  }

  async function loadMeta() {
    try {
      var res = await fetch("/api/meta");
      if (!res.ok) throw new Error("HTTP " + res.status);
      var meta = await res.json();
      state.meta = meta;
      $("statTools").textContent = meta.tool_count;
      $("statCases").textContent = meta.case_count;
      $("datasetTag").textContent = "数据集 " + meta.dataset_id + " · v" + meta.dataset_version + " · 规则 v" + meta.rules_version;
      var mcpUrl = location.origin + meta.mcp_endpoint + (location.search || "");
      $("mcpUrl").textContent = mcpUrl;
      $("clientSnippet").textContent = JSON.stringify({
        mcpServers: { "ep-mcp": { url: mcpUrl } }
      }, null, 2);
    } catch (err) {
      $("runHint").textContent = "元数据加载失败：" + err.message;
      $("runHint").className = "hint error";
    }
  }

  async function loadTools() {
    try {
      var res = await fetch("/api/tools");
      if (!res.ok) throw new Error("HTTP " + res.status);
      var data = await res.json();
      state.tools = data.tools || [];
      $("toolCount").textContent = state.tools.length + " 个工具";
      renderTools("");
    } catch (err) {
      $("toolList").innerHTML = '<li class="empty">工具清单加载失败：' + esc(err.message) + "</li>";
    }
  }

  function renderTools(keyword) {
    var q = (keyword || "").trim().toLowerCase();
    var items = state.tools.filter(function (t) {
      return !q || t.name.toLowerCase().indexOf(q) >= 0 || (t.description || "").toLowerCase().indexOf(q) >= 0;
    });
    if (!items.length) {
      $("toolList").innerHTML = '<li class="empty">没有匹配的工具</li>';
      return;
    }
    $("toolList").innerHTML = items.map(function (t) {
      var schema = JSON.stringify(t.input_schema || {}, null, 2);
      return '<li class="tool-item"><details><summary>' +
        '<span class="tool-name">' + esc(t.name) + "</span>" +
        '<span class="tool-desc">' + esc(t.description || "") + "</span>" +
        "</summary><div class=\"tool-body\"><p>" + esc(t.description || "") +
        "</p><pre>" + esc(schema) + "</pre></div></details></li>";
    }).join("");
  }

  function renderCounts(counts, returned) {
    var order = Object.keys(counts || {}).sort(function (a, b) {
      var ia = ALL_LABELS.indexOf(a), ib = ALL_LABELS.indexOf(b);
      return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
    });
    var html = order.map(function (label) {
      return '<button type="button" class="chip" data-chip="' + esc(label) + '">' +
        esc(label) + " <b>" + esc(counts[label]) + "</b></button>";
    }).join("");
    $("counts").innerHTML = html;
    Array.prototype.forEach.call(document.querySelectorAll(".chip"), function (chip) {
      chip.addEventListener("click", function () {
        var label = chip.getAttribute("data-chip");
        var sel = $("labelFilter");
        sel.value = sel.value === label ? "" : label;
        runScreen();
      });
    });
  }

  function renderRows(rows) {
    var tbody = $("rows");
    if (!rows.length) {
      tbody.innerHTML = '<tr><td colspan="11" class="empty">当前筛选条件下没有候选体</td></tr>';
      return;
    }
    var html = [];
    rows.forEach(function (row, index) {
      var positive = (row.key_evidence || []).map(function (e) { return "<li>" + esc(e) + "</li>"; }).join("");
      var negative = (row.reverse_evidence || []).map(function (e) { return "<li>" + esc(e) + "</li>"; }).join("");
      html.push(
        '<tr class="data-row" data-index="' + index + '">' +
          '<td class="num">' + esc(row.rank) + "</td>" +
          '<td><div class="cid">' + esc(row.candidate_id) + '</div><div class="cname">' + esc(row.name || "") + "</div></td>" +
          "<td>" + badge(row.label) + "</td>" +
          '<td class="tier">' + esc(row.tier) + "</td>" +
          '<td class="num">' + fmtNum(row.score, 1) + "</td>" +
          '<td class="num">' + fmtNum(row.completeness, 2) + "</td>" +
          '<td class="action">' + esc(row.crossmatch_decision || "—") + "</td>" +
          '<td class="num">' + fmtNum(row.p_chance, 3) + "</td>" +
          '<td class="num">' + fmtNum(row.p_id_best, 3) + "</td>" +
          '<td class="action">' + esc(row.recommended_action || "—") + "</td>" +
          '<td class="expand">详情</td>' +
        "</tr>" +
        '<tr class="detail-row" data-detail="' + index + '" hidden><td colspan="11"><div class="detail-box">' +
          '<div class="detail-col"><h4>支持证据</h4>' + (positive ? "<ul>" + positive + "</ul>" : "<p class=\"cname\">无</p>") + "</div>" +
          '<div class="detail-col"><h4>反向证据</h4>' + (negative ? "<ul>" + negative + "</ul>" : "<p class=\"cname\">无</p>") + "</div>" +
          '<div class="detail-meta">' +
            "<span>匹配对应体：" + esc(row.matched_entry_id || "—") + "</span>" +
            "<span>缺失特征数：" + esc(row.missing_count) + "</span>" +
            "<span>排序分：" + fmtNum(row.rank_score, 2) + "</span>" +
            "<span>对应体歧义：" + (row.counterpart_ambiguous ? "是" : "否") + "</span>" +
          "</div>" +
        "</div></td></tr>"
      );
    });
    tbody.innerHTML = html.join("");
    Array.prototype.forEach.call(tbody.querySelectorAll("tr.data-row"), function (tr) {
      tr.addEventListener("click", function () {
        var detail = tbody.querySelector('tr.detail-row[data-detail="' + tr.getAttribute("data-index") + '"]');
        var open = detail.hidden;
        detail.hidden = !open;
        tr.classList.toggle("open", open);
      });
    });
  }

  async function runScreen() {
    var label = $("labelFilter").value;
    var limit = Number($("limitSelect").value);
    var body = { limit: limit };
    if (label) body.labels = [label];
    $("runBtn").disabled = true;
    $("runHint").textContent = "正在通过 MCP 工具 screen_ep_candidates 调用…";
    $("runHint").className = "hint";
    try {
      var res = await fetch("/api/screen", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body)
      });
      var data = await res.json();
      if (!res.ok || data.status !== "ok") {
        throw new Error(data.error || data.detail || ("HTTP " + res.status));
      }
      var result = data;
      state.screens = result.rows || [];
      renderCounts(result.label_counts || {}, result.returned);
      renderRows(state.screens);
      $("runHint").textContent = "返回 " + result.returned + " / " + result.total_candidates +
        " 条 · 数据集 " + result.dataset_id + " · 规则 v" + result.rules_version;
    } catch (err) {
      $("runHint").textContent = "筛选调用失败：" + err.message;
      $("runHint").className = "hint error";
    } finally {
      $("runBtn").disabled = false;
    }
  }

  $("runBtn").addEventListener("click", runScreen);
  $("labelFilter").addEventListener("change", runScreen);
  $("limitSelect").addEventListener("change", runScreen);
  $("toolSearch").addEventListener("input", function (e) { renderTools(e.target.value); });
  $("copyMcp").addEventListener("click", function () {
    var text = $("mcpUrl").textContent;
    if (navigator.clipboard) {
      navigator.clipboard.writeText(text).then(function () {
        $("copyMcp").textContent = "已复制";
        setTimeout(function () { $("copyMcp").textContent = "复制"; }, 1400);
      });
    }
  });

  initLabelFilter();
  loadMeta();
  loadTools();
  runScreen();
})();
</script>
</body>
</html>
"""
