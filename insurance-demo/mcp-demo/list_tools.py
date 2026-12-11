"""Start server.py over stdio, list its tools, call one, and print the results. Run it from this folder.

    /tmp/mcp-venv/bin/python list_tools.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = Path(__file__).resolve().parent


async def main() -> None:
    params = StdioServerParameters(command=sys.executable, args=[str(HERE / "server.py")], env=dict(os.environ))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            print(f"{len(tools)} tool(s) exposed:")
            for tool in tools:
                print(f"  - {tool.name}: {tool.description[:90]}")
            result = await session.call_tool("lookup_claim", {"claim_id": "CLM-50021"})
            print("\nlookup_claim('CLM-50021') ->")
            payload = result.structured_content or [c.text for c in result.content]
            print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
