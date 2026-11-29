"""stdio entry point: Claude Desktop starts this process and talks MCP over its stdin/stdout."""

import anyio
from mcp.server.stdio import stdio_server

from pagerless.mcpserver import build


async def main() -> None:
    server = build()
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    anyio.run(main)
