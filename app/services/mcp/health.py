"""Check that the Python an AI client will launch can run a bundled server."""
from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass

from .registry import ServerSpec, python_command

_PROBE = r"""
import importlib.util, sys
missing = []
for name in sys.argv[1:]:
    try:
        ok = importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        ok = False
    if not ok:
        missing.append(name)
print(",".join(missing))
"""

_INSTALL_NAMES = {"docx": "python-docx", "win32com.client": "pywin32"}


@dataclass
class Health:
    python: str
    python_ok: bool
    missing: list[str]
    error: str = ""

    @property
    def ready(self) -> bool:
        return self.python_ok and not self.missing

    def install_command(self, spec: ServerSpec) -> str:
        return f'"{self.python}" -m pip install -r "{spec.launcher_path.parent / "requirements.txt"}"'


def check_server(spec: ServerSpec, python: str | None = None, timeout: float = 20.0) -> Health:
    python = python or python_command()
    modules = [m for m in spec.imports if m != "win32com.client" or sys.platform == "win32"]
    try:
        # -I: do not pick up code from the current directory.
        result = subprocess.run([python, "-I", "-c", _PROBE, *modules],
                                capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return Health(python, False, [], f"Could not run {python}: {exc}")
    if result.returncode != 0:
        return Health(python, False, [], (result.stderr or "Python check failed").strip()[-300:])
    missing = [m for m in result.stdout.strip().split(",") if m]
    return Health(python, True, [_INSTALL_NAMES.get(m, m) for m in missing])
