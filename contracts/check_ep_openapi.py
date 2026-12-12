"""Compare the pinned EP OpenAPI contract with a reviewed input or the live JSON."""

import argparse
import asyncio
import hashlib
import json
import sys
from collections.abc import Iterator
from pathlib import Path

from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy
from ep_mcp.services.ep_products import TDIC_ORIGIN

PINNED = Path(__file__).with_name("ep-openapi.json")
OPENAPI_PATH = "/ep/openapi/openapi.json"
MAX_BYTES = 2_000_000


async def fetch() -> bytes:
    """Fetch the documented OpenAPI JSON without credentials or redirects."""
    async with ArchiveHTTP(
        TDIC_ORIGIN,
        HttpPolicy(total_seconds=20, max_bytes=MAX_BYTES, retries=0),
        accept_cookies=False,
        trust_env=False,
    ) as http:
        response = await http.get_response(
            OPENAPI_PATH, headers={"Accept": "application/json"}
        )
    if response.content_type != "application/json":
        raise ValueError("Expected application/json from the EP OpenAPI endpoint.")
    return response.body


def load(path: Path) -> bytes:
    with path.open("rb") as handle:
        return handle.read(MAX_BYTES + 1)


def parse(data: bytes) -> dict[str, object]:
    if len(data) > MAX_BYTES:
        raise ValueError("OpenAPI document exceeds the size limit.")
    doc = json.loads(data)
    if (
        not isinstance(doc, dict)
        or not isinstance(doc.get("openapi"), str)
        or not isinstance(doc.get("paths"), dict)
    ):
        raise ValueError("Expected an OpenAPI document with a paths object.")
    return dict(doc)


def changes(old: object, new: object, pointer: str = "") -> Iterator[tuple[str, str]]:
    """Yield semantic changes as JSON Pointers, without echoing upstream text."""
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(old.keys() | new.keys()):
            child = pointer + "/" + key.replace("~", "~0").replace("/", "~1")
            if key not in old:
                yield "added", child
            elif key not in new:
                yield "removed", child
            else:
                yield from changes(old[key], new[key], child)
    elif isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        for index, (before, after) in enumerate(zip(old, new, strict=True)):
            yield from changes(before, after, f"{pointer}/{index}")
    elif type(old) is not type(new) or old != new:
        yield "modified", pointer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--live", action="store_true", help="fetch the public EP JSON")
    source.add_argument("--against", type=Path, help="compare a local JSON document")
    args = parser.parse_args(argv)
    try:
        pinned = load(PINNED)
        current = asyncio.run(fetch()) if args.live else load(args.against)
        delta = list(changes(parse(pinned), parse(current)))
    except ArchiveHTTPError as exc:
        print(
            f"EP OpenAPI fetch failed ({exc.kind}, HTTP {exc.status}).", file=sys.stderr
        )
        return 2
    except (OSError, ValueError, RecursionError):
        print(
            "Could not read a valid OpenAPI JSON document within the size limit.",
            file=sys.stderr,
        )
        return 2

    print(f"Pinned SHA-256   {hashlib.sha256(pinned).hexdigest()}")
    print(f"Compared SHA-256 {hashlib.sha256(current).hexdigest()}")
    for action, pointer in delta:
        print(f"{action:8} {json.dumps(pointer, ensure_ascii=True)}")
    if not delta:
        print("No semantic changes.")
    return int(bool(delta))


if __name__ == "__main__":
    sys.exit(main())
