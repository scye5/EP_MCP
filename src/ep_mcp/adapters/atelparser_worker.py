"""Fetch one ATel with atelParser in its own Python environment."""

import base64
import contextlib
import importlib
import json
import logging
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit


def main() -> None:
    identifier, byte_limit = map(int, sys.argv[1:])
    # atelParser 1.0.2 hardcodes HTTP and a browser header. Bind only its
    # downloader module to a bounded, same-origin HTTPS transport.
    with contextlib.redirect_stdout(sys.stderr):
        import requests

        if version("atelParser") != "1.0.2":
            raise ValueError("This adapter requires atelParser 1.0.2.")
        module = importlib.import_module("atelParser.download")
        with tempfile.TemporaryDirectory(prefix="ep-mcp-atel-") as directory:
            with requests.Session() as session:
                session.trust_env = False
                response_metadata: dict[str, object] = {}

                def get(url: str, *, headers: dict[str, str]) -> SimpleNamespace:
                    target = urlsplit(url)
                    if (target.netloc, target.path, target.query) != (
                        "www.astronomerstelegram.org", "/", f"read={identifier}"
                    ):
                        raise ValueError("Unexpected ATel publication URL.")
                    with session.get(
                        target._replace(scheme="https").geturl(),
                        headers={"User-Agent": "EP-MCP"},
                        allow_redirects=False,
                        stream=True,
                        timeout=(5, 10),
                    ) as response:
                        response_metadata.update(
                            status=response.status_code,
                            retry_after=response.headers.get("Retry-After"),
                        )
                        body = bytearray()
                        if response.status_code == 200:
                            for chunk in response.iter_content(chunk_size=8192):
                                if len(body) + len(chunk) > byte_limit:
                                    raise ValueError("ATel response exceeds the byte limit.")
                                body.extend(chunk)
                        response_metadata["body"] = base64.b64encode(body).decode("ascii")
                        return SimpleNamespace(content=bytes(body))

                module.requests = SimpleNamespace(get=get)  # type: ignore[attr-defined]
                downloader = module.download(
                    log=logging.getLogger(__name__), settings={"atel-directory": directory}
                )
                downloader.maxsleep = 1
                downloader.download_list_of_atels([identifier])
                # Keep the original bytes for provenance. Validate that the package
                # completed its documented download-to-file operation.
                if not (Path(directory) / f"{identifier:08d}.html").is_file():
                    raise ValueError("atelParser did not write the bulletin.")
    print(json.dumps(response_metadata))


if __name__ == "__main__":
    main()
