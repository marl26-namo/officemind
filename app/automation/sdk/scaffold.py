"""Write a new plugin folder a developer can fill in.

The folder has a valid manifest, a ``plugin.py`` with one working example action
and a short README. Adding it to ``integrations/plugins/`` makes its actions appear
in the node picker.

Plain Python, no Qt.
"""
from __future__ import annotations

from pathlib import Path

from .manifest import new_manifest

README = """# {name}

An OfficeMind integration. The app reads `manifest.json`, then calls
`run(action, config, context)` in `plugin.py` for each action.

* `config` holds the fields the person filled in.
* `context` holds the run data (`context["data"]`) and the connection secrets.
* Return a dict: `{{"output": ...}}`. Add `{{"status": "error", "error": "..."}}`
  to stop the workflow with a clear message.

Test it with:

    python -m app.automation.sdk check {folder}
"""

PLUGIN = '''"""The actions of the {name} integration."""


def run(action, config, context):
    """Do one action and return its output."""
    if action == "ping":
        return {{"output": {{"ok": True, "message": config.get("message", "pong")}}}}
    return {{"status": "error", "error": f"Unknown action {{action}}."}}
'''


def scaffold(folder: str | Path, plugin_id: str, name: str, *,
             description: str = "", action_key: str = "ping",
             action_name: str = "Ping", overwrite: bool = False) -> Path:
    """Create the plugin folder. Returns it; raises ``FileExistsError`` if it exists."""
    target = Path(folder)
    if target.exists() and any(target.iterdir()) and not overwrite:
        raise FileExistsError(f"{target} already has files.")
    target.mkdir(parents=True, exist_ok=True)
    manifest = new_manifest(plugin_id, name, description=description,
                            action_key=action_key, action_name=action_name)
    manifest["actions"][0]["fields"] = [
        {"name": "message", "label": "Message", "kind": "text", "help": "Text to return."}]
    import json
    (target / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (target / "plugin.py").write_text(
        PLUGIN.format(name=name), encoding="utf-8")
    (target / "README.md").write_text(
        README.format(name=name, folder=target.as_posix()), encoding="utf-8")
    return target
