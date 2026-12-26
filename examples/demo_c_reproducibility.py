"""Check byte-level reproducibility of the Demo C MCP screening result.

The bundled fixture is screened twice through fresh in-memory MCP sessions
(``screen_ep_candidates``) and the stored canonical result documents are
compared byte for byte. Dataset and rule-book SHA256 hashes are recorded so
that any rerun can be tied to exact inputs.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from importlib.resources import files
from pathlib import Path
from typing import Any

from mcp.shared.memory import create_connected_server_and_client_session
from pydantic import AnyUrl

from ep_mcp.config import ServerConfig
from ep_mcp.server import open_server
from ep_mcp.services.rule_engine import load_rules
from ep_mcp.services.screening import FixtureScreeningRepository

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = ROOT / "benchmarks" / "demo_c"


def _resource_text(name: str) -> str:
    return files("ep_mcp.services").joinpath(f"data/{name}").read_text(encoding="utf-8")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


async def _run_once() -> str:
    repository = FixtureScreeningRepository.bundled()
    async with (
        open_server(ServerConfig(), screening_repository=repository) as server,
        create_connected_server_and_client_session(server) as client,
    ):
        reply = await client.call_tool("screen_ep_candidates", {})
        if reply.isError or reply.structuredContent is None:
            raise RuntimeError("screen_ep_candidates failed through MCP")
        body = reply.structuredContent
        if body["status"] != "ok":
            raise RuntimeError(f"screen_ep_candidates status={body['status']}")
        uri = body["details"]["uri"]
        (resource,) = (await client.read_resource(AnyUrl(uri))).contents
        text = getattr(resource, "text", None)
        if not isinstance(text, str):
            raise RuntimeError("screening result resource carried no text")
        return text


async def evaluate() -> dict[str, Any]:
    dataset_text = _resource_text("demo_c_cases.json")
    rules_text = _resource_text("demo_c_rules.yaml")
    first = await _run_once()
    second = await _run_once()
    first_hash = _sha256(first)
    second_hash = _sha256(second)
    repository = FixtureScreeningRepository.bundled()
    rules_version = load_rules().version
    return {
        "demo": "demo-c-reproducibility",
        "synthetic": True,
        "dataset_id": repository.dataset_id,
        "rules_version": rules_version,
        "mcp_tool": "screen_ep_candidates",
        "normalization": "none: canonical stored text compared byte for byte, no fields removed",
        "dataset_sha256": _sha256(dataset_text),
        "rules_sha256": _sha256(rules_text),
        "bytes": len(first.encode("utf-8")),
        "run1_sha256": first_hash,
        "run2_sha256": second_hash,
        "byte_identical": first == second,
        "notes": [
            "两次运行使用各自新建的内存 MCP 会话与独立仓库实例，均通过 screen_ep_candidates 调用并读取完整结果资源；",
            "结果资源为 canonical JSON，不含运行时间戳、耗时或随机 ID；不一致时 byte_identical 为 false 并以非零码退出；",
            "dataset_sha256 与 rules_sha256 对应打包内置的 demo_c_cases.json 与 demo_c_rules.yaml 文本。",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()
    report = asyncio.run(evaluate())
    args.output_dir.mkdir(parents=True, exist_ok=True)
    path = args.output_dir / "reproducibility_report.json"
    path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"byte_identical={report['byte_identical']} bytes={report['bytes']} "
        f"sha256={report['run1_sha256'][:16]}"
    )
    print(f"saved {path}")
    if not report["byte_identical"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
