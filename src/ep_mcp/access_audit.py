"""Minimal, pseudonymous audit records for personal TDIC access."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from uuid import uuid4

from ep_mcp.config import ConfigurationError

LOGGER = logging.getLogger(__name__)
AUDIT_KEY_BYTES = 32


class _AuditFile(RotatingFileHandler):
    def handleError(self, record: logging.LogRecord) -> None:
        # Avoid logging an I/O traceback or the handler's internal paths.
        raise OSError("TDIC audit file write failed.")


def _audit_key(directory: Path) -> bytes:
    path = directory / "identity.key"
    flags = os.O_NOFOLLOW if hasattr(os, "O_NOFOLLOW") else 0
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | flags, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(secrets.token_bytes(AUDIT_KEY_BYTES))
    with os.fdopen(os.open(path, os.O_RDONLY | flags), "rb") as stream:
        key = stream.read(AUDIT_KEY_BYTES + 1)
    if len(key) != AUDIT_KEY_BYTES:
        raise ValueError("Invalid audit identity key.")
    return key


class AccessAudit:
    def __init__(self, directory: Path | None):
        self._file: _AuditFile | None = None
        try:
            self._key = _audit_key(directory) if directory is not None else secrets.token_bytes(AUDIT_KEY_BYTES)
            if directory is not None:
                self._file = _AuditFile(
                    directory / "access.jsonl", maxBytes=10 * 1024 * 1024,
                    backupCount=5, encoding="utf-8",
                )
        except (OSError, ValueError):
            raise ConfigurationError("Cannot initialize the TDIC access audit.") from None

    def session(self, account_id: int) -> AuditSession:
        actor = hmac.new(self._key, str(account_id).encode("ascii"), hashlib.sha256).hexdigest()[:32]
        return AuditSession(self, actor, uuid4().hex)

    def record(
        self, event: str, *, session: AuditSession | None = None,
        operation: str | None = None, outcome: str | None = None,
        http_status: int | None = None,
    ) -> None:
        data = {"time": datetime.now(UTC).isoformat(), "event": event}
        fields: dict[str, str | int] = {}
        if session is not None:
            fields.update(actor=session.actor, binding=session.binding)
        if operation is not None:
            fields["operation"] = operation
        if outcome is not None:
            fields["outcome"] = outcome
        if http_status is not None:
            fields["http_status"] = http_status
        if self._file is not None:
            record = LOGGER.makeRecord(
                LOGGER.name, logging.INFO, "", 0, json.dumps({**data, **fields}), (), None,
            )
            try:
                self._file.handle(record)
                return
            except OSError:
                LOGGER.error("tdic_audit_file_unavailable")
        LOGGER.info(event, extra=fields)

    def close(self) -> None:
        if self._file is not None:
            self._file.close()


@dataclass(frozen=True)
class AuditSession:
    trail: AccessAudit
    actor: str
    binding: str

    def record(self, event: str, *, operation: str, outcome: str) -> None:
        self.trail.record(event, session=self, operation=operation, outcome=outcome)
