"""Environment variables and credential management for workflows.

A workflow uses ``{{env.API_URL}}`` in any setting. The value comes from here, not
from the ``.flow`` file, so the same workflow can run in a test and a live
environment.

Two kinds of value:

* **variable** – a normal value such as a URL or a team name; shown in the list.
* **secret** – an API key or password; kept in its own encrypted record and shown
  as ``••••``. A run gets the real value.

Plain Python, no Qt.
"""
from __future__ import annotations

import re

from ...services.datastore import RecordStore, now_iso

NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_USE = re.compile(r"\{\{\s*env\.([A-Za-z][A-Za-z0-9_]*)\s*\}\}")


class EnvironmentError(ValueError):
    """The name or the value is not valid."""


class Environment:
    def __init__(self, workspace):
        self.workspace = workspace
        self.secrets = RecordStore(workspace, "secrets")
        self._memory: dict[str, dict] = {}

    # -- reading the file ------------------------------------------------
    def _variables(self) -> dict:
        if self.workspace is None:
            return self._memory
        data = self.workspace.read_json("settings/environment.json", {}) or {}
        variables = data.get("variables") if isinstance(data, dict) else {}
        return variables if isinstance(variables, dict) else {}

    def _save(self, variables: dict) -> None:
        if self.workspace is None:
            self._memory = variables
            return
        self.workspace.write_json("settings/environment.json", {"variables": variables})

    # -- writing ---------------------------------------------------------
    def set(self, name: str, value: str, *, secret: bool = False) -> dict:
        name = str(name or "").strip()
        if not NAME.match(name):
            raise EnvironmentError("Use a name of letters, numbers and _ (for example API_URL).")
        value = "" if value is None else str(value)
        if secret:
            self.secrets.put({"id": f"env_{name}", "name": name, "value": value,
                              "created": now_iso()})
        else:
            self.secrets.delete(f"env_{name}")
        variables = self._variables()
        variables[name] = {"secret": bool(secret), "value": "" if secret else value,
                           "modified": now_iso()}
        self._save(variables)
        return self.describe(name)

    def delete(self, name: str) -> None:
        variables = self._variables()
        variables.pop(name, None)
        self.secrets.delete(f"env_{name}")
        self._save(variables)

    # -- reading ---------------------------------------------------------
    def get(self, name: str, default: str = "") -> str:
        meta = self._variables().get(name)
        if not isinstance(meta, dict):
            return default
        if meta.get("secret"):
            record = self.secrets.get(f"env_{name}") or {}
            return str(record.get("value") or default)
        return str(meta.get("value") or default)

    def describe(self, name: str) -> dict:
        meta = self._variables().get(name) or {}
        return {"name": name, "secret": bool(meta.get("secret")),
                "value": "••••" if meta.get("secret") else str(meta.get("value") or ""),
                "modified": str(meta.get("modified") or "")}

    def all(self, *, masked: bool = True) -> list[dict]:
        rows = []
        for name, meta in sorted(self._variables().items()):
            hidden = bool((meta or {}).get("secret"))
            rows.append({"name": name, "secret": hidden,
                         "value": "••••" if hidden and masked
                         else (self.get(name) if hidden else str((meta or {}).get("value") or "")),
                         "modified": str((meta or {}).get("modified") or "")})
        return rows

    def run_values(self) -> dict[str, str]:
        """Every value with its real text, for one run (secrets included)."""
        return {name: self.get(name) for name in self._variables()}

    def resolve(self, text: str) -> str:
        """Replace ``{{env.NAME}}`` in one setting with its value."""
        if not isinstance(text, str):
            return text
        return _USE.sub(lambda m: self.get(m.group(1), ""), text)

    def missing(self, text: str) -> list[str]:
        """Names used in ``text`` that have no value yet."""
        if not isinstance(text, str):
            return []
        return sorted({n for n in _USE.findall(text) if n not in self._variables()})
