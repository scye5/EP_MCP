"""MCP registration for the positional association service."""

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import ConfigDict

from ep_mcp.adapters.providers import CatalogueProvider
from ep_mcp.models.archive import ArchiveQueryResult, Counterpart
from ep_mcp.models.observation import Observation
from ep_mcp.services.association import (
    AssociationResult,
    BackgroundDensity,
    SearchPolicy,
    associate,
)


class CatalogueQueryOutput(ArchiveQueryResult[Counterpart]):
    """Publish the serialized schema, including derived query completeness fields."""

    model_config = ConfigDict(json_schema_mode_override="serialization")


class AssociationToolResult(AssociationResult):
    """Structured result returned to the MCP client."""

    queries: list[CatalogueQueryOutput]  # type: ignore[assignment]


def register_association(
    server: FastMCP,
    *,
    simbad: CatalogueProvider,
    ned: CatalogueProvider,
    gaia: CatalogueProvider,
) -> None:
    """Register the tool with providers whose lifecycle is owned by the caller."""

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
    async def search_catalog_counterparts(
        observation: Observation,
        search: SearchPolicy,
        background: BackgroundDensity | None = None,
    ) -> AssociationToolResult:
        """Rank positional hypotheses for a normalized, processed EP observation."""
        result = await associate(
            observation,
            simbad=simbad,
            ned=ned,
            gaia=gaia,
            search=search,
            background=background,
        )
        return AssociationToolResult.model_validate(result.model_dump())
