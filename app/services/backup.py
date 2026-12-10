"""Back up and restore a whole organisation workspace as one ``.omb`` file.

A backup contains the entire workspace folder (workflows, agents, integrations
and database connections, documents, templates, approvals, audit and settings).
It does not contain the ``backups`` folder itself.

File layout::

    OFFICEMIND-BACKUP 1\\n          magic line
    <4 bytes>                       length of the header, big endian
    <header JSON>                   readable without the password
    <ciphertext>                    AES-256-GCM of a ZIP of the workspace folder

The header shows only what is needed to pick the right backup: the workspace
name, when it was made, and the password-wrapped data key. The archive itself
is encrypted with the workspace data key, so a backup can be made without
asking for the password again, and it can only be restored with the password.

Plain Python, no Qt.
"""
from __future__ import annotations

import io
import json
import os
import secrets
import shutil
import stat
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .workspace import (
    BACKUP_EXCLUDED, BACKUP_EXTENSION, FOLDERS, HEADER_FILE, NotAWorkspace, Workspace,
    WorkspaceError, WorkspaceExists, _atomic_write, safe_name,
)

MAGIC = b"OFFICEMIND-BACKUP 1\n"
MAX_PLAIN_BYTES = 1024 ** 3          # 1 GiB of workspace data per backup
MAX_ENTRIES = 200_000
MAX_HEADER_BYTES = 64 * 1024


class BackupError(WorkspaceError):
    """The backup could not be created or restored."""


# ------------------------------------------------------------------- create
def default_backup_name(workspace: Workspace, when: datetime | None = None) -> str:
    when = when or datetime.now()
    return f"{safe_name(workspace.name) or 'workspace'}-{when:%Y-%m-%d-%H%M}{BACKUP_EXTENSION}"


def _workspace_files(workspace: Workspace):
    root = workspace.path
    for current, dirs, files in os.walk(root):
        current_path = Path(current)
        relative_dir = current_path.relative_to(root)
        if relative_dir == Path("."):
            dirs[:] = [d for d in dirs if d not in BACKUP_EXCLUDED]
        dirs.sort()
        for name in sorted(files):
            if name.endswith(".tmp"):
                continue
            path = current_path / name
            if path.is_symlink():
                continue
            yield path, (relative_dir / name).as_posix()


def create_backup(workspace: Workspace, destination: Path | str) -> Path:
    """Write the whole workspace to ``destination`` (a ``.omb`` file)."""
    destination = Path(destination)
    if destination.suffix.lower() != BACKUP_EXTENSION:
        destination = destination.with_suffix(BACKUP_EXTENSION)
    buffer = io.BytesIO()
    total = 0
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path, relative in _workspace_files(workspace):
            total += path.stat().st_size
            if total > MAX_PLAIN_BYTES:
                raise BackupError("The workspace is too large for a single backup file (1 GB).")
            archive.write(path, relative)
        for folder in FOLDERS:
            if folder not in BACKUP_EXCLUDED:
                archive.writestr(f"{folder}/", b"")
    header = {
        "app": "OfficeMind", "kind": "backup", "version": 1,
        "workspace_id": workspace.id, "name": workspace.name,
        "workspace_kind": workspace.kind, "created": datetime.now().isoformat(timespec="seconds"),
        "key": workspace.header["key"],
    }
    header_bytes = json.dumps(header, sort_keys=True).encode("utf-8")
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(workspace.data_key).encrypt(nonce, buffer.getvalue(), header_bytes)
    blob = MAGIC + len(header_bytes).to_bytes(4, "big") + header_bytes + nonce + ciphertext
    _atomic_write(destination, blob)
    return destination


def prune_backups(folder: Path | str, keep: int) -> None:
    """Keep only the newest ``keep`` backup files in ``folder``."""
    files = sorted(Path(folder).glob(f"*{BACKUP_EXTENSION}"), key=lambda p: p.stat().st_mtime,
                   reverse=True)
    for old in files[max(keep, 1):]:
        old.unlink(missing_ok=True)


