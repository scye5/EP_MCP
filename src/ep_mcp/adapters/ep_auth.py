"""Process-local EP credentials. The MCP configuration and schemas carry no secrets."""

import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import quote, unquote_plus

from pydantic import SecretStr


class InvalidLocalEPSecret(ValueError):
    """A safe error for an unusable process-local secret or expiry."""


@dataclass(frozen=True)
class EPCredential:
    token: SecretStr = field(repr=False)
    expires_at: datetime | None = None
    account_id: int | None = field(default=None, repr=False)
    binding_permissions: frozenset[str] | None = None

    def __post_init__(self) -> None:
        token = self.token.get_secret_value()
        if not 0 < len(token) <= 8192 or not all("!" <= c <= "~" for c in token):
            raise InvalidLocalEPSecret("Invalid local TDIC token format.")
        if self.expires_at is not None and self.expires_at.utcoffset() is None:
            raise InvalidLocalEPSecret(
                "TDIC expiry requires a timezone-aware timestamp."
            )

    def is_present_in(self, serialized: str) -> bool:
        """Detect literal, JSON-escaped and URL-encoded reflections."""
        token = self.token.get_secret_value()
        return contains_ep_token(serialized, token)


def contains_ep_token(serialized: str, token: str) -> bool:
    escaped = json.dumps(token)[1:-1]
    return (
        escaped in serialized
        or quote(token, safe="") in serialized
        or token in unquote_plus(serialized)
    )


def take_ep_credential(*, discard: bool = False) -> EPCredential | None:
    """Consume environment credentials even when a local login takes precedence."""
    token = os.environ.pop("EP_TDIC_TOKEN", None)
    expires = os.environ.pop("EP_TDIC_TOKEN_EXPIRES_AT", None)
    if discard or not token:
        return None
    try:
        expiry = datetime.fromisoformat(expires) if expires else None
        if expiry is not None and expiry.utcoffset() is not None:
            expiry = expiry.astimezone(UTC)
        return EPCredential(SecretStr(token), expiry)
    except (ValueError, OverflowError):
        raise InvalidLocalEPSecret("Invalid local TDIC credential or expiry.") from None
