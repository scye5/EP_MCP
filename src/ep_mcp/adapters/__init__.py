"""Provider boundary for normalized candidate snapshots."""

from typing import Protocol

from ep_mcp.models import Candidate, ProviderOutcome


class CandidateProvider(Protocol):
    """Internal retrieval interface pending authorized upstream mapping."""

    async def get_candidate(
        self, provider_id: str
    ) -> tuple[Candidate | None, ProviderOutcome]: ...
