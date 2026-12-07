"""Location of the folder shared by OfficeMind and the MCP server processes."""
from __future__ import annotations

import os
from pathlib import Path


def mcp_home(home: str | os.PathLike | None = None) -> Path:
    """Return the shared MCP folder.

    OfficeMind passes ``OFFICEMIND_MCP_HOME`` to every server it configures, so
    both sides always agree on the folder. The fallback only matters when a
    server is started by hand.
    """
    if home:
        return Path(home)
    env = os.environ.get("OFFICEMIND_MCP_HOME")
    if env:
        return Path(env)
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        return Path(base) / "OfficeMind" / "mcp"
    return Path.home() / ".officemind" / "mcp"


def atomic_write_text(path: Path, text: str) -> None:
    """Write ``text`` so readers never see a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
