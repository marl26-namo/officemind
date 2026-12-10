"""The organisation workspace: one folder per organisation, encrypted at rest.

Everything the organisation owns lives under a single folder, so one folder is
all that has to be backed up or moved::

    FDH/
    ├── workspace.json        public header: name, id, key-derivation settings, wrapped key
    ├── workflows/            one <name>.flow file per workflow
    ├── agents/               staff and AI-agent data (later served by the online database)
    ├── integrations/         connections, including database connection details
    ├── documents/            generated documents and attachments
    ├── templates/            document templates
    ├── approvals/            approval records
    ├── audit/                audit history
    ├── settings/             workspace preferences
    └── backups/              backups made from inside the app (never part of a backup)

Security model
--------------
* A random 256-bit *data key* encrypts every private file (AES-256-GCM).
* The data key is stored in ``workspace.json`` wrapped by a key derived from the
  workspace password with scrypt. Only the password can unwrap it.
* Changing the password re-wraps the data key; no file has to be rewritten.
* Each encrypted file is bound to its own relative path, so an attacker cannot
  swap one encrypted file for another.

Plain Python, no Qt: usable headless and covered by tests.
"""
from __future__ import annotations

import base64
import json
import os
import re
import secrets
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

FORMAT_VERSION = 1
HEADER_FILE = "workspace.json"
FLOW_EXTENSION = ".flow"
BACKUP_EXTENSION = ".omb"

# Folders created for every workspace. ``backups`` is listed last because it is
# excluded from backup archives.
FOLDERS = (
    "workflows", "agents", "integrations", "documents", "templates",
    "approvals", "audit", "settings", "backups", "credentials", "runs",
)
BACKUP_EXCLUDED = ("backups",)

MIN_PASSWORD_LENGTH = 8

_SCRYPT_N = 2 ** 15
_SCRYPT_R = 8
_SCRYPT_P = 1
_ENCRYPTED_MARKER = "officemind.encrypted"


class WorkspaceError(Exception):
    """Base class for workspace problems that can be shown to the person."""


class WrongPassword(WorkspaceError):
    """The password does not unlock this workspace."""


class WorkspaceExists(WorkspaceError):
    """A workspace folder with this name already exists."""


class NotAWorkspace(WorkspaceError):
    """The folder is not an OfficeMind workspace."""


# ------------------------------------------------------------------ helpers
def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def derive_key(password: str, salt: bytes, n: int = _SCRYPT_N, r: int = _SCRYPT_R,
               p: int = _SCRYPT_P) -> bytes:
    return Scrypt(salt=salt, length=32, n=n, r=r, p=p).derive(password.encode("utf-8"))


