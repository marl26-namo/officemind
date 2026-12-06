"""Versioned OfficeMind package archives and portable application backups."""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import zipfile
import base64
import binascii
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

from PySide6.QtCore import QSettings


SCHEMA_VERSION = 1
APPLICATION_VERSION = "1.0"
SUPPORTED_FORMATS = {
    ".ofmplugin": "Installable application plugin",
    ".ofmproject": "OfficeMind AI project",
    ".ofmbackup": "Full application backup",
    ".ofmtheme": "Custom interface theme",
    ".ofmsettings": "Application configuration and preferences",
    ".ofmworkflow": "Saved AI automation workflows",
    ".ofmtemplate": "Reusable document and design template",
    ".ofmdata": "Exportable application data",
    ".ofmprofile": "User profile and workspace configuration",
    ".ofmagent": "Custom AI agent configuration",
}
MAX_ARCHIVE_FILES = 10000
MAX_ARCHIVE_BYTES = 2 * 1024 * 1024 * 1024
MAX_COMPRESSION_RATIO = 200
_SENSITIVE_SETTING_TOKENS = {
    "key", "password", "passwd", "passphrase", "pwd", "secret", "token",
    "credential", "credentials",
}


class PackageError(Exception):
    """Package creation, validation, encryption, or restore error."""


def _safe_package_path(value: str) -> PurePosixPath:
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise PackageError("Package contains an unsafe file path.")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise PackageError("Package contains a path outside its root.")
    return path


def _json_bytes(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise PackageError(f"Package metadata is not JSON serializable: {exc}") from exc


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _version_tuple(value: Any) -> tuple[int, ...]:
    if not isinstance(value, str) or not re.fullmatch(r"\d+(?:\.\d+)*", value):
        raise PackageError("Package compatibility versions must use numeric dotted versions.")
    return tuple(int(part) for part in value.split("."))


def _is_sensitive_setting(key: str) -> bool:
    normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key).casefold()
    tokens = set(re.split(r"[^a-z0-9]+", normalized))
    tokens.discard("")
    return bool(tokens & _SENSITIVE_SETTING_TOKENS)


def _compare_versions(left: tuple[int, ...], right: tuple[int, ...]) -> int:
    width = max(len(left), len(right))
    left_padded = left + (0,) * (width - len(left))
    right_padded = right + (0,) * (width - len(right))
    return (left_padded > right_padded) - (left_padded < right_padded)


