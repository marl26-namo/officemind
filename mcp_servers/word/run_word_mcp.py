#!/usr/bin/env python3
"""Start the OfficeMind Word MCP server (stdio).

AI clients (Claude Desktop, Cursor, ...) launch this file; OfficeMind writes
the command into their MCP configuration from the *MCP Servers* tab.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]  # project root, so `mcp_servers.common` is importable
for path in (str(ROOT), str(HERE)):
    if path not in sys.path:
        sys.path.insert(0, path)

from word_document_server.main import run_server  # noqa: E402

if __name__ == "__main__":
    run_server()
