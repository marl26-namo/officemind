"""Load integration plugins from a folder.

Each plugin is one folder::

    integrations/plugins/acme_crm/
    ├── manifest.json
    └── plugin.py          # def run(action, config, context): ...

A broken plugin is skipped and its problem is saved, so one bad folder never stops
the app. A good plugin shows its actions in the node picker as
``Acme CRM · Find customer``.

Plain Python, no Qt.
"""
from __future__ import annotations

import importlib.util
import json
from dataclasses import dataclass, field
from pathlib import Path

from .manifest import normalize_manifest, validate_manifest


class PluginError(ValueError):
    """The plugin folder is not valid."""

    def __init__(self, message: str, problems: list[str] | None = None):
        super().__init__(message)
        self.problems = list(problems or [message])


@dataclass
class Plugin:
    """One loaded integration."""

    folder: Path
    manifest: dict
    module: object = None
    problems: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return str(self.manifest.get("id") or "")

    @property
    def name(self) -> str:
        return str(self.manifest.get("name") or self.id)

    def actions(self) -> list[dict]:
        """The actions in a shape the node picker can use."""
        return [{"key": f"{self.id}.{a['key']}", "action": a["key"],
                 "name": a.get("name") or a["key"], "title": f"{self.name} · {a['name']}",
                 "description": a.get("description") or "",
                 "fields": list(a.get("fields") or []),
                 "auth": self.manifest.get("auth", "none")}
                for a in self.manifest.get("actions") or []]

    def node_specs(self) -> list[dict]:
        """Contributed node kinds, with the plugin id added to each type."""
        out = []
        for node in self.manifest.get("nodes") or []:
            item = dict(node)
            item["type"] = f"{self.id}.{node['type']}"
            item["plugin"] = self.id
            out.append(item)
        return out

    def run(self, action: str, config: dict | None = None,
            context: dict | None = None) -> dict:
        """Call the plugin's ``run`` for one action."""
        runner = getattr(self.module, "run", None)
        if not callable(runner):
            raise PluginError(f"{self.name} has no run(action, config, context) function.")
        known = {a["key"] for a in self.manifest.get("actions") or []}
        short = action.split(".", 1)[-1]
        if short not in known:
            raise PluginError(f"{self.name} has no action {short!r}.")
        result = runner(short, dict(config or {}), dict(context or {}))
        if not isinstance(result, dict):
            return {"output": result}
        return result


def load_plugin(folder: str | Path) -> Plugin:
    """Read one plugin folder. Raises :class:`PluginError` when it is not valid."""
    folder = Path(folder)
    manifest_path = folder / "manifest.json"
    if not manifest_path.is_file():
        raise PluginError(f"{folder.name}: manifest.json is missing.")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PluginError(f"{folder.name}: manifest.json cannot be read ({exc}).") from exc
    problems = validate_manifest(data)
    if problems:
        raise PluginError(f"{folder.name}: {problems[0]}", problems)
    manifest = normalize_manifest(data)
    plugin = Plugin(folder=folder, manifest=manifest)
    code = folder / "plugin.py"
    if code.is_file():
        spec = importlib.util.spec_from_file_location(f"officemind_plugin_{manifest['id']}",
                                                      code)
        if spec is None or spec.loader is None:
            raise PluginError(f"{folder.name}: plugin.py cannot be loaded.")
        module = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(module)
        except Exception as exc:              # noqa: BLE001 - shown as a problem
            raise PluginError(f"{folder.name}: plugin.py failed ({exc}).") from exc
        plugin.module = module
    elif manifest.get("actions"):
        plugin.problems.append("plugin.py is missing, so its actions cannot run.")
    return plugin


class PluginCatalog:
    """Every plugin in one folder, with the problems of the ones that failed."""

    def __init__(self, folder: str | Path | None = None):
        self.folder = Path(folder) if folder else None
        self.plugins: list[Plugin] = []
        self.problems: list[str] = []

    def discover(self, folder: str | Path | None = None) -> "PluginCatalog":
        target = Path(folder) if folder is not None else self.folder
        self.folder = target
        self.plugins, self.problems = [], []
        if target is None or not target.is_dir():
            return self
        for child in sorted(target.iterdir()):
            if not child.is_dir() or child.name.startswith("."):
                continue
            try:
                plugin = load_plugin(child)
            except PluginError as exc:
                self.problems.append(str(exc))
                continue
            self.plugins.append(plugin)
            self.problems.extend(plugin.problems)
        return self

    def actions(self) -> list[dict]:
        return [action for plugin in self.plugins for action in plugin.actions()]

    def by_id(self, plugin_id: str) -> Plugin | None:
        return next((p for p in self.plugins if p.id == plugin_id), None)

    def run(self, key: str, config: dict | None = None,
            context: dict | None = None) -> dict:
        """Run ``plugin_id.action`` (or a bare action of the only plugin)."""
        plugin_id, _, action = key.partition(".")
        plugin = self.by_id(plugin_id) if action else (
            self.plugins[0] if len(self.plugins) == 1 else None)
        if plugin is None:
            raise PluginError(f"No plugin runs {key!r}.")
        return plugin.run(action or plugin_id, config, context)
