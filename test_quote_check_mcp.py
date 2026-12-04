import asyncio
import importlib.util
import sys
import unittest
from pathlib import Path

from rwa_quote_check import compare, load_evidence, lookup


@unittest.skipUnless(importlib.util.find_spec("mcp"), "optional MCP SDK is not installed")
class QuoteCheckMcpTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_tool_matches_the_cli_rules(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        server = Path(__file__).with_name("quote_check_mcp.py")
        params = StdioServerParameters(command=sys.executable, args=["-B", str(server)])
        evidence = load_evidence()
        requests = [
            ({"first": "CGO", "second": "PAXG"}, compare(evidence, "official-rwa", "CGO", "PAXG")),
            ({"first": "NVDA"}, lookup(evidence, "official-rwa", "NVDA")),
            (
                {"first": "PAXG", "second": "XAUt", "snapshot": "keyless-gold"},
                compare(evidence, "keyless-gold", "PAXG", "XAUt"),
            ),
        ]
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await asyncio.wait_for(session.initialize(), 10)
                tools = (await session.list_tools()).tools
                self.assertEqual([t.name for t in tools], ["check_rwa_quotes"])
                self.assertTrue(tools[0].annotations.readOnlyHint)
                for args, expected in requests:
                    with self.subTest(args=args):
                        result = await asyncio.wait_for(session.call_tool("check_rwa_quotes", args), 10)
                        self.assertFalse(result.isError)
                        self.assertEqual(result.structuredContent, expected)
