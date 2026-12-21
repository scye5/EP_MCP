"""Bounded reads through the public Astronomer's Telegram search form."""

import asyncio
import base64
import calendar
import hashlib
import json
import os
import re
import sys
from contextlib import suppress
from datetime import UTC, datetime
from html.parser import HTMLParser
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from time import monotonic, time
from typing import Self

import httpx

from ep_mcp.adapters.http import ArchiveHTTP, ArchiveHTTPError, HttpPolicy, _retry_after
from ep_mcp.models import Provenance, ProviderOutcome
from ep_mcp.models.archive import ArchiveQueryResult, EventRecord, TimeWindow

BASE = "https://www.astronomerstelegram.org"
PROVIDER = "The Astronomer's Telegram"
DENIAL_TITLE = "The Astronomer's Telegram: We're Sorry!"
ACCESS_PAUSE_SECONDS = 300


class _ATelAccessPaused(ValueError):
    """ATel denied access or asked clients to slow down."""


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.text: list[str] = []
        self.title: list[str] = []
        self.document_title: list[str] = []
        self.ids: list[str] = []
        self.subjects: list[list[str]] = []
        self.authors: list[list[str]] = []
        self.capture: list[str] | None = None
        self.skip = False
        self.finished = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        fields = dict(attrs)
        if fields.get("id") == "related":
            self.finished = True
        if tag in ("script", "style"):
            self.skip = True
        if tag == "h1" and fields.get("class") == "title":
            self.capture = self.title
        if tag == "title":
            self.capture = self.document_title
        if tag == "td" and fields.get("class") == "num":
            self.capture = self.ids
        if tag == "td" and fields.get("class") in ("title", "author"):
            columns = self.subjects if fields["class"] == "title" else self.authors
            self.capture = []
            columns.append(self.capture)

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self.skip = False
        if tag in ("h1", "td", "title"):
            self.capture = None

    def handle_data(self, data: str) -> None:
        if self.skip or self.finished or not (value := data.strip()):
            return
        self.text.append(value)
        if self.capture is not None:
            self.capture.append(value)


def _parse(raw: bytes) -> _Page:
    page = _Page()
    page.feed(raw.decode("utf-8", errors="replace"))
    page.close()
    return page


STAMP = r"(\d{1,2} [A-Z][a-z]{2} \d{4}; \d{2}:\d{2}) UT\b"


def _publication_record(
    identifier: str,
    title: str,
    stamp: str,
    body: str,
    raw: bytes,
    *,
    index_only: bool,
    detail_method: str = "bounded HTTP GET",
) -> EventRecord:
    issued = datetime.strptime(stamp, "%d %b %Y; %H:%M").replace(tzinfo=UTC)
    return EventRecord(
        name=title,
        event_type="ATel",
        original={
            "publication_id": identifier,
            "body": body,
            "issued": issued.isoformat(),
        },
        provenance=[
            Provenance(
                evidence_id=f"atel:{identifier}",
                provider=PROVIDER,
                record_id=identifier,
                source_url=f"{BASE}/?read={identifier}",
                retrieved_at=datetime.now(UTC),
                field_locator="Telegram search index row"
                if index_only
                else "Telegram publication",
                extraction_method="public search form"
                if index_only
                else detail_method,
                response_sha256=hashlib.sha256(raw).hexdigest(),
            )
        ],
    )


