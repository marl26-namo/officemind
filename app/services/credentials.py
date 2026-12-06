"""Provider API-key access through Windows Credential Manager or environment."""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes


class _FileTime(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", _FileTime),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def get_provider_key(variable: str) -> str | None:
    value = os.environ.get(variable)
    if value:
        return value
    if os.name != "nt":
        return None
    credential = ctypes.POINTER(_Credential)()
    api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.POINTER(ctypes.POINTER(_Credential))]
    api.CredReadW.restype = wintypes.BOOL
    if not api.CredReadW(f"OfficeMindAI/{variable}", 1, 0, ctypes.byref(credential)):
        return None
    try:
        blob = ctypes.string_at(credential.contents.CredentialBlob,
                                credential.contents.CredentialBlobSize)
        return blob.decode("utf-16-le")
    finally:
        api.CredFree.argtypes = [ctypes.c_void_p]
        api.CredFree.restype = None
        api.CredFree(credential)


def save_provider_key(variable: str, value: str) -> None:
    if os.name != "nt":
        raise OSError("Secure API-key storage is available on Windows; use environment variables elsewhere.")
    if len(value.encode("utf-16-le")) > 2560:
        raise ValueError("API key exceeds the Windows Credential Manager size limit.")
    blob = ctypes.create_string_buffer(value.encode("utf-16-le"))
    credential = _Credential()
    credential.Flags = 0
    credential.Type = 1
    credential.TargetName = f"OfficeMindAI/{variable}"
    credential.Comment = "OfficeMind AI provider key"
    credential.CredentialBlobSize = len(value.encode("utf-16-le"))
    credential.CredentialBlob = ctypes.cast(blob, ctypes.POINTER(ctypes.c_ubyte))
    credential.Persist = 2
    credential.AttributeCount = 0
    credential.Attributes = None
    credential.TargetAlias = None
    credential.UserName = "OfficeMind AI"
    api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    api.CredWriteW.argtypes = [ctypes.POINTER(_Credential), wintypes.DWORD]
    api.CredWriteW.restype = wintypes.BOOL
    if not api.CredWriteW(ctypes.byref(credential), 0):
        raise ctypes.WinError(ctypes.get_last_error())


def delete_provider_key(variable: str) -> None:
    if os.name != "nt":
        raise OSError("Secure API-key storage is available on Windows; use environment variables elsewhere.")
    api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    api.CredDeleteW.restype = wintypes.BOOL
    if not api.CredDeleteW(f"OfficeMindAI/{variable}", 1, 0):
        error = ctypes.get_last_error()
        if error != 1168:  # ERROR_NOT_FOUND
            raise ctypes.WinError(error)