# -------------------------------------------------------------------- read
def _read_parts(path: Path) -> tuple[dict, bytes, bytes, bytes]:
    try:
        with open(path, "rb") as handle:
            if handle.read(len(MAGIC)) != MAGIC:
                raise BackupError("This is not an OfficeMind backup file.")
            length = int.from_bytes(handle.read(4), "big")
            if not 0 < length <= MAX_HEADER_BYTES:
                raise BackupError("The backup header is damaged.")
            header_bytes = handle.read(length)
            nonce = handle.read(12)
            ciphertext = handle.read()
    except OSError as exc:
        raise BackupError(f"The backup could not be read: {exc.strerror or exc}") from exc
    try:
        header = json.loads(header_bytes.decode("utf-8"))
    except ValueError as exc:
        raise BackupError("The backup header is damaged.") from exc
    if (not isinstance(header, dict) or header.get("kind") != "backup"
            or "key" not in header or len(nonce) != 12 or not ciphertext):
        raise BackupError("This is not an OfficeMind backup file.")
    return header, header_bytes, nonce, ciphertext


def read_backup_info(path: Path | str) -> dict:
    """What a backup is, without needing the password."""
    header, _, _, _ = _read_parts(Path(path))
    return {"name": header.get("name", ""), "created": header.get("created", ""),
            "kind": header.get("workspace_kind", "organization"),
            "workspace_id": header.get("workspace_id", "")}


# ------------------------------------------------------------------ restore
def _checked_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    members = archive.infolist()
    if len(members) > MAX_ENTRIES:
        raise BackupError("The backup contains too many files.")
    total = 0
    for info in members:
        name = PurePosixPath(info.filename)
        if (info.filename.startswith(("/", "\\")) or ".." in name.parts or ":" in info.filename
                or "\\" in info.filename):
            raise BackupError("The backup contains an unsafe path and was not restored.")
        mode = info.external_attr >> 16
        if mode and stat.S_ISLNK(mode):
            raise BackupError("The backup contains a link and was not restored.")
        total += info.file_size
        if total > MAX_PLAIN_BYTES:
            raise BackupError("The backup is larger than expected and was not restored.")
    return members


def restore_backup(path: Path | str, password: str, root: Path | str, *,
                   replace: bool = False, folder_name: str | None = None) -> Workspace:
    """Unlock a backup with ``password`` and restore it as a workspace folder in ``root``.

    The folder is named after the workspace unless ``folder_name`` is given (used to
    restore next to a workspace that is open right now). Raises ``WrongPassword`` for
    a wrong password and ``WorkspaceExists`` when the folder is already there and
    ``replace`` is false.
    """
    header, header_bytes, nonce, ciphertext = _read_parts(Path(path))
    data_key = Workspace._unwrap_key({"key": header["key"]}, password)   # may raise WrongPassword
    try:
        plain = AESGCM(data_key).decrypt(nonce, ciphertext, header_bytes)
    except InvalidTag as exc:
        raise BackupError("The backup is damaged or has been changed. It was not restored.") from exc

    root = Path(root)
    target = Workspace.folder_for(root, folder_name or header.get("name", ""))
    if target.exists() and any(target.iterdir()) and not replace:
        raise WorkspaceExists(f"A workspace named “{target.name}” already exists in {root}.")
    root.mkdir(parents=True, exist_ok=True)

    staging = Path(tempfile.mkdtemp(prefix=".restore-", dir=str(root)))
    previous: Path | None = None
    try:
        try:
            archive = zipfile.ZipFile(io.BytesIO(plain))
        except zipfile.BadZipFile as exc:
            raise BackupError("The backup contents are damaged.") from exc
        with archive:
            members = _checked_members(archive)
            archive.extractall(staging, members)
        if not (staging / HEADER_FILE).is_file():
            raise NotAWorkspace("The backup does not contain a workspace.")
        for folder in FOLDERS:
            (staging / folder).mkdir(exist_ok=True)
        opened = Workspace.open(staging, password)          # proves the restored folder unlocks
        if opened.id != header.get("workspace_id"):
            raise BackupError("The backup does not match its contents and was not restored.")

        if target.exists():
            previous = target.with_name(f".{target.name}.replaced-{secrets.token_hex(3)}")
            target.rename(previous)
        try:
            staging.rename(target)
        except OSError:
            if previous is not None:
                previous.rename(target)
                previous = None
            raise
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        if previous is not None and previous.exists():
            shutil.rmtree(previous, ignore_errors=True)
    return Workspace.open(target, password)
