"""Check a workflow's format with the command-line tool before the app saves it.

The AI builds a flow in memory. This module writes it as plain JSON to a
temporary file and asks ``tools/workflow_file.py check`` to read it back, so the
file the person gets has the same shape as any other workflow. When the helper
is not available (a packaged build), the same check runs in-process.

Plain Python, no Qt.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from . import flows

TOOL = Path(__file__).resolve().parents[2] / "tools" / "workflow_file.py"


def verify(flow: dict) -> tuple[bool, str]:
    """``(True, report)`` when the workflow file is valid; never raises for a bad flow."""
    try:
        flows.validate(flow)
    except (ValueError, KeyError, TypeError) as exc:
        return False, str(exc)
    if not TOOL.is_file():
        return True, "checked in the app"
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    try:
        with handle:
            json.dump(flow, handle)
        done = subprocess.run([sys.executable, str(TOOL), "check", handle.name],
                              capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        return True, f"checked in the app ({exc})"
    finally:
        Path(handle.name).unlink(missing_ok=True)
    output = (done.stdout or done.stderr or "").strip()
    return done.returncode == 0, output


__all__ = ["TOOL", "verify"]
