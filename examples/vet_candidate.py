"""Call EP MCP over stdio and save the full candidate dossier as UTF-8 JSON."""

import argparse
import asyncio
import hashlib
import os
import sys
from datetime import timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from pydantic import AnyUrl

from ep_mcp.tools.schemas import DossierSummary, ToolReply, VetInput

NETWORK_ENV = {
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
    "ssl_cert_file",
    "ssl_cert_dir",
}


async def fetch_dossier(
    source: Path, archive_mode: str, query: VetInput
) -> tuple[ToolReply[DossierSummary], bytes | None]:
    params = StdioServerParameters(
        command=sys.executable,
        args=[
            "-m",
            "ep_mcp",
            "--ep-mode",
            "offline",
            "--archive-mode",
            archive_mode,
            "--offline-record-path",
            str(source),
        ],
        env={
            key: value
            for key, value in os.environ.items()
            if key.lower() in NETWORK_ENV
        },
    )
    async with (
        stdio_client(params) as (reader, writer),
        ClientSession(
            reader, writer, read_timeout_seconds=timedelta(minutes=2)
        ) as client,
    ):
        await client.initialize()
        call = await client.call_tool(
            "vet_ep_candidate", query.model_dump(mode="json", exclude_none=True)
        )
        reply = ToolReply[DossierSummary].model_validate(call.structuredContent)
        if call.isError or reply.details is None:
            return reply, None
        response = await client.read_resource(AnyUrl(reply.details.uri))
        (resource,) = response.contents
        if not isinstance(resource, types.TextResourceContents):
            raise ValueError("Expected a JSON text resource.")
        dossier = resource.text.encode("utf-8")
        if (
            reply.result
            and hashlib.sha256(dossier).hexdigest() != reply.result.dossier_sha256
        ):
            raise ValueError("The retrieved dossier does not match the server digest.")
    return reply, dossier


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="Local candidates.json")
    parser.add_argument("candidate_id", help="EP id in the snapshot")
    parser.add_argument(
        "--gcn-name", help="Search for an exact source-name phrase in GCN"
    )
    parser.add_argument(
        "--archive-mode", choices=("offline", "live"), default="offline"
    )
    parser.add_argument(
        "-o", "--output", type=Path, required=True, help="Path to save the dossier"
    )
    args = parser.parse_args()
    source = args.snapshot.resolve()
    if not source.is_file():
        parser.error(f"Candidate snapshot does not exist: {source}")
    if source == args.output.resolve():
        parser.error("The dossier output must be separate from the candidate snapshot.")
    query = VetInput.model_validate(
        {
            "candidate_id": args.candidate_id,
            "gcn": {"name": args.gcn_name, "literal_name": True}
            if args.gcn_name
            else None,
        }
    )
    reply, dossier = asyncio.run(fetch_dossier(source, args.archive_mode, query))
    if dossier is None:
        reason = " ".join(reply.warnings) or "The server did not return a dossier."
        parser.exit(1, f"{reply.status} — {reason}\n")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=args.output.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(dossier)
        temporary.replace(args.output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    print(f"{reply.status} — saved {args.output}")
    if reply.result and reply.result.description:
        print(reply.result.description)


if __name__ == "__main__":
    main()
