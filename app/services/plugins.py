"""Local plugin registry and JSON-line subprocess runtime."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from .packages import PackageError, PackageManager


PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
SUPPORTED_PERMISSIONS = {
    "documents.read",
    "documents.write",
    "filesystem.read",
    "filesystem.write",
    "network",
    "host.automation",
}
MAX_ARCHIVE_FILES = 1000
MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
MAX_MESSAGE_BYTES = 1024 * 1024
MAX_RUNTIME_SECONDS = 30


class PluginError(Exception):
    """A validation, lifecycle, permission, or runtime error for a plugin."""


@dataclass(frozen=True)
class PluginManifest:
    plugin_id: str
    name: str
    version: str
    description: str
    author: str
    runtime: str
    entrypoint: str | dict[str, str]
    target_apps: tuple[str, ...]
    permissions: tuple[str, ...]

    @classmethod
    def from_dict(cls, data: Any) -> "PluginManifest":
        if not isinstance(data, dict):
            raise PluginError("plugin.json must contain a JSON object.")

        plugin_id = data.get("id")
        if not isinstance(plugin_id, str) or not PLUGIN_ID.fullmatch(plugin_id):
            raise PluginError("Plugin id must be 2-64 lowercase letters, digits, dots, underscores or hyphens.")

        for field in ("name", "version"):
            if not isinstance(data.get(field), str) or not data[field].strip():
                raise PluginError(f"Plugin manifest requires a non-empty '{field}'.")

        runtime = data.get("runtime")
        if runtime not in {"python", "javascript", "hybrid"}:
            raise PluginError("Plugin runtime must be 'python', 'javascript', or 'hybrid'.")
        entrypoint = data.get("entrypoint")
        if runtime == "hybrid":
            if (not isinstance(entrypoint, dict)
                    or set(entrypoint) != {"python", "javascript"}):
                raise PluginError("Hybrid plugins require Python and JavaScript entrypoints.")
            entrypoints = entrypoint.values()
        else:
            if not isinstance(entrypoint, str):
                raise PluginError("Plugin entrypoint must be a relative file path.")
            entrypoints = (entrypoint,)
        for path in entrypoints:
            _validate_relative_path(path)

        targets = data.get("target_apps", [])
        permissions = data.get("permissions", [])
        if not isinstance(targets, list) or not all(
                isinstance(item, str) and item.strip() for item in targets):
            raise PluginError("'target_apps' must be a list of non-empty application ids.")
        if not isinstance(permissions, list) or not all(
                isinstance(item, str) for item in permissions):
            raise PluginError("'permissions' must be a list of permission ids.")
        unknown = set(permissions) - SUPPORTED_PERMISSIONS
        if unknown:
            raise PluginError(f"Unsupported plugin permission(s): {', '.join(sorted(unknown))}.")

        return cls(
            plugin_id=plugin_id,
            name=data["name"].strip(),
            version=data["version"].strip(),
            description=str(data.get("description", "")).strip(),
            author=str(data.get("author", "")).strip(),
            runtime=runtime,
            entrypoint=entrypoint,
            target_apps=tuple(targets),
            permissions=tuple(sorted(set(permissions))),
        )


@dataclass(frozen=True)
class InstalledPlugin:
    manifest: PluginManifest
    path: Path
    enabled: bool
    granted_permissions: tuple[str, ...]


def _validate_relative_path(value: Any) -> None:
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise PluginError("Plugin entrypoints must be safe, relative POSIX paths.")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise PluginError("Plugin entrypoints must not escape the plugin directory.")


class PluginRegistry:
    """Install and run explicitly enabled plugins from user-writable storage.

    Plugins run in separate processes, but this is not an OS security sandbox:
    installed code still has the current user's operating-system permissions.
    """

    def __init__(self, root: Path, trusted_signers: dict[str, bytes] | None = None):
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._state_path = self.root / "state.json"
        self._packages = PackageManager(trusted_signers=trusted_signers)

    def list_plugins(self) -> list[InstalledPlugin]:
        state = self._read_state()
        plugins = []
        for path in sorted(self.root.iterdir()):
            if not path.is_dir() or path.name.startswith("."):
                continue
            if path.is_symlink():
                raise PluginError(f"Plugin directory '{path.name}' must not be a symbolic link.")
            manifest = self._read_manifest(path)
            if manifest.plugin_id != path.name:
                raise PluginError(f"Plugin folder '{path.name}' does not match its manifest id.")
            record = state.get(manifest.plugin_id, {})
            granted = tuple(record.get("granted_permissions", []))
            plugins.append(InstalledPlugin(
                manifest, path, bool(record.get("enabled", False)), granted,
            ))
        return plugins

    def install_archive(self, archive: Path) -> InstalledPlugin:
        archive = Path(archive)
        if not zipfile.is_zipfile(archive):
            raise PluginError("Select a valid .ofmplugin package.")

        staging = Path(tempfile.mkdtemp(prefix=".install-", dir=self.root))
        backup: Path | None = None
        try:
            package_info = None
            if archive.suffix.lower() == ".ofmplugin":
                with zipfile.ZipFile(archive) as package:
                    entries = package.infolist()
                    if len(entries) > MAX_ARCHIVE_FILES:
                        raise PluginError("Plugin package contains too many files.")
                    if sum(entry.file_size for entry in entries) > MAX_ARCHIVE_BYTES:
                        raise PluginError("Plugin package exceeds the 50 MB unpacked size limit.")
                package_info = self._packages.validate(archive)
                self._packages.extract(archive, staging)
                if not package_info.get("metadata", {}).get("plugin_id"):
                    raise PluginError("Plugin package manifest is missing its plugin id.")
            else:
                with zipfile.ZipFile(archive) as package:
                    entries = package.infolist()
                    if len(entries) > MAX_ARCHIVE_FILES:
                        raise PluginError("Plugin archive contains too many files.")
                    total_size = sum(entry.file_size for entry in entries)
                    if total_size > MAX_ARCHIVE_BYTES:
                        raise PluginError("Plugin archive exceeds the 50 MB unpacked size limit.")
                    for entry in entries:
                        relative = entry.filename
                        if not relative or "\\" in relative or ":" in relative:
                            raise PluginError("Plugin archive contains an unsafe path.")
                        posix_path = PurePosixPath(relative)
                        if posix_path.is_absolute() or any(
                                part in {"", ".", ".."} for part in posix_path.parts):
                            raise PluginError("Plugin archive contains a path outside its root.")
                        mode = entry.external_attr >> 16
                        if mode & 0o170000 == 0o120000:
                            raise PluginError("Plugin archives may not contain symbolic links.")
                        target = staging.joinpath(*posix_path.parts)
                        resolved = target.resolve()
                        if staging not in resolved.parents and resolved != staging:
                            raise PluginError("Plugin archive contains a path outside its root.")
                        if entry.is_dir():
                            target.mkdir(parents=True, exist_ok=True)
                            continue
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with package.open(entry) as source, target.open("xb") as destination:
                            shutil.copyfileobj(source, destination)

            manifest = self._read_manifest(staging)
            if package_info and package_info["metadata"].get("plugin_id") != manifest.plugin_id:
                raise PluginError("Package plugin id does not match plugin.json.")
            if package_info and set(
                    package_info["security"].get("permissions", [])) != set(manifest.permissions):
                raise PluginError("Package permissions do not match the plugin manifest.")
            for entrypoint in _entrypoint_values(manifest):
                if not (staging / entrypoint).is_file():
                    raise PluginError(f"Plugin entrypoint '{entrypoint}' was not found.")
            destination = self.root / manifest.plugin_id
            state = self._read_state()
            if destination.exists():
                backup = self.root / f".backup-{manifest.plugin_id}-{uuid.uuid4().hex}"
                os.replace(destination, backup)
            try:
                os.replace(staging, destination)
                state[manifest.plugin_id] = {"enabled": False, "granted_permissions": []}
                self._write_state(state)
            except (OSError, PluginError):
                if destination.exists():
                    shutil.rmtree(destination)
                if backup is not None and backup.exists():
                    os.replace(backup, destination)
                    backup = None
                raise
            if backup is not None:
                try:
                    shutil.rmtree(backup)
                except OSError as exc:
                    raise PluginError(
                        f"Plugin was installed, but the previous version backup "
                        f"could not be removed: {exc}"
                    ) from exc
            return self.get_plugin(manifest.plugin_id)
        except PluginError:
            raise
        except PackageError as exc:
            raise PluginError(f"Could not validate .ofmplugin package: {exc}") from exc
        except (OSError, ValueError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
            raise PluginError(f"Could not install plugin: {exc}") from exc
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)

    def get_plugin(self, plugin_id: str) -> InstalledPlugin:
        for plugin in self.list_plugins():
            if plugin.manifest.plugin_id == plugin_id:
                return plugin
        raise PluginError(f"Plugin '{plugin_id}' is not installed.")

    def set_enabled(self, plugin_id: str, enabled: bool,
                    granted_permissions: set[str] | None = None) -> InstalledPlugin:
        plugin = self.get_plugin(plugin_id)
        state = self._read_state()
        if enabled:
            granted = set(granted_permissions or ())
            undeclared = granted - set(plugin.manifest.permissions)
            if undeclared:
                raise PluginError("Cannot grant permissions the plugin did not declare.")
            state[plugin_id] = {
                "enabled": True,
                "granted_permissions": sorted(granted),
            }
        else:
            state[plugin_id] = {
                "enabled": False,
                "granted_permissions": [],
            }
        self._write_state(state)
        return self.get_plugin(plugin_id)

    def uninstall(self, plugin_id: str) -> None:
        self.get_plugin(plugin_id)
        path = (self.root / plugin_id).resolve()
        if path.parent != self.root:
            raise PluginError("Refusing to remove a plugin outside the plugin directory.")
        shutil.rmtree(path)
        state = self._read_state()
        state.pop(plugin_id, None)
        self._write_state(state)

    def invoke(self, plugin_id: str, action: str, payload: dict[str, Any],
               required_permissions: set[str] | None = None) -> dict[str, Any]:
        plugin = self.get_plugin(plugin_id)
        if not plugin.enabled:
            raise PluginError(f"Plugin '{plugin.manifest.name}' is disabled.")
        required = set(required_permissions or ())
        if required - set(plugin.granted_permissions):
            missing = ", ".join(sorted(required - set(plugin.granted_permissions)))
            raise PluginError(f"Plugin permission has not been granted: {missing}.")
        if not isinstance(action, str) or not action.strip():
            raise PluginError("Plugin action must be a non-empty string.")
        try:
            payload_text = json.dumps(payload, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise PluginError(f"Plugin payload must be JSON serializable: {exc}") from exc
        if len(payload_text.encode("utf-8")) > MAX_MESSAGE_BYTES:
            raise PluginError("Plugin request exceeds the 1 MB message limit.")
        request = {
            "action": action,
            "payload": payload,
            "permissions": list(plugin.granted_permissions),
        }
        entrypoint = plugin.manifest.entrypoint
        if plugin.manifest.runtime == "hybrid":
            assert isinstance(entrypoint, dict)
            first = self._run(plugin, "python", entrypoint["python"], request)
            request = {
                "action": action,
                "payload": first,
                "permissions": list(plugin.granted_permissions),
            }
            return self._run(plugin, "javascript", entrypoint["javascript"], request)
        assert isinstance(entrypoint, str)
        return self._run(plugin, plugin.manifest.runtime, entrypoint, request)

    def _run(self, plugin: InstalledPlugin, runtime: str, entrypoint: str,
             request: dict[str, Any]) -> dict[str, Any]:
        script = (plugin.path / entrypoint).resolve()
        if plugin.path not in script.parents or not script.is_file():
            raise PluginError("Plugin entrypoint is outside the installed plugin directory.")
        if runtime == "python":
            python = sys.executable
            if getattr(sys, "frozen", False):
                python = os.environ.get("OFFICEMIND_PYTHON", "")
                if not python:
                    python = shutil.which("python") or shutil.which("python3") or ""
                if not python:
                    raise PluginError(
                        "Python plugins in the packaged app require Python on PATH or "
                        "OFFICEMIND_PYTHON set to a Python executable."
                    )
            command = [python, str(script)]
        else:
            node = shutil.which("node")
            if not node:
                raise PluginError("JavaScript plugins require Node.js on PATH.")
            command = [node, str(script)]
        env = {
            "PATH": os.environ.get("PATH", ""),
            "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
            "WINDIR": os.environ.get("WINDIR", ""),
            "TEMP": os.environ.get("TEMP", ""),
            "TMP": os.environ.get("TMP", ""),
        }
        try:
            process = subprocess.run(
                command,
                input=json.dumps(request, ensure_ascii=False) + "\n",
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                cwd=plugin.path,
                env=env,
                timeout=MAX_RUNTIME_SECONDS,
                check=False,
                shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise PluginError(f"Plugin exceeded the {MAX_RUNTIME_SECONDS} second runtime limit.") from exc
        except OSError as exc:
            raise PluginError(f"Could not start plugin runtime: {exc}") from exc
        if process.returncode:
            detail = process.stderr.strip()[:4000] or f"exit code {process.returncode}"
            raise PluginError(f"Plugin failed: {detail}")
        response_text = process.stdout.strip()
        if len(response_text.encode("utf-8")) > MAX_MESSAGE_BYTES:
            raise PluginError("Plugin response exceeds the 1 MB message limit.")
        try:
            response = json.loads(response_text)
        except json.JSONDecodeError as exc:
            raise PluginError("Plugin must write exactly one JSON object to stdout.") from exc
        if not isinstance(response, dict):
            raise PluginError("Plugin response must be a JSON object.")
        return response

    def _read_manifest(self, directory: Path) -> PluginManifest:
        path = directory / "plugin.json"
        try:
            return PluginManifest.from_dict(json.loads(path.read_text(encoding="utf-8")))
        except FileNotFoundError as exc:
            raise PluginError(f"Missing plugin manifest: {path}") from exc
        except OSError as exc:
            raise PluginError(f"Could not read plugin manifest '{path}': {exc}") from exc
        except json.JSONDecodeError as exc:
            raise PluginError(f"Invalid JSON in plugin manifest: {path}") from exc

    def _read_state(self) -> dict[str, dict[str, Any]]:
        try:
            state = json.loads(self._state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise PluginError(f"Could not read plugin state file: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise PluginError(f"Plugin state file is invalid: {exc}") from exc
        if not isinstance(state, dict):
            raise PluginError("Plugin state file must contain a JSON object.")
        for plugin_id, record in state.items():
            if (not isinstance(plugin_id, str) or not isinstance(record, dict)
                    or not isinstance(record.get("enabled", False), bool)
                    or not isinstance(record.get("granted_permissions", []), list)
                    or not all(isinstance(item, str)
                               for item in record.get("granted_permissions", []))):
                raise PluginError("Plugin state file contains an invalid plugin record.")
        return state

    def _write_state(self, state: dict[str, dict[str, Any]]) -> None:
        temporary = self._state_path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
            os.replace(temporary, self._state_path)
        except OSError as exc:
            raise PluginError(f"Could not save plugin state: {exc}") from exc


def _entrypoint_values(manifest: PluginManifest) -> tuple[str, ...]:
    if isinstance(manifest.entrypoint, dict):
        return tuple(manifest.entrypoint.values())
    return (manifest.entrypoint,)
