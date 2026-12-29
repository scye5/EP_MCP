"""Same-origin, no-storage TDIC authorization page for personal HTTPS deployments."""

import secrets

from starlette.responses import HTMLResponse

_PAGE = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>EP MCP · 个人授权</title>
<style nonce="NONCE">
*{box-sizing:border-box}body{margin:0;background:#eef3f7;color:#132c40;font:16px/1.65 system-ui,sans-serif}
main{width:min(94%,560px);margin:7vh auto;background:white;padding:clamp(20px,5vw,44px);border-radius:16px;
box-shadow:0 16px 60px #102f4812}small{color:#08675e;font-weight:700;letter-spacing:.12em}
h1{margin:8px 0 16px;font-size:26px}p{color:#425969}label{display:block;font-weight:600}
button,input{font:inherit;padding:11px 14px;border-radius:8px}input{width:100%;border:1px solid #97a9b7;
margin:6px 0 12px;font:15px/1.5 monospace}button{background:#08675e;color:white;border:none;cursor:pointer;
margin:4px 4px 4px 0}button:disabled{opacity:.5}input.checkbox{width:auto}details{margin-top:20px}summary{cursor:pointer}
.connect{padding:18px;border:1px solid #b9d6d0;border-radius:12px;background:#f1f8f6}
.connect h2{margin:0;font-size:20px}.connect ol{padding-left:1.5em;margin:10px 0}
.connect p{margin:8px 0}.connect input{background:white}
.secondary{background:#ebf1f5;color:#173f5a}#status{color:#824313}code{overflow-wrap:anywhere}
</style>
<main>
<small>EINSTEIN PROBE · MCP</small><h1>连接个人 TDIC 账号</h1>
<p>请确认服务地址为 <code id="host"></code>。浏览器将邮箱和 API 密码直接发往 ep.bao.ac.cn。此服务会托管限时 Token，运营方可访问该 Token 和授权数据。</p>
<div id="access">
<label><input id="replace" type="checkbox" class="checkbox"> 替换旧授权（旧密钥和会话将失效）</label>
<form id="login" autocomplete="off">
<label for="email">TDIC 登录邮箱</label>
<input id="email" type="email" required maxlength="320" autocomplete="off" spellcheck="false">
<label for="password">TDIC API 密码</label>
<input id="password" type="password" required autocomplete="off" placeholder="请输入 API 密码">
<button>登录并获取 MCP 密钥</button>
</form>
<details><summary>已有 TDIC Token？直接授权</summary>
<form id="grant" autocomplete="off">
<label for="token">TDIC Token</label>
<input id="token" required type="password" maxlength="8192" autocomplete="off" placeholder="请勿输入邮箱或 API 密码">
<button>验证并获取 MCP 密钥</button>
</form></details></div>
<section id="result" hidden>
<label for="url">Streamable HTTP 地址</label><input id="url" readonly>
<label for="key">个人 MCP 密钥</label><input id="key" type="password" readonly autocomplete="off">
<button id="copy">复制密钥</button><button id="show" class="secondary">显示密钥</button>
<p>在客户端秘密存储中配置 Bearer 令牌，或使用 <code>X-EP-MCP-Access-Token</code> 请求头。
密钥仅在此页显示一次，最长有效一小时。每个 TDIC 账号可持有一项授权。关页不会解除授权。</p>
<button id="stop" class="secondary">立即解除本次授权</button>
</section>
<p id="status" role="status"></p>
<details id="manage"><summary>解除已有授权</summary>
<form id="revoke" autocomplete="off"><label for="previous">已签发的 MCP 密钥</label>
<input id="previous" type="password" autocomplete="off" required>
<button class="secondary">解除授权</button></form></details>
</main>
<script nonce="NONCE">
const el=id=>document.getElementById(id), say=text=>el('status').textContent=text;
el('host').textContent=location.origin;
el('url').value=location.origin+'/mcp';
const opts={credentials:'omit',redirect:'error',cache:'no-store',mode:'same-origin'};
const errors={401:'密钥无效或已过期。',403:'授权失败，请检查来源、TDIC Token 和账号权限。',
409:'这个 TDIC 账号已有有效授权。如需找回访问，请勾选“替换旧授权”后重新验证。',
429:'请求过多或服务已满，请稍后再试。',503:'TDIC 验证服务暂时不可用。'};
async function issueTDIC(){
 const body=JSON.stringify({email:el('email').value.trim(),password:el('password').value});
 el('password').value='';el('email').value='';
 const response=await fetch('https://ep.bao.ac.cn/ep/api/get_tokenp',{
   ...opts,mode:'cors',method:'POST',headers:{'Content-Type':'application/json'},
   body,signal:AbortSignal.timeout(15000)
 });
 if(response.status!==200)return null;
 const data=await response.json();
 if(!data||data.error||typeof data.token!=='string')return null;
 return data.token.trim();
}
async function authorize(event){
 event.preventDefault();
 const buttons=el('access').querySelectorAll('button');
 if(buttons[0].disabled)return;
 buttons.forEach(button=>button.disabled=true);
 let requesting=event.currentTarget===el('login');
 say(requesting?'正在向 EP 官方申请 Token…':'正在验证…');
 try{
 const body=requesting?await issueTDIC():el('token').value.trim();
 el('token').value='';el('password').value='';el('email').value='';
 if(!body||!/^[!-~]{1,8192}$/.test(body)){
   say('未获得有效 Token，请检查 TDIC 登录信息和 API 权限。');return
 }
 requesting=false;say('正在验证 TDIC 授权…');
 const headers={'Content-Type':'application/octet-stream'};
 if(el('replace').checked)headers['X-EP-Replace-Binding']='true';
 const r=await fetch(location.pathname,{...opts,method:'POST',headers,
   body,signal:AbortSignal.timeout(25000)});
 if(r.status!==200){say(errors[r.status]||'授权失败。');return}
 if(location.pathname.startsWith('/oauth/consent/')){
   const result=await r.json();
   location.assign(result.redirect_uri);
   return;
 }
 const key=await r.text();
 if(!/^[A-Za-z0-9_-]{43}$/.test(key))throw Error();
 el('key').value=key;el('access').hidden=true;el('result').hidden=false;el('manage').hidden=true;say('');
 }catch{say(requesting?'浏览器无法完成 EP 官方登录。请检查网络，或使用已有 Token。':'无法完成授权，请检查 HTTPS 连接。')}
 finally{buttons.forEach(button=>button.disabled=false)}
}
el('login').onsubmit=el('grant').onsubmit=authorize;
el('copy').onclick=async()=>{
 try{await navigator.clipboard.writeText(el('key').value);say('已复制。使用后请清除剪贴板。')}
 catch{say('请显示密钥并手动复制。')}
};
el('show').onclick=()=>{
 const show=el('key').type==='password';
 el('key').type=show?'text':'password';el('show').textContent=show?'隐藏密钥':'显示密钥';
};
async function remove(key){
 try{
 const r=await fetch('/tdic-session',{...opts,method:'DELETE',headers:{Authorization:'Bearer '+key}});
 if(r.status!==204){say(errors[r.status]||'解除失败。');return}
 reset();say('已解除云端授权。');
 }catch{say('请求失败，请检查连接并重试。')}
}
el('stop').onclick=()=>remove(el('key').value);
el('revoke').onsubmit=e=>{e.preventDefault();remove(el('previous').value.trim());el('previous').value=''};
function reset(){
 for(const id of ['key','previous','token','email','password'])el(id).value='';
 el('replace').checked=false;
 el('key').type='password';el('show').textContent='显示密钥';
 el('result').hidden=true;el('access').hidden=false;el('manage').hidden=false;
}
window.addEventListener('pagehide',reset);
</script></html>"""


_CONNECT = """<section class="connect" aria-labelledby="connect-title">
<h2 id="connect-title">通过 MCP OAuth 授权</h2>
<label for="oauth-url">受保护的 MCP 地址 · Streamable HTTP</label>
<input id="oauth-url" readonly spellcheck="false">
<ol>
<li>在智能体客户端添加远程 MCP，填写上面的地址。已添加时可直接登录。</li>
<li>在客户端选择 OAuth 登录或连接。客户端会打开浏览器，请用 TDIC 账号授权。</li>
<li>浏览器完成授权后返回客户端。客户端会接收密钥，并在 TDIC 绑定有效期间续期。</li>
</ol>
<button id="copy-oauth-url" type="button" class="secondary">复制 MCP 地址</button>
<button id="copy-oauth-instructions" type="button">复制接入指令给智能体</button>
<p id="connect-status" role="status"></p>
<details><summary>客户端需要支持什么？</summary>
<p>需要支持 Streamable HTTP、MCP OAuth、动态客户端注册和本机回调。
TDIC 绑定到期后，请在客户端重新登录。只使用公开工具时可直接连接匿名地址
<code id="public-mcp-url"></code>。</p>
</details>
</section>"""

_CONNECT_SCRIPT = """const oauthURL=location.origin+'/mcp/tdic';
el('oauth-url').value=oauthURL;
el('public-mcp-url').textContent=location.origin+'/mcp';
const instructions=[
 '请用当前客户端内置的 MCP OAuth 登录连接 '+oauthURL+'（Streamable HTTP）。',
 '如果已添加这个地址，直接发起 OAuth 登录；否则先添加远程 MCP。',
 '需要我操作浏览器时，说明正在等待 TDIC 授权。',
 '如果当前客户端无法发起此流程，请直接说明缺少的能力并停止。',
 '无需搜索配置文件、安装本地 MCP 或要求我提供密钥。'
].join(' ');
function copyConnectionText(button, text, success){
 el(button).onclick=async()=>{
  try{await navigator.clipboard.writeText(text);el('connect-status').textContent=success}
  catch{
   if(button==='copy-oauth-url')el('oauth-url').select();
   el('connect-status').textContent=button==='copy-oauth-url'?'请复制已选中的 MCP 地址。':instructions;
  }
 };
}
copyConnectionText('copy-oauth-url',oauthURL,'已复制受保护的 MCP 地址。');
copyConnectionText('copy-oauth-instructions',instructions,'已复制接入指令，可粘贴给智能体。');
"""

def portal(*, oauth: bool = False, connect: bool = False) -> HTMLResponse:
    """Allow the single official token endpoint alongside same-origin requests."""
    nonce = secrets.token_urlsafe(24)
    page = _PAGE.replace("NONCE", nonce)
    if oauth:
        page = page.replace("登录并获取 MCP 密钥", "登录并授权智能体")
        page = page.replace("验证并获取 MCP 密钥", "验证并授权智能体")
        page = page.replace('id="replace" type="checkbox"', 'id="replace" type="checkbox" disabled')
    elif connect:
        page = page.replace(
            '<p>请确认服务地址',
            _CONNECT + '<details><summary>手动获取 Bearer 密钥</summary><p>请确认服务地址',
        )
        page = page.replace('</section>\n<p id="status"', '</section></details>\n<p id="status"')
        page = page.replace("el('host').textContent=location.origin;",
                            "el('host').textContent=location.origin;\n" + _CONNECT_SCRIPT)
    return HTMLResponse(
        page,
        headers={
            "Cache-Control": "no-store",
            "Referrer-Policy": "same-origin",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": (
                f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
                "connect-src 'self' https://ep.bao.ac.cn/ep/api/get_tokenp; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
            ),
        },
    )
