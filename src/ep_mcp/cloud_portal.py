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
margin:4px 4px 4px 0}button:disabled{opacity:.5}details{margin-top:20px}summary{cursor:pointer}
.secondary{background:#ebf1f5;color:#173f5a}#status{color:#824313}code{overflow-wrap:anywhere}
</style>
<main>
<small>EINSTEIN PROBE · MCP</small><h1>连接个人 TDIC 账号</h1>
<p>请确认服务地址为 <code id="host"></code>。浏览器将邮箱和 API 密码直接发往 ep.bao.ac.cn。此服务会托管限时 Token，运营方可访问该 Token 和授权数据。</p>
<div id="access">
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
密钥仅在此页显示一次，最长有效一小时。关页不会解除授权。</p>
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
 const r=await fetch('/authorize',{...opts,method:'POST',headers:{'Content-Type':'application/octet-stream'},
   body,signal:AbortSignal.timeout(25000)});
 if(r.status!==200){say(errors[r.status]||'授权失败。');return}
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
 el('key').type='password';el('show').textContent='显示密钥';
 el('result').hidden=true;el('access').hidden=false;el('manage').hidden=false;
}
window.addEventListener('pagehide',reset);
</script></html>"""


def portal() -> HTMLResponse:
    """Allow the single official token endpoint alongside same-origin requests."""
    nonce = secrets.token_urlsafe(24)
    return HTMLResponse(
        _PAGE.replace("NONCE", nonce),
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
