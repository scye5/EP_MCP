"""Test the shipped JavaScript with synthetic credentials and no network."""

import re
import shutil
import subprocess

import pytest

from ep_mcp.cloud_portal import portal


def test_login_policy():
    response = portal()
    policy = response.headers["content-security-policy"]
    assert "connect-src 'self' https://ep.bao.ac.cn/ep/api/get_tokenp;" in policy
    assert "form-action 'none'" in policy
    assert 'name="password"' not in response.body.decode()
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.skipif(
    not shutil.which("node"), reason="requires Node.js for browser script"
)
def test_password_destination():
    script = re.search(r"<script [^>]+>(.*?)</script>", portal().body.decode(), re.S)
    assert script
    harness = """
const assert=require('node:assert/strict');
const location={origin:'https://example.invalid'},window={addEventListener(){}};
const buttons=[{disabled:false}], fields={};
const document={getElementById(id){return fields[id]??={value:'',querySelectorAll(){return buttons}}}};
let response, submitted=[];
async function fetch(url,opts){
 assert.equal(opts.credentials,'omit');
 assert.equal(opts.redirect,'error');
 if(url==='https://ep.bao.ac.cn/ep/api/get_tokenp'){
   assert.equal(opts.mode,'cors');
   assert.deepEqual(JSON.parse(opts.body),{email:'user@example.invalid',password:'mock-password'});
   return {status:200,json:async()=>response};
 }
 submitted.push([url,opts.body]);
 return {status:200,text:async()=>'a'.repeat(43)};
}
"""
    cases = """
(async()=>{
 const event={currentTarget:el('login'),preventDefault(){}};
 for(const data of [{error:true,token:'bad'},{token:''},{token:'test-token'}]){
  response=data;
  el('password').value='mock-password';el('email').value='user@example.invalid';
  await el('login').onsubmit(event);
  assert.equal(el('password').value,'');
  assert.equal(el('email').value,'');
  assert.equal(buttons[0].disabled,false);
 }
 assert.deepEqual(submitted,[['/authorize','test-token']]);
 assert.equal(el('key').value,'a'.repeat(43));
 reset();
 el('token').value='manual';
 await el('grant').onsubmit({...event,currentTarget:el('grant')});
 assert.deepEqual(submitted[1],['/authorize','manual']);
})().catch(e=>{console.error(e); process.exitCode=1});
"""
    subprocess.run(
        ["node", "-"],
        input=harness + script.group(1) + cases,
        text=True,
        check=True,
        timeout=10,
    )