class ATelProvider:
    limit = 5

    def __init__(
        self,
        policy: HttpPolicy,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        atelparser_python: Path | None = None,
    ) -> None:
        self.http = ArchiveHTTP(BASE, policy, transport=transport, accept_cookies=False)
        if atelparser_python is None and transport is None:
            with suppress(PackageNotFoundError):
                if version("atelParser") == "1.0.2":
                    atelparser_python = Path(sys.executable)
        self.atelparser_python = atelparser_python
        self._request_lock = asyncio.Lock()
        self._resume_at = float("-inf")

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.http.__aexit__(*args)

    async def _atelparser_detail(self, python: Path, identifier: str) -> bytes:
        policy = self.http.policy
        process = None
        # Give the optional dependency system paths, but no server credentials.
        child_env = {
            key: os.environ[key]
            for key in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR")
            if key in os.environ
        }
        try:
            async with asyncio.timeout(policy.total_seconds):
                process = await asyncio.create_subprocess_exec(
                    str(python),
                    "-I",
                    str(Path(__file__).with_name("atelparser_worker.py")),
                    identifier,
                    str(policy.max_bytes),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                    env=child_env,
                )
                output, _ = await process.communicate()
        except (OSError, TimeoutError) as exc:
            raise ValueError("Could not complete the atelParser detail request.") from exc
        finally:
            if process is not None and process.returncode is None:
                with suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
        if process.returncode != 0:
            raise ValueError("atelParser could not download the publication.")
        try:
            payload = json.loads(output)
            status = payload["status"]
            if type(status) is not int or not 100 <= status <= 599:
                raise ValueError("Invalid HTTP status.")
            retry_after = payload["retry_after"]
            if retry_after is not None and not isinstance(retry_after, str):
                raise ValueError("Invalid Retry-After header.")
            delay = _retry_after(retry_after, time())
            raw = base64.b64decode(payload["body"], validate=True)
            if len(raw) > policy.max_bytes:
                raise ValueError("Oversize response.")
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Invalid atelParser response.") from exc
        if status != 200:
            raise ArchiveHTTPError("http", 1, False, status=status, retry_after=delay)
        return raw

    async def _read_page(
        self, fields: dict[str, str], *, search: bool
    ) -> tuple[bytes, _Page]:
        async with self._request_lock:
            if monotonic() < self._resume_at:
                raise _ATelAccessPaused("ATel requests paused after an access restriction.")
            try:
                if search:
                    raw = (await self.http.post_form("/", fields)).body
                elif self.atelparser_python is not None:
                    raw = await self._atelparser_detail(self.atelparser_python, fields["read"])
                else:
                    raw = await self.http.get("/", fields)
            except ArchiveHTTPError as exc:
                if exc.status not in (401, 403, 429):
                    raise
                self._resume_at = monotonic() + max(
                    ACCESS_PAUSE_SECONDS, exc.retry_after or 0
                )
                raise _ATelAccessPaused(
                    f"ATel restricted access (HTTP {exc.status})."
                ) from exc
            page = _parse(raw)
            title = " ".join(" ".join(page.document_title).split())
            if title == DENIAL_TITLE or any(part == DENIAL_TITLE for part in page.text):
                self._resume_at = monotonic() + ACCESS_PAUSE_SECONDS
                raise _ATelAccessPaused(
                    "ATel returned its access-denial page with a successful HTTP status."
                )
            return raw, page

    async def _read_publication(
        self, identifier: str, *, expected_stamp: str | None = None
    ) -> EventRecord:
        raw, page = await self._read_page({"read": identifier}, search=False)
        body = " ".join(page.text)
        title = " ".join(page.title)
        stamp = re.search(rf"\bATel #{identifier};.{{0,12000}}?\bon {STAMP}", body)
        if not title or stamp is None or (
            expected_stamp is not None and stamp[1] != expected_stamp
        ):
            raise ValueError("Unrecognized ATel publication.")
        return _publication_record(
            identifier,
            title,
            stamp[1],
            body[stamp.end() :],
            raw,
            index_only=False,
            detail_method="atelParser 1.0.2 via bounded HTTPS"
            if self.atelparser_python is not None
            else "bounded HTTP GET",
        )

    async def search_events(
        self, window: TimeWindow | None, *, name: str | None, publication_id: int | None = None
    ) -> ArchiveQueryResult[EventRecord]:
        result = ArchiveQueryResult[EventRecord](
            request_id="atel-publication-search",
            query_limit=1 if publication_id is not None else self.limit,
            endpoint=BASE,
            outcome=ProviderOutcome(
                provider=PROVIDER,
                operation="search_events",
                query={
                    "name": name,
                    "publication_id": publication_id,
                    "window": window.model_dump(mode="json") if window else None,
                },
                status="unavailable",
            ),
        )
        if publication_id is not None:
            try:
                record = await self._read_publication(str(publication_id))
                issued = datetime.fromisoformat(str(record.original["issued"]))
            except (ArchiveHTTPError, ValueError) as exc:
                result.outcome.detail = str(exc)
                if isinstance(exc, _ATelAccessPaused):
                    result.outcome.retryable = False
                return result
            if window is None or window.start <= issued <= window.end:
                result.items.append(record)
            result.total_count = len(result.items)
            result.outcome.status = "ok" if result.items else "empty"
            return result

        fields = {
            "ListCriteria": "Recent",
            "ListTime": "All Telegrams",
            "KeySearch": "Yes" if name else "No",
            "Boolean": "All",
            "Keywords": name or "",
        }
        if window is not None:
            start, end = window.start.astimezone(UTC), window.end.astimezone(UTC)
            fields.update(
                ListCriteria="Archive",
                StartMonth=calendar.month_abbr[start.month],
                StartYear=str(start.year),
                EndMonth=calendar.month_abbr[end.month],
                EndYear=str(end.year),
            )
        try:
            index_raw, page = await self._read_page(fields, search=True)
            index_text = " ".join(page.text)
            count = re.search(r"\b(\d+) Selected of \d+ Telegrams\b", index_text)
            if count is None:
                raise ValueError("Unrecognized ATel search result.")
            total = int(count[1])
            if (
                not (len(page.ids) == len(page.subjects) == len(page.authors) == total)
                or len(set(page.ids)) != total
                or any(
                    not re.fullmatch(r"[0-9]{1,9}", identifier)
                    for identifier in page.ids
                )
            ):
                raise ValueError("ATel index count and identifiers disagree.")
            result.total_count = total
        except (ArchiveHTTPError, ValueError) as exc:
            result.outcome.detail = str(exc)
            if isinstance(exc, _ATelAccessPaused):
                result.outcome.retryable = False
            return result

        warnings = []
        details_denied = False
        rows = zip(page.ids, page.subjects, page.authors, strict=True)
        for identifier, heading, authors in rows:
            index_stamp = re.search(STAMP, " ".join(authors))
            title = " ".join(heading)
            if index_stamp is None or not title:
                warnings.append(f"ATel {identifier}: Unrecognized search index row.")
                continue
            try:
                record = _publication_record(
                    identifier,
                    title,
                    index_stamp[1],
                    "",
                    index_raw,
                    index_only=True,
                )
                issued = datetime.fromisoformat(str(record.original["issued"]))
            except ValueError:
                warnings.append(f"ATel {identifier}: Invalid publication time.")
                continue
            if window is not None and not window.start <= issued <= window.end:
                continue
            if len(result.items) >= self.limit:
                result.truncated = True
                break
            if details_denied:
                result.items.append(record)
                continue
            try:
                record = await self._read_publication(identifier, expected_stamp=index_stamp[1])
            except (ArchiveHTTPError, ValueError) as exc:
                warnings.append(f"ATel {identifier}: {exc}")
                details_denied = isinstance(exc, _ATelAccessPaused)
            result.items.append(record)
        result.warnings = tuple(warnings)
        result.outcome.status = (
            "partial"
            if warnings or result.truncated
            else ("ok" if result.items else "empty")
        )
        return result