def safe_name(name: str) -> str:
    """A folder or file name that is valid on Windows, macOS and Linux."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", name or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    reserved = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
                *(f"lpt{i}" for i in range(1, 10))}
    if cleaned.lower() in reserved:
        cleaned += "_"
    return cleaned[:80]


def default_root() -> Path:
    """Where workspaces are created unless the person picks another place."""
    documents = Path.home() / "Documents"
    return (documents if documents.exists() else Path.home()) / "OfficeMind"


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def password_problem(password: str) -> str | None:
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use at least {MIN_PASSWORD_LENGTH} characters for the workspace password."
    return None


def discover_workspaces(root: Path | str) -> list[tuple[str, Path]]:
    """Workspace folders found directly inside ``root``: ``[(name, folder), ...]``."""
    found = []
    try:
        children = sorted(Path(root).iterdir(), key=lambda p: p.name.lower())
    except OSError:
        return []
    for child in children:
        if child.is_dir() and not child.name.startswith("."):
            try:
                found.append((Workspace.read_header(child)["name"], child))
            except NotAWorkspace:
                continue
    return found


# ---------------------------------------------------------------- encryption
def seal(key: bytes, plaintext: bytes, context: str) -> dict:
    """Encrypt ``plaintext``; ``context`` is authenticated but not stored."""
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, context.encode("utf-8"))
    return {"format": _ENCRYPTED_MARKER, "version": FORMAT_VERSION, "cipher": "aes-256-gcm",
            "nonce": _b64(nonce), "data": _b64(ciphertext)}


def unseal(key: bytes, envelope: dict, context: str) -> bytes:
    if not isinstance(envelope, dict) or envelope.get("format") != _ENCRYPTED_MARKER:
        raise WorkspaceError("This file is not an encrypted OfficeMind file.")
    try:
        return AESGCM(key).decrypt(
            _unb64(envelope["nonce"]), _unb64(envelope["data"]), context.encode("utf-8"))
    except (InvalidTag, KeyError, ValueError) as exc:
        raise WorkspaceError(
            "This file is damaged, was changed, or was moved from another place.") from exc


# ----------------------------------------------------------------- workspace
class Workspace:
    """An opened (unlocked) organisation workspace."""

    def __init__(self, path: Path, header: dict, data_key: bytes):
        self.path = Path(path)
        self.header = header
        self._key = data_key

    # -- identity --------------------------------------------------------
    @property
    def name(self) -> str:
        return self.header["name"]

    @property
    def id(self) -> str:
        return self.header["id"]

    @property
    def kind(self) -> str:
        return self.header.get("kind", "organization")

    def folder(self, name: str) -> Path:
        path = self.path / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def workflows_dir(self) -> Path:
        return self.folder("workflows")

    @property
    def backups_dir(self) -> Path:
        return self.folder("backups")

    @property
    def data_key(self) -> bytes:
        return self._key

    # -- create / open ---------------------------------------------------
    @staticmethod
    def folder_for(root: Path | str, name: str) -> Path:
        cleaned = safe_name(name)
        if not cleaned:
            raise WorkspaceError("Enter a name for the workspace.")
        return Path(root) / cleaned

    @staticmethod
    def exists(root: Path | str, name: str) -> bool:
        try:
            return (Workspace.folder_for(root, name) / HEADER_FILE).is_file()
        except WorkspaceError:
            return False

    @classmethod
    def create(cls, root: Path | str, name: str, password: str, *, kind: str = "organization",
               profile: dict | None = None) -> "Workspace":
        problem = password_problem(password)
        if problem:
            raise WorkspaceError(problem)
        path = cls.folder_for(root, name)
        if path.exists() and any(path.iterdir()):
            raise WorkspaceExists(f"A folder named “{path.name}” already exists in {path.parent}.")
        path.mkdir(parents=True, exist_ok=True)
        for folder in FOLDERS:
            (path / folder).mkdir(exist_ok=True)

        data_key = secrets.token_bytes(32)
        header = {
            "app": "OfficeMind", "version": FORMAT_VERSION, "id": "org_" + uuid.uuid4().hex[:16],
            "name": name.strip(), "kind": kind, "created": _now(),
            "profile": dict(profile or {}),
        }
        header["key"] = cls._wrap_key(data_key, password)
        workspace = cls(path, header, data_key)
        workspace._write_header()
        workspace.write_json("settings/workspace.json", {"name": header["name"], "kind": kind,
                                                         **(profile or {})})
        return workspace

    @classmethod
    def open(cls, path: Path | str, password: str) -> "Workspace":
        path = Path(path)
        header = cls.read_header(path)
        data_key = cls._unwrap_key(header, password)
        return cls(path, header, data_key)

    @staticmethod
    def read_header(path: Path | str) -> dict:
        header_path = Path(path) / HEADER_FILE
        try:
            header = json.loads(header_path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise NotAWorkspace(f"“{Path(path).name}” is not an OfficeMind workspace folder.") from exc
        except (OSError, ValueError) as exc:
            raise NotAWorkspace("The workspace header could not be read.") from exc
        if (not isinstance(header, dict) or header.get("app") != "OfficeMind"
                or "key" not in header or "name" not in header or "id" not in header):
            raise NotAWorkspace(f"“{Path(path).name}” is not an OfficeMind workspace folder.")
        return header

    @staticmethod
    def _wrap_key(data_key: bytes, password: str) -> dict:
        salt = secrets.token_bytes(16)
        kek = derive_key(password, salt)
        envelope = seal(kek, data_key, "workspace-key")
        return {"kdf": "scrypt", "n": _SCRYPT_N, "r": _SCRYPT_R, "p": _SCRYPT_P,
                "salt": _b64(salt), "wrapped": envelope}

    @staticmethod
    def _unwrap_key(header: dict, password: str) -> bytes:
        info = header["key"]
        try:
            kek = derive_key(password, _unb64(info["salt"]), int(info["n"]),
                             int(info["r"]), int(info["p"]))
            return unseal(kek, info["wrapped"], "workspace-key")
        except WorkspaceError as exc:
            raise WrongPassword("That password does not unlock this workspace.") from exc
        except (KeyError, ValueError, TypeError) as exc:
            raise NotAWorkspace("The workspace header is damaged.") from exc

    def _write_header(self) -> None:
        _atomic_write(self.path / HEADER_FILE,
                      json.dumps(self.header, indent=2).encode("utf-8"))

    def change_password(self, old_password: str, new_password: str) -> None:
        problem = password_problem(new_password)
        if problem:
            raise WorkspaceError(problem)
        if self._unwrap_key(self.header, old_password) != self._key:
            raise WrongPassword("The current password is not correct.")
        self.header["key"] = self._wrap_key(self._key, new_password)
        self._write_header()

    def verify_password(self, password: str) -> bool:
        try:
            return secrets.compare_digest(self._unwrap_key(self.header, password), self._key)
        except WorkspaceError:
            return False

    # -- encrypted files -------------------------------------------------
    def _resolve(self, relative: str) -> Path:
        target = (self.path / relative).resolve()
        if not target.is_relative_to(self.path.resolve()):
            raise WorkspaceError("That path is outside the workspace.")
        return target

    @staticmethod
    def _context(relative: str) -> str:
        return "file:" + relative.replace("\\", "/")

    def write_bytes(self, relative: str, data: bytes) -> Path:
        target = self._resolve(relative)
        envelope = seal(self._key, data, self._context(relative))
        _atomic_write(target, json.dumps(envelope).encode("utf-8"))
        return target

    def read_bytes(self, relative: str) -> bytes:
        target = self._resolve(relative)
        try:
            envelope = json.loads(target.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise
        except (OSError, ValueError) as exc:
            raise WorkspaceError(f"{relative} could not be read.") from exc
        return unseal(self._key, envelope, self._context(relative))

    def write_json(self, relative: str, data) -> Path:
        return self.write_bytes(relative, json.dumps(data, indent=2).encode("utf-8"))

    def read_json(self, relative: str, default=None):
        try:
            return json.loads(self.read_bytes(relative).decode("utf-8"))
        except FileNotFoundError:
            return default

    # -- workflows (.flow) -----------------------------------------------
    def flow_path(self, file_stem: str) -> Path:
        return self.workflows_dir / f"{file_stem}{FLOW_EXTENSION}"

    def flow_stems(self) -> list[str]:
        return sorted(p.stem for p in self.workflows_dir.glob(f"*{FLOW_EXTENSION}"))

    def _flow_relative(self, file_stem: str) -> str:
        return f"workflows/{file_stem}{FLOW_EXTENSION}"

    def save_flow(self, file_stem: str, flow: dict) -> Path:
        return self.write_json(self._flow_relative(file_stem), flow)

    def load_flow(self, file_stem: str) -> dict:
        data = self.read_json(self._flow_relative(file_stem))
        if not isinstance(data, dict):
            raise WorkspaceError(f"{file_stem}.flow is not a workflow file.")
        return data

    def delete_flow(self, file_stem: str) -> None:
        self.flow_path(file_stem).unlink(missing_ok=True)

    def rename_flow(self, old_stem: str, new_stem: str) -> None:
        if old_stem == new_stem:
            return
        if self.flow_path(new_stem).exists():
            raise WorkspaceExists(f"A workflow file named {new_stem}{FLOW_EXTENSION} already exists.")
        # The file is bound to its name, so it is re-sealed rather than moved.
        flow = self.load_flow(old_stem)
        self.save_flow(new_stem, flow)
        self.delete_flow(old_stem)

    @staticmethod
    def stem_for(name: str) -> str:
        """The file name (without extension) a workflow called ``name`` is saved under."""
        return re.sub(r"[^a-z0-9]+", "-", safe_name(name).lower()).strip("-") or "workflow"

    def unique_flow_stem(self, name: str) -> str:
        base = self.stem_for(name)
        stem, number = base, 2
        while self.flow_path(stem).exists():
            stem = f"{base}-{number}"
            number += 1
        return stem
