#!/usr/bin/env bash
# 在 SCOW 的 VS Code 节点上构建并启动真实 WXT 导出服务。
set +x
set -euo pipefail

die() { printf '错误：%s\n' "$*" >&2; exit 1; }
case "${1:-}" in
  -h|--help)
    echo '用法：bash tests/wxt_test/start_ep_mcp.sh [--check]'
    echo '--check 仅检查环境和真实数据。可设置 EP_HTTP_ACCESS_TOKEN、EP_HOST_PORT、EP_CONTAINER_NAME。'
    exit 0 ;;
  ''|--check) ;;
  *) die '未知参数，请查看 --help' ;;
esac
(( $# <= 1 )) || die '参数过多'
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
file="$PWD/tests/wxt_test/candidates.json"
port=${EP_HOST_PORT:-8765}
name=${EP_CONTAINER_NAME:-ep-mcp-wxt}
image=ep-mcp:wxt-test
if [[ ! "$port" =~ ^[1-9][0-9]{3,4}$ ]] || ((port < 1024 || port > 65535)); then
    die "端口范围为 1024–65535"
fi
[[ "$name" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]+$ ]] || die '容器名无效'
for cmd in docker curl python3; do
    command -v "$cmd" >/dev/null || die "需要 $cmd"
done
for path in Dockerfile .dockerignore pyproject.toml uv.lock README.md "$file"; do
    [[ -f "$path" && -r "$path" ]] || die "缺少文件或无法读取：$path"
done
docker info >/dev/null || die '无法访问 Docker，请确认节点和权限'
python3 - "$file" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

raw = Path(sys.argv[1]).read_bytes()
data = json.loads(raw)
context = data["context"]
if context.get("synthetic") is not False or context.get("instrument") != "WXT":
    sys.exit("需要明确标为非合成的 WXT 导出")
rows = data["records"]
ids = [str(row["id"]) for row in rows[:5]]
if len(set(ids)) != 5 or not all(i.isdecimal() for i in ids):
    sys.exit("前五条记录必须包含五个不同的数字 ID")
print("记录数", len(rows), "前五个 ID", *ids)
print("SHA-256", hashlib.sha256(raw).hexdigest())
PY
[[ ${1:-} != --check ]] || exit 0
if docker container inspect "$name" >/dev/null 2>&1; then
    die "容器 $name 已存在。请先核对旧容器，或指定其他容器名及端口。"
fi
if [[ -z ${EP_HTTP_ACCESS_TOKEN:-} ]]; then
    read -rsp '输入预先保存的 MCP 令牌（隐藏输入）：' EP_HTTP_ACCESS_TOKEN || die '缺少令牌'
    printf '\n'
fi
[[ "$EP_HTTP_ACCESS_TOKEN" =~ ^[A-Za-z0-9_-]{32,256}$ ]] || die '令牌须为 32–256 位字母、数字、下划线或短横线'
export -n EP_HTTP_ACCESS_TOKEN
docker build -t "$image" .
mount=(--mount "type=bind,src=$file,dst=/data/candidates.json,readonly")
docker run --rm "${mount[@]}" --entrypoint python "$image" \
    -c 'import json; json.load(open("/data/candidates.json", "rb"))' \
    || die '请检查 Docker 节点、文件路径和容器 UID 10001 的只读权限'

export EP_HTTP_ACCESS_TOKEN
cid=$(docker run -d --name "$name" -p "127.0.0.1:$port:8765" \
    "${mount[@]}" -e EP_HTTP_ACCESS_TOKEN -e EP_ARCHIVE_CACHE_SECONDS=0 \
    "$image" --transport streamable-http --http-bind-host 0.0.0.0 --http-port 8765 \
    --http-trusted-proxy-origin https://science.china-vo.org \
    --http-allow-real-offline-export --ep-mode offline \
    --offline-record-path /data/candidates.json --ep-observation-mode offline \
    --archive-mode live --archive-timeout 60 --archive-concurrency 8)
unset EP_HTTP_ACCESS_TOKEN
for ((attempt=1; attempt<=30; attempt++)); do
    [[ $(docker inspect -f '{{.State.Running}}' "$cid") == true ]] || break
    code=$(curl --noproxy '*' -s -o /dev/null --max-time 2 -w '%{http_code}' \
        "http://127.0.0.1:$port/mcp" || true)
    if [[ "$code" == 401 ]]; then
        echo "$name 已启动，未认证请求返回 401。请在 SCOW 转发端口 $port，并在转发地址末尾添加 /mcp。"
        echo '尚未进行远程科学验收。'
        exit 0
    fi
    sleep 1
done
die "未确认 HTTP 鉴权入口，请检查 docker logs --tail 100 $name"
