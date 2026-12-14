"""Command line for integration developers.

    python -m app.automation.sdk check <folder>
    python -m app.automation.sdk new <folder> <id> <name>
"""
from __future__ import annotations

import sys
from pathlib import Path

from .loader import PluginCatalog, PluginError, load_plugin
from .scaffold import scaffold


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print(__doc__)
        return 2
    command = args[0]
    if command == "check" and len(args) >= 2:
        try:
            plugin = load_plugin(args[1])
        except PluginError as exc:
            print(f"FAILED: {exc}")
            for problem in exc.problems:
                print(f"  - {problem}")
            return 1
        print(f"OK: {plugin.name} ({plugin.id}) v{plugin.manifest['version']}")
        for action in plugin.actions():
            print(f"  - {action['key']}: {action['name']}")
        return 0
    if command == "new" and len(args) >= 4:
        folder = scaffold(args[1], args[2], args[3])
        print(f"Created {folder}")
        print("Edit manifest.json and plugin.py, then run: "
              f"python -m app.automation.sdk check {folder}")
        return 0
    if command == "actions" and len(args) >= 2:
        catalog = PluginCatalog().discover(args[1])
        for action in catalog.actions():
            print(f"{action['key']}: {action['description'] or action['name']}")
        for problem in catalog.problems:
            print(f"PROBLEM: {problem}")
        return 0 if not catalog.problems else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
