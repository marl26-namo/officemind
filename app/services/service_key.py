"""The service key: the workspace password, locked by the operating system.

The background service must open the workspace at boot, with no person there to
type the password. The admin saves the password once. On Windows, DPAPI
(``CryptProtectData``, user scope) encrypts it for that Windows account only, so
another account cannot read it. On other systems this module refuses for now; the
service then needs ``--password`` or ``OFFICEMIND_WORKSPACE_PASSWORD``.

Plain Python, no Qt.
"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes
from pathlib import Path

FILE_NAME = "settings/service_key.bin"
_ENTROPY = b"OfficeMind service key v1"


class KeyStoreError(RuntimeError):
    """The OS store cannot hold the key. The message is safe to show a person."""


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes):
    buffer = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))), buffer


def _dpapi(data: bytes, protect: bool) -> bytes:
    if os.name != "nt":
        raise KeyStoreError(
            "This system has no built-in key store yet. Start the service with "
            "--password or OFFICEMIND_WORKSPACE_PASSWORD.")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    source, _keep = _blob(data)
    entropy, _keep2 = _blob(_ENTROPY)
    out = _Blob()
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not call(ctypes.byref(source), None, ctypes.byref(entropy), None, None, 0,
                ctypes.byref(out)):
        raise KeyStoreError("Windows did not protect the service key.")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def path_of(workspace) -> Path:
    return Path(workspace.folder("settings")) / "service_key.bin"


def available() -> bool:
    """True when this system can keep the key for the service."""
    return os.name == "nt"


def save(workspace, password: str) -> Path:
    """Keep the password for the service, locked to this OS account."""
    if not available():
        raise KeyStoreError("This system has no built-in key store yet.")
    target = path_of(workspace)
    target.write_bytes(_dpapi(str(password).encode("utf-8"), protect=True))
    return target


def load(workspace) -> str:
    """The saved password, or '' when there is none this account can read."""
    target = path_of(workspace)
    if not target.exists():
        return ""
    try:
        return _dpapi(target.read_bytes(), protect=False).decode("utf-8")
    except (OSError, KeyStoreError, UnicodeDecodeError):
        return ""


def clear(workspace) -> None:
    try:
        path_of(workspace).unlink()
    except FileNotFoundError:
        pass


__all__ = ["FILE_NAME", "KeyStoreError", "available", "clear", "load", "path_of", "save"]
