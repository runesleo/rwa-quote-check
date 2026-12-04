"""A local read-only MCP entry point for the same CMC quote replay."""
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from rwa_quote_check import compare, load_evidence, lookup

server = FastMCP("CMC RWA Quote Check")


@server.tool(structured_output=True, annotations=ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False,
))
def check_rwa_quotes(
    first: str,
    second: str | None = None,
    snapshot: Literal["official-rwa", "keyless-gold"] = "official-rwa",
) -> dict[str, Any]:
    """Resolve one CMC ticker/ID or compare two token quotes in a recorded USD snapshot.

    'official-rwa' contains the CGO/PAXG unit trap and two NVDA matches.
    'keyless-gold' contains the timed PAXG/XAUt replay. Use exact CMC IDs when
    a ticker is ambiguous. The result includes conditions and source evidence.
    A null dispersion is unavailable in this snapshot.
    """
    evidence = load_evidence()
    if second is None:
        return lookup(evidence, snapshot, first)
    return compare(evidence, snapshot, first, second)


if __name__ == "__main__":
    server.run(transport="stdio")