class PackageManager:
    """Create, inspect, validate, and safely extract OfficeMind ZIP packages."""

    def __init__(
        self,
        app_version: str = APPLICATION_VERSION,
        trusted_signers: Mapping[str, bytes] | None = None,
    ):
        self.app_version = app_version
        self.trusted_signers = dict(trusted_signers or {})

    def create(
        self,
        destination: Path,
        package_type: str,
        files: Mapping[str, bytes | str | Path],
        *,
        author: str = "",
        description: str = "",
        dependencies: list[dict[str, str]] | None = None,
        permissions: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        package_version: str = "1.0.0",
        signing_key: bytes | None = None,
        signer_id: str | None = None,
        stored_files: set[str] | None = None,
    ) -> Path:
        destination = Path(destination)
        if destination.suffix.lower() != package_type or package_type not in SUPPORTED_FORMATS:
            raise PackageError("The destination extension does not match a supported package type.")
        if not isinstance(package_version, str) or not package_version.strip():
            raise PackageError("A non-empty package version is required.")
        if not files:
            raise PackageError("A package must contain at least one data file.")
        normalized: dict[str, bytes | Path] = {}
        checksums: dict[str, str] = {}
        for name, value in files.items():
            path = _safe_package_path(name).as_posix()
            if path == "manifest.json" or path in normalized:
                raise PackageError("Package data paths must be unique and may not replace manifest.json.")
            if isinstance(value, bytes):
                data = value
                normalized[path] = data
            else:
                source = Path(value)
                if source.is_symlink():
                    raise PackageError(f"Package sources may not be symbolic links: {source}")
                if not source.is_file():
                    raise PackageError(f"Package source is not a file: {source}")
                normalized[path] = source
                try:
                    digest = _sha256_file(source)
                except OSError as exc:
                    raise PackageError(f"Could not read package source '{source}': {exc}") from exc
                checksums[path] = digest
                continue
            checksums[path] = hashlib.sha256(data).hexdigest()

        manifest = {
            "schema_version": SCHEMA_VERSION,
            "package_type": package_type,
            "package_version": package_version.strip(),
            "application": {"name": "OfficeMind AI", "version": self.app_version},
            "compatibility": {"minimum_version": self.app_version, "maximum_version": None},
            "created_at": _utc_now(),
            "modified_at": _utc_now(),
            "author": author,
            "description": description,
            "files": checksums,
            "dependencies": dependencies or [],
            "security": {"permissions": permissions or []},
            "metadata": metadata or {},
        }
        if signing_key is not None:
            if not signer_id:
                raise PackageError("A signer id is required when signing a package.")
            manifest["security"]["signature"] = self._sign_manifest(
                manifest, signing_key, signer_id)
        destination.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary_name = tempfile.mkstemp(
            prefix=".officemind-package-", suffix=package_type, dir=destination.parent)
        os.close(handle)
        temporary = Path(temporary_name)
        try:
            with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("manifest.json", _json_bytes(manifest))
                for name, value in normalized.items():
                    if isinstance(value, bytes):
                        archive.writestr(
                            name, value,
                            compress_type=(zipfile.ZIP_STORED
                                           if name in (stored_files or set())
                                           else zipfile.ZIP_DEFLATED),
                        )
                    else:
                        archive.write(
                            value, name,
                            compress_type=(zipfile.ZIP_STORED
                                           if name in (stored_files or set())
                                           else zipfile.ZIP_DEFLATED),
                        )
            self.validate(temporary)
            os.replace(temporary, destination)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            raise PackageError(f"Could not create package: {exc}") from exc
        finally:
            if temporary.exists():
                temporary.unlink()
        return destination

    def inspect(self, archive_path: Path) -> dict[str, Any]:
        archive_path = Path(archive_path)
        if archive_path.suffix.lower() not in SUPPORTED_FORMATS:
            raise PackageError("Select a supported OfficeMind package file.")
        try:
            with zipfile.ZipFile(archive_path) as archive:
                return self._inspect_archive(archive, archive_path.suffix.lower())
        except PackageError:
            raise
        except (OSError, ValueError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
            raise PackageError(f"Could not read package: {exc}") from exc

    def inspect_bytes(self, content: bytes, package_type: str) -> dict[str, Any]:
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                return self._inspect_archive(archive, package_type)
        except PackageError:
            raise
        except (OSError, ValueError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
            raise PackageError(f"Could not read package: {exc}") from exc

    def _inspect_archive(self, archive: zipfile.ZipFile, expected_type: str) -> dict[str, Any]:
        entries = archive.infolist()
        if len(entries) > MAX_ARCHIVE_FILES:
            raise PackageError("Package contains too many files.")
        names: set[str] = set()
        file_names: set[str] = set()
        total_size = 0
        manifest_entry = next(
            (entry for entry in entries if entry.filename == "manifest.json"), None)
        if manifest_entry is None or manifest_entry.file_size > 4 * 1024 * 1024:
            raise PackageError("Package manifest is missing or exceeds the size limit.")
        for entry in entries:
            name = _safe_package_path(entry.filename).as_posix()
            if name in names:
                raise PackageError("Package contains duplicate paths.")
            names.add(name)
            if entry.is_dir():
                continue
            file_names.add(name)
            if entry.flag_bits & 0x1:
                raise PackageError("Encrypted ZIP entries are not supported.")
            mode = entry.external_attr >> 16
            if mode & 0o170000 == 0o120000:
                raise PackageError("Package may not contain symbolic links.")
            total_size += entry.file_size
            if total_size > MAX_ARCHIVE_BYTES:
                raise PackageError("Package exceeds the uncompressed size limit.")
            if entry.file_size and entry.compress_size == 0:
                raise PackageError("Package contains an invalid compressed entry.")
            if entry.compress_size and entry.file_size / entry.compress_size > MAX_COMPRESSION_RATIO:
                raise PackageError("Package compression ratio is too high.")
        if "manifest.json" not in names:
            raise PackageError("Package is missing manifest.json.")
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        if not isinstance(manifest, dict):
            raise PackageError("Package manifest must be a JSON object.")
        if type(manifest.get("schema_version")) is not int or manifest["schema_version"] != SCHEMA_VERSION:
            raise PackageError("This package schema version is not supported.")
        if manifest.get("package_type") != expected_type:
            raise PackageError("Package manifest type does not match its file extension.")
        required_fields = (
            "package_version", "application", "compatibility", "created_at",
            "modified_at", "author", "description", "dependencies", "security",
        )
        if any(field not in manifest for field in required_fields):
            raise PackageError("Package manifest is missing required metadata.")
        if (not isinstance(manifest["application"], dict)
                or not isinstance(manifest["compatibility"], dict)
                or not isinstance(manifest["dependencies"], list)
                or not isinstance(manifest["security"], dict)
                or not isinstance(manifest["security"].get("permissions", []), list)):
            raise PackageError("Package manifest metadata has an invalid structure.")
        if not all(isinstance(value, str) for value in manifest["security"].get("permissions", [])):
            raise PackageError("Package permissions must be strings.")
        metadata = manifest.get("metadata", {})
        if not isinstance(metadata, dict):
            raise PackageError("Package manifest metadata must be an object.")
        if ("components" in metadata and
                (not isinstance(metadata["components"], list)
                 or not all(isinstance(item, str) for item in metadata["components"]))):
            raise PackageError("Package component metadata must be a list of strings.")
        if ("plugin_ids" in metadata and
                (not isinstance(metadata["plugin_ids"], list)
                 or not all(isinstance(item, str) for item in metadata["plugin_ids"]))):
            raise PackageError("Package plugin selection metadata must be a list of strings.")
        if "encrypted" in metadata and not isinstance(metadata["encrypted"], bool):
            raise PackageError("Package encryption metadata must be a boolean.")
        if (not isinstance(manifest.get("package_version"), str)
                or not isinstance(manifest.get("created_at"), str)
                or not isinstance(manifest.get("modified_at"), str)
                or not isinstance(manifest.get("author"), str)
                or not isinstance(manifest.get("description"), str)
                or not isinstance(manifest["application"].get("name"), str)
                or not isinstance(manifest["application"].get("version"), str)):
            raise PackageError("Package text, version, and date metadata must be strings.")
        compatibility = manifest["compatibility"]
        minimum = compatibility.get("minimum_version")
        maximum = compatibility.get("maximum_version")
        if ("minimum_version" not in compatibility or "maximum_version" not in compatibility
                or not isinstance(minimum, str)
                or (maximum is not None and not isinstance(maximum, str))):
            raise PackageError("Package compatibility metadata is invalid.")
        current_version = _version_tuple(self.app_version)
        if minimum is not None and _compare_versions(current_version, _version_tuple(minimum)) < 0:
            raise PackageError(f"Package requires OfficeMind {minimum} or newer.")
        if maximum is not None and _compare_versions(current_version, _version_tuple(maximum)) > 0:
            raise PackageError(f"Package supports OfficeMind versions up to {maximum}.")
        checksums = manifest.get("files")
        if not isinstance(checksums, dict) or not checksums:
            raise PackageError("Package manifest has no file integrity records.")
        archived_files = file_names - {"manifest.json"}
        if archived_files != set(checksums):
            raise PackageError("Package contents do not match the manifest file list.")
        for name, expected_digest in checksums.items():
            _safe_package_path(name)
            digest = hashlib.sha256()
            with archive.open(name) as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(chunk)
            if not isinstance(expected_digest, str) or digest.hexdigest() != expected_digest:
                raise PackageError(f"Integrity check failed for '{name}'.")
        manifest["signature_status"] = self._verify_manifest_signature(manifest)
        manifest.setdefault("files_count", len(checksums))
        return manifest

    @staticmethod
    def _signature_payload(manifest: dict[str, Any]) -> bytes:
        signed = dict(manifest)
        security = dict(signed.get("security", {}))
        security.pop("signature", None)
        signed["security"] = security
        return json.dumps(signed, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False).encode("utf-8")

    @classmethod
    def _sign_manifest(
        cls, manifest: dict[str, Any], private_key: bytes, signer_id: str,
    ) -> dict[str, str]:
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
            signer = Ed25519PrivateKey.from_private_bytes(private_key)
            signature = signer.sign(cls._signature_payload(manifest))
        except (ImportError, ValueError) as exc:
            raise PackageError(f"Could not sign package: {exc}") from exc
        return {
            "algorithm": "Ed25519",
            "key_id": signer_id,
            "value": base64.b64encode(signature).decode("ascii"),
        }

    def _verify_manifest_signature(self, manifest: dict[str, Any]) -> str:
        signature = manifest["security"].get("signature")
        if signature is None:
            return "unsigned"
        if (not isinstance(signature, dict) or signature.get("algorithm") != "Ed25519"
                or not isinstance(signature.get("key_id"), str)
                or not isinstance(signature.get("value"), str)):
            raise PackageError("Package signature metadata is malformed.")
        key_id = signature["key_id"]
        if not key_id.strip():
            raise PackageError("Package signature key id is empty.")
        try:
            raw_signature = base64.b64decode(signature["value"], validate=True)
        except binascii.Error as exc:
            raise PackageError("Package signature encoding is malformed.") from exc
        if len(raw_signature) != 64:
            raise PackageError("Package Ed25519 signature has an invalid length.")
        public_key = self.trusted_signers.get(key_id)
        if public_key is None:
            return "untrusted"
        try:
            from cryptography.exceptions import InvalidSignature
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
            Ed25519PublicKey.from_public_bytes(public_key).verify(
                raw_signature, self._signature_payload(manifest))
        except ImportError as exc:
            raise PackageError("Signature verification requires the 'cryptography' package.") from exc
        except (InvalidSignature, ValueError, binascii.Error) as exc:
            raise PackageError("Package digital signature is invalid.") from exc
        return "verified"

    def validate(self, archive_path: Path) -> dict[str, Any]:
        return self.inspect(archive_path)

    def extract(self, archive_path: Path, destination: Path) -> dict[str, Any]:
        archive_path, destination = Path(archive_path), Path(destination)
        manifest = self.validate(archive_path)
        destination.mkdir(parents=True, exist_ok=True)
        try:
            with zipfile.ZipFile(archive_path) as archive:
                for name in manifest["files"]:
                    relative = _safe_package_path(name)
                    target = destination.joinpath(*relative.parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(name) as source, target.open("xb") as output:
                        shutil.copyfileobj(source, output)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            raise PackageError(f"Could not extract package: {exc}") from exc
        return manifest


class BackupManager:
    """Portable backup creation and transactional restore for app-owned data."""

    FOLDER_COMPONENTS = {
        "projects": "projects",
        "workflows": "workflows",
        "themes": "themes",
        "templates": "templates",
        "profiles": "profiles",
        "agents": "agents",
    }
    COMPONENTS = ("settings", "plugins", *FOLDER_COMPONENTS, "database")
    PROVIDER_CONFIG_KEYS = ("GROQ_MODEL", "GEMINI_MODEL", "OLLAMA_MODEL", "OLLAMA_URL")

    def __init__(self, app_data: Path, settings: QSettings | None = None):
        self.app_data = Path(app_data).expanduser().resolve()
        self.app_data.mkdir(parents=True, exist_ok=True)
        self.settings = settings or QSettings("OfficeMind", "OfficeMindAI")
        self.packages = PackageManager()

    def create_backup(
        self,
        destination: Path,
        components: set[str] | None = None,
        password: str | None = None,
        plugin_ids: set[str] | None = None,
    ) -> Path:
        selected = set(components or self.COMPONENTS)
        unknown = selected - set(self.COMPONENTS)
        if unknown:
            raise PackageError(f"Unknown backup component(s): {', '.join(sorted(unknown))}.")
        files: dict[str, bytes | Path] = {}
        if "settings" in selected:
            values = {}
            for key in self.settings.allKeys():
                if _is_sensitive_setting(key):
                    continue
                value = self.settings.value(key)
                try:
                    json.dumps(value)
                except (TypeError, ValueError):
                    continue
                values[key] = value
            provider_config = self._provider_configuration()
            files["settings/preferences.json"] = _json_bytes({
                "values": values,
                "provider_configuration": provider_config,
                "credentials_note": (
                    "Provider API keys are stored in the operating-system credential vault "
                    "and are intentionally excluded from backups."
                ),
            })
        selected_plugin_ids: set[str] = set()
        if "plugins" in selected:
            plugin_root = self.app_data / "plugins"
            if plugin_root.is_symlink():
                raise PackageError("The plugin storage directory may not be a symbolic link.")
            installed_ids = {
                path.name for path in plugin_root.iterdir()
                if path.is_dir() and not path.is_symlink() and not path.name.startswith(".")
            } if plugin_root.is_dir() else set()
            if any(not re.fullmatch(r"[a-z][a-z0-9._-]{1,63}", item)
                   for item in installed_ids):
                raise PackageError("Plugin storage contains an invalid plugin id.")
            selected_plugin_ids = set(plugin_ids) if plugin_ids is not None else installed_ids
            if not selected_plugin_ids <= installed_ids:
                raise PackageError("Backup selection includes a plugin that is not installed.")
            if plugin_root.is_dir():
                for plugin_id in sorted(selected_plugin_ids):
                    plugin_path = plugin_root / plugin_id
                    for source in plugin_path.rglob("*"):
                        if source.is_symlink():
                            raise PackageError(f"Backup cannot include symbolic links: {source}")
                        if source.is_file():
                            relative = source.relative_to(plugin_root).as_posix()
                            files[f"plugins/{relative}"] = source
                state_path = plugin_root / "state.json"
                if state_path.is_symlink():
                    raise PackageError("Plugin state may not be a symbolic link.")
                if state_path.is_file():
                    try:
                        state = json.loads(state_path.read_text(encoding="utf-8"))
                    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                        raise PackageError(f"Could not read plugin state: {exc}") from exc
                    if not isinstance(state, dict):
                        raise PackageError("Plugin state must contain a JSON object.")
                    files["plugins/state.json"] = _json_bytes({
                        plugin_id: state[plugin_id] for plugin_id in selected_plugin_ids
                        if plugin_id in state
                    })
        for component, folder in self.FOLDER_COMPONENTS.items():
            if component in selected:
                self._add_tree(files, component, self.app_data / folder)
        if "database" in selected:
            database_files = [
                path for path in self.app_data.rglob("*")
                if path.is_file() and not path.is_symlink()
                and path.suffix.lower() in {".db", ".sqlite", ".sqlite3"}
                and "plugins" not in path.relative_to(self.app_data).parts
            ]
            for path in database_files:
                files[f"database/{path.relative_to(self.app_data).as_posix()}"] = path
        if not files:
            files["backup-info.json"] = _json_bytes({"components": sorted(selected)})

        destination = Path(destination)
        if password:
            destination.parent.mkdir(parents=True, exist_ok=True)
            self._write_encrypted_backup(
                destination, files, selected, password, selected_plugin_ids)
        else:
            self.packages.create(
                destination, ".ofmbackup", files,
                description="Portable OfficeMind AI application backup",
                metadata={
                    "backup": True, "components": sorted(selected), "encrypted": False,
                    "plugin_ids": sorted(selected_plugin_ids),
                },
            )
        return destination

    def create_settings_package(self, destination: Path) -> Path:
        values = {
            key: self.settings.value(key) for key in self.settings.allKeys()
            if not _is_sensitive_setting(key)
        }
        serializable = {}
        for key, value in values.items():
            try:
                json.dumps(value)
            except (TypeError, ValueError):
                continue
            serializable[key] = value
        provider_configuration = self._provider_configuration()
        payload = _json_bytes({
            "values": serializable,
            "provider_configuration": provider_configuration,
            "credentials_note": (
                "Provider API keys are stored in the operating-system credential vault "
                "and are intentionally excluded from packages."
            ),
        })
        return self.packages.create(
            destination, ".ofmsettings", {"settings/preferences.json": payload},
            description="OfficeMind AI preferences without stored credentials",
        )

    def import_settings_package(self, archive_path: Path) -> dict[str, Any]:
        manifest = self.packages.validate(archive_path)
        if manifest["package_type"] != ".ofmsettings":
            raise PackageError("Select an .ofmsettings package.")
        try:
            with zipfile.ZipFile(archive_path) as archive:
                payload = json.loads(
                    archive.read("settings/preferences.json").decode("utf-8"))
        except (KeyError, UnicodeError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
            raise PackageError(f"Settings package contents are invalid: {exc}") from exc
        values = payload.get("values") if isinstance(payload, dict) else None
        if not isinstance(values, dict):
            raise PackageError("Settings package is missing its preferences object.")
        provider_config = payload.get("provider_configuration", {})
        if not isinstance(provider_config, dict):
            raise PackageError("Settings package provider configuration is invalid.")
        for key, value in provider_config.items():
            if key in self.PROVIDER_CONFIG_KEYS and isinstance(value, str):
                values[f"providers/config/{key}"] = value
        return self._apply_restore(
            {"settings/preferences.json": _json_bytes({"values": values})},
            {"settings"},
        )

    def _provider_configuration(self) -> dict[str, str]:
        configuration = {}
        for key in self.PROVIDER_CONFIG_KEYS:
            value = os.environ.get(key) or self.settings.value(f"providers/config/{key}")
            if isinstance(value, str) and value.strip():
                configuration[key] = value
        return configuration

    def _write_encrypted_backup(
        self, destination: Path, files: dict[str, bytes | Path],
        components: set[str], password: str, plugin_ids: set[str],
    ) -> None:
        try:
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
            from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
        except ImportError as exc:
            raise PackageError("Password-protected backups require the 'cryptography' package.") from exc
        if len(password) < 8:
            raise PackageError("Backup password must contain at least 8 characters.")
        with tempfile.TemporaryDirectory(prefix="officemind-backup-") as directory:
            inner_path = Path(directory) / "backup.ofmdata"
            self.packages.create(
                inner_path, ".ofmdata", files,
                description="Encrypted OfficeMind AI backup payload",
                metadata={"backup": True, "components": sorted(components)},
            )
            salt, nonce = os.urandom(16), os.urandom(12)
            key = Scrypt(
                salt=salt, length=32, n=2**15, r=8, p=1,
            ).derive(password.encode("utf-8"))
            encryptor = Cipher(
                algorithms.AES(key), modes.GCM(nonce),
            ).encryptor()
            encryptor.authenticate_additional_data(b"OfficeMind AI backup v1")
            encrypted_path = Path(directory) / "payload.ofmencrypted"
            with inner_path.open("rb") as source, encrypted_path.open("wb") as output:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    output.write(encryptor.update(chunk))
                output.write(encryptor.finalize())
                output.write(encryptor.tag)
            self.packages.create(
                destination, ".ofmbackup", {"payload.ofmencrypted": encrypted_path},
                description="Password-protected OfficeMind AI application backup",
                metadata={
                    "backup": True, "components": sorted(components), "encrypted": True,
                    "plugin_ids": sorted(plugin_ids),
                    "encryption": {"algorithm": "AES-256-GCM", "kdf": "scrypt",
                                   "salt": salt.hex(), "nonce": nonce.hex()},
                },
                stored_files={"payload.ofmencrypted"},
            )

    def inspect_backup(self, archive_path: Path) -> dict[str, Any]:
        manifest = self.packages.validate(archive_path)
        metadata = manifest.get("metadata", {})
        if metadata.get("backup") is not True:
            raise PackageError("This .ofmbackup file does not contain a restorable backup.")
        components = metadata.get("components")
        if (not isinstance(components, list)
                or not all(isinstance(item, str) and item in self.COMPONENTS
                           for item in components)):
            raise PackageError("Backup component metadata is invalid.")
        plugin_ids = metadata.get("plugin_ids", [])
        if (not isinstance(plugin_ids, list)
                or not all(isinstance(item, str)
                           and re.fullmatch(r"[a-z][a-z0-9._-]{1,63}", item)
                           for item in plugin_ids)
                or len(set(plugin_ids)) != len(plugin_ids)):
            raise PackageError("Backup plugin selection metadata is invalid.")
        encrypted = metadata.get("encrypted", False)
        if not isinstance(encrypted, bool):
            raise PackageError("Backup encryption metadata is invalid.")
        if encrypted:
            encryption = metadata.get("encryption")
            if (not isinstance(encryption, dict)
                    or encryption.get("algorithm") != "AES-256-GCM"
                    or encryption.get("kdf") != "scrypt"
                    or "payload.ofmencrypted" not in manifest["files"]):
                raise PackageError("Backup encryption metadata is invalid.")
        manifest["encrypted"] = encrypted
        return manifest

    def restore_backup(
        self,
        archive_path: Path,
        *,
        password: str | None = None,
        components: set[str] | None = None,
        plugin_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        archive_path = Path(archive_path)
        manifest = self.inspect_backup(archive_path)
        available = set(manifest.get("metadata", {}).get("components", self.COMPONENTS))
        selected = set(components or available)
        if not selected <= available or not selected <= set(self.COMPONENTS):
            raise PackageError("Restore selection contains a component not present in the backup.")
        available_plugins = set(manifest["metadata"].get("plugin_ids", []))
        selected_plugins = (
            set(plugin_ids) if plugin_ids is not None else available_plugins
        ) if "plugins" in selected else set()
        if not selected_plugins <= available_plugins:
            raise PackageError("Restore selection includes a plugin not present in the backup.")
        if manifest["encrypted"] and not password:
            raise PackageError("This backup is password-protected.")
        with tempfile.TemporaryDirectory(prefix="officemind-backup-restore-",
                                         dir=self.app_data) as directory:
            payload_dir = Path(directory) / "payload"
            payload_dir.mkdir()
            if manifest["encrypted"]:
                inner_path = Path(directory) / "payload.ofmdata"
                self._decrypt_backup_to_path(archive_path, password or "", manifest, inner_path)
                inner_manifest = self.packages.extract(inner_path, payload_dir)
            else:
                inner_manifest = self.packages.extract(archive_path, payload_dir)
            files = {
                name: payload_dir.joinpath(*_safe_package_path(name).parts)
                for name in inner_manifest["files"]
            }
            return self._apply_restore(files, selected, selected_plugins)

    def _decrypt_backup_to_path(
        self, archive_path: Path, password: str, manifest: dict[str, Any], destination: Path,
    ) -> Path:
        try:
            from cryptography.exceptions import InvalidTag
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
            from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
            encryption = manifest["metadata"]["encryption"]
            if (encryption.get("algorithm") != "AES-256-GCM"
                    or encryption.get("kdf") != "scrypt"):
                raise PackageError("Backup uses an unsupported encryption format.")
            salt, nonce = bytes.fromhex(encryption["salt"]), bytes.fromhex(encryption["nonce"])
            if len(salt) != 16 or len(nonce) != 12:
                raise PackageError("Backup encryption parameters are invalid.")
            with zipfile.ZipFile(archive_path) as archive:
                entry = archive.getinfo("payload.ofmencrypted")
                if entry.file_size < 16:
                    raise PackageError("Encrypted backup payload is truncated.")
                key = Scrypt(
                    salt=salt, length=32, n=2**15, r=8, p=1,
                ).derive(password.encode("utf-8"))
                with archive.open(entry) as source:
                    source.seek(entry.file_size - 16)
                    tag = source.read(16)
                    source.seek(0)
                    decryptor = Cipher(
                        algorithms.AES(key), modes.GCM(nonce, tag),
                    ).decryptor()
                    decryptor.authenticate_additional_data(b"OfficeMind AI backup v1")
                    remaining = entry.file_size - 16
                    with destination.open("wb") as output:
                        while remaining:
                            chunk = source.read(min(1024 * 1024, remaining))
                            if not chunk:
                                raise PackageError("Encrypted backup payload is truncated.")
                            remaining -= len(chunk)
                            output.write(decryptor.update(chunk))
                        output.write(decryptor.finalize())
        except ImportError as exc:
            raise PackageError("Password-protected backups require the 'cryptography' package.") from exc
        except InvalidTag as exc:
            raise PackageError("Backup password is incorrect or the encrypted backup is damaged.") from exc
        except (KeyError, ValueError, OSError, zipfile.BadZipFile) as exc:
            raise PackageError(f"Could not decrypt backup: {exc}") from exc
        return destination

    def _apply_restore(
        self, files: Mapping[str, bytes | Path], selected: set[str],
        plugin_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        settings_payload: dict[str, Any] | None = None
        staged: dict[str, Path] = {}
        with tempfile.TemporaryDirectory(prefix="officemind-restore-", dir=self.app_data) as temp:
            stage_root = Path(temp)
            for name, content in files.items():
                relative = _safe_package_path(name)
                component = relative.parts[0]
                if component not in selected:
                    continue
                if component == "plugins" and len(relative.parts) > 1:
                    if relative.parts[1] != "state.json" and relative.parts[1] not in (
                            plugin_ids or set()):
                        continue
                if name == "settings/preferences.json":
                    raw = content if isinstance(content, bytes) else content.read_bytes()
                    settings_payload = json.loads(raw.decode("utf-8"))
                    continue
                target = stage_root.joinpath(*relative.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(content, bytes):
                    target.write_bytes(content)
                else:
                    shutil.copyfile(content, target)
            restore_folders = tuple(
                (component, self.app_data / folder)
                for component, folder in self.FOLDER_COMPONENTS.items()
            )
            for component, destination in restore_folders:
                if component in selected:
                    staged[component] = stage_root / component
            old_dirs: dict[str, Path] = {}
            old_plugin_dirs: dict[str, Path] = {}
            old_database: dict[Path, Path] = {}
            installed_database: list[Path] = []
            installed: list[str] = []
            installed_plugins: list[Path] = []
            plugin_state_path = self.app_data / "plugins" / "state.json"
            previous_plugin_state: bytes | None = None
            plugin_state_existed = False
            plugin_state_installed = False
            settings_snapshot = {key: self.settings.value(key) for key in self.settings.allKeys()}
            try:
                incoming_plugins = stage_root / "plugins"
                if "plugins" in selected and incoming_plugins.exists():
                    plugin_root = self.app_data / "plugins"
                    if plugin_root.is_symlink():
                        raise PackageError("The plugin storage directory may not be a symbolic link.")
                    plugin_root.mkdir(parents=True, exist_ok=True)
                    if plugin_state_path.is_symlink():
                        raise PackageError("Plugin state may not be a symbolic link.")
                    plugin_state_existed = plugin_state_path.exists()
                    if plugin_state_existed:
                        previous_plugin_state = plugin_state_path.read_bytes()
                        try:
                            current_state = json.loads(previous_plugin_state.decode("utf-8"))
                        except (UnicodeError, json.JSONDecodeError) as exc:
                            raise PackageError(f"Could not read current plugin state: {exc}") from exc
                        if not isinstance(current_state, dict):
                            raise PackageError("Current plugin state must contain a JSON object.")
                    else:
                        current_state = {}
                    saved_state_path = incoming_plugins / "state.json"
                    if saved_state_path.is_file():
                        try:
                            saved_state = json.loads(saved_state_path.read_text(encoding="utf-8"))
                        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                            raise PackageError(f"Backup plugin state is invalid: {exc}") from exc
                        if not isinstance(saved_state, dict):
                            raise PackageError("Backup plugin state must contain a JSON object.")
                    else:
                        saved_state = {}
                    for plugin_id in sorted(plugin_ids or set()):
                        incoming = incoming_plugins / plugin_id
                        if not incoming.is_dir():
                            continue
                        destination = plugin_root / plugin_id
                        if destination.is_symlink():
                            raise PackageError(f"Installed plugin '{plugin_id}' is a symbolic link.")
                        if destination.exists() and not destination.is_dir():
                            raise PackageError(f"Installed plugin '{plugin_id}' is not a directory.")
                        old = stage_root / "previous-plugins" / plugin_id
                        if destination.exists():
                            old.parent.mkdir(parents=True, exist_ok=True)
                            os.replace(destination, old)
                            old_plugin_dirs[plugin_id] = old
                        os.replace(incoming, destination)
                        installed_plugins.append(destination)
                    if plugin_ids:
                        for plugin_id in plugin_ids:
                            if plugin_id in saved_state:
                                current_state[plugin_id] = saved_state[plugin_id]
                            else:
                                current_state.pop(plugin_id, None)
                        new_state = stage_root / "new-plugin-state.json"
                        new_state.write_bytes(_json_bytes(current_state))
                        os.replace(new_state, plugin_state_path)
                        plugin_state_installed = True
                if "database" in selected:
                    staged_database = stage_root / "database"
                    if staged_database.exists():
                        for source in staged_database.rglob("*"):
                            if not source.is_file():
                                continue
                            relative = source.relative_to(staged_database)
                            destination = self.app_data / relative
                            destination.parent.mkdir(parents=True, exist_ok=True)
                            previous = stage_root / "previous-database" / relative
                            if destination.exists():
                                previous.parent.mkdir(parents=True, exist_ok=True)
                                os.replace(destination, previous)
                                old_database[destination] = previous
                            os.replace(source, destination)
                            installed_database.append(destination)
                for component, destination in restore_folders:
                    if component not in selected:
                        continue
                    incoming = staged[component]
                    if not incoming.exists():
                        continue
                    old = stage_root / f"previous-{component}"
                    if destination.exists():
                        os.replace(destination, old)
                        old_dirs[component] = old
                    os.replace(incoming, destination)
                    installed.append(component)
                if settings_payload is not None and "settings" in selected:
                    values = settings_payload.get("values")
                    if not isinstance(values, dict):
                        raise PackageError("Backup preferences have an invalid format.")
                    self.settings.clear()
                    for key, value in values.items():
                        if isinstance(key, str) and not _is_sensitive_setting(key):
                            self.settings.setValue(key, value)
                    self.settings.sync()
            except (OSError, ValueError, TypeError, RuntimeError, PackageError) as exc:
                if plugin_state_installed:
                    if plugin_state_existed and previous_plugin_state is not None:
                        plugin_state_path.write_bytes(previous_plugin_state)
                    elif plugin_state_path.exists():
                        plugin_state_path.unlink()
                for destination in reversed(installed_plugins):
                    if destination.exists():
                        shutil.rmtree(destination)
                for plugin_id, old in old_plugin_dirs.items():
                    destination = self.app_data / "plugins" / plugin_id
                    if old.exists():
                        os.replace(old, destination)
                for destination in reversed(installed_database):
                    if destination.exists():
                        destination.unlink()
                for destination, previous in old_database.items():
                    if previous.exists():
                        destination.parent.mkdir(parents=True, exist_ok=True)
                        os.replace(previous, destination)
                for component in reversed(installed):
                    destination = self.app_data / component
                    if destination.exists():
                        shutil.rmtree(destination)
                for component, old in old_dirs.items():
                    destination = self.app_data / component
                    if old.exists():
                        os.replace(old, destination)
                self.settings.clear()
                for key, value in settings_snapshot.items():
                    self.settings.setValue(key, value)
                self.settings.sync()
                if isinstance(exc, PackageError):
                    raise
                raise PackageError(f"Restore failed; previous data was rolled back: {exc}") from exc
        return {"restored_components": sorted(selected)}

    @staticmethod
    def _add_tree(files: dict[str, bytes | Path], prefix: str, root: Path) -> None:
        if not root.is_dir():
            return
        for source in root.rglob("*"):
            if source.is_symlink():
                raise PackageError(f"Backup cannot include symbolic links: {source}")
            if source.is_file():
                files[f"{prefix}/{source.relative_to(root).as_posix()}"] = source


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_trusted_signers(path: Path) -> dict[str, bytes]:
    path = Path(path)
    if not path.exists():
        return {}
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PackageError(f"Could not read trusted publisher keys: {exc}") from exc
    if not isinstance(content, dict):
        raise PackageError("Trusted publisher key file must contain a JSON object.")
    signers = {}
    for key_id, value in content.items():
        if not isinstance(key_id, str) or not key_id.strip() or not isinstance(value, str):
            raise PackageError("Trusted publisher key file contains an invalid entry.")
        try:
            public_key = bytes.fromhex(value)
        except ValueError as exc:
            raise PackageError(f"Trusted publisher key '{key_id}' is not valid hexadecimal.") from exc
        if len(public_key) != 32:
            raise PackageError(f"Trusted publisher key '{key_id}' must be 32 bytes.")
        signers[key_id] = public_key
    return signers


def save_trusted_signers(path: Path, signers: Mapping[str, bytes]) -> None:
    path = Path(path)
    content = {key_id: key.hex() for key_id, key in signers.items()}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    try:
        temporary.write_bytes(_json_bytes(content))
        os.replace(temporary, path)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise PackageError(f"Could not save trusted publisher keys: {exc}") from exc


