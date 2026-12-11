"""Live proof of MCP discovery: starts every server and prints its tools.

Run:  uv run python -m backend.mcp_client.inspect [--call analytics.filter_students '{"subject":"Physics","below_pct":40}']
"""

from __future__ import annotations

import argparse
import asyncio
import json

from backend.mcp_client.hub import MCPHub


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--call", nargs=2, metavar=("SERVER.TOOL", "JSON_ARGS"))
    args = parser.parse_args()

    async with MCPHub() as hub:
        for server in hub.status()["servers"]:
            print(f"\n[{server['name']}] {server.get('title', '')} - {server['status']} "
                  f"(protocol {server.get('protocol_version', '?')}, transport stdio)")
            for tool in server["tools"]:
                print(f"   - {tool['name']}: {tool['description']}")
        if args.call:
            server, tool = args.call[0].split(".", 1)
            result = await hub.call(server, tool, json.loads(args.call[1]))
            print(f"\nCALL {server}.{tool} -> ok={result.ok} in {result.duration_ms} ms")
            print(result.summary)
            if result.structured:
                print(json.dumps(result.structured.get("data", {}), indent=2, default=str)[:3000])


if __name__ == "__main__":
    asyncio.run(main())
