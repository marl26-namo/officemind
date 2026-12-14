"""The manifest of an integration: what it is and what it can do.

A developer writes one ``manifest.json`` next to ``plugin.py``::

    {
      "id": "acme_crm",
      "name": "Acme CRM",
      "version": "1.0.0",
      "description": "Find and update customers in Acme CRM.",
      "author": "Acme",
      "auth": "api_key",
      "actions": [
        {"key": "find_customer", "name": "Find customer",
         "description": "Find a customer by email.",
         "fields": [{"name": "email", "label": "Email", "kind": "text"}]}
      ],
      "nodes": []
    }

The manifest is data only. ``plugin.py`` has one function::

    def run(action, config, context):
        return {"ok": True}

Plain Python, no Qt.
"""
from __future__ import annotations

import re

ID = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
ACTION = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
AUTH = ("none", "api_key", "oauth2", "basic")
FIELD_KINDS = ("text", "textarea", "number", "boolean", "select", "secret")


def validate_manifest(data) -> list[str]:
    """Every problem with this manifest. An empty list means it is ready."""
    problems: list[str] = []
    if not isinstance(data, dict):
        return ["The manifest is not a JSON object."]
    plugin_id = str(data.get("id") or "")
    if not ID.match(plugin_id):
        problems.append("id must be lowercase letters, numbers and _ (2-41 characters).")
    if not str(data.get("name") or "").strip():
        problems.append("name is missing.")
    if not str(data.get("version") or "").strip():
        problems.append("version is missing (for example 1.0.0).")
    auth = str(data.get("auth") or "none")
    if auth not in AUTH:
        problems.append(f"auth must be one of {', '.join(AUTH)}.")
    actions = data.get("actions")
    if not isinstance(actions, list) or not actions:
        problems.append("actions must be a list with at least one action.")
        actions = []
    seen = set()
    for index, action in enumerate(actions):
        label = f"actions[{index}]"
        if not isinstance(action, dict):
            problems.append(f"{label} is not an object.")
            continue
        key = str(action.get("key") or "")
        if not ACTION.match(key):
            problems.append(f"{label}.key must be lowercase letters, numbers and _.")
        elif key in seen:
            problems.append(f"{label}.key {key!r} is used twice.")
        seen.add(key)
        if not str(action.get("name") or "").strip():
            problems.append(f"{label}.name is missing.")
        fields = action.get("fields") or []
        if not isinstance(fields, list):
            problems.append(f"{label}.fields must be a list.")
            continue
        for field in fields:
            if not isinstance(field, dict) or not str(field.get("name") or "").strip():
                problems.append(f"{label}.fields has an entry without a name.")
            elif str(field.get("kind") or "text") not in FIELD_KINDS:
                problems.append(f"{label}.fields.{field.get('name')}: unknown kind "
                                f"{field.get('kind')!r}.")
    nodes = data.get("nodes") or []
    if not isinstance(nodes, list):
        problems.append("nodes must be a list.")
    else:
        for node in nodes:
            if not isinstance(node, dict) or not str(node.get("type") or "").strip():
                problems.append("Every node needs a type.")
    return problems


def normalize_manifest(data: dict) -> dict:
    """A manifest with every optional field filled in, or ``ValueError``."""
    problems = validate_manifest(data)
    if problems:
        raise ValueError("; ".join(problems))
    manifest = dict(data)
    manifest.setdefault("description", "")
    manifest.setdefault("author", "")
    manifest.setdefault("auth", "none")
    manifest.setdefault("nodes", [])
    manifest["actions"] = [{**action, "description": action.get("description", ""),
                            "fields": list(action.get("fields") or [])}
                           for action in manifest["actions"]]
    return manifest


def new_manifest(plugin_id: str, name: str, *, description: str = "",
                 auth: str = "none", action_key: str = "run",
                 action_name: str = "Run") -> dict:
    """A small valid manifest to start from."""
    return normalize_manifest({
        "id": plugin_id, "name": name, "version": "1.0.0",
        "description": description, "auth": auth,
        "actions": [{"key": action_key, "name": action_name,
                     "description": "", "fields": []}]})
