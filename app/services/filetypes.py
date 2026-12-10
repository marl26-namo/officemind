"""Give ``.flow`` and ``.omb`` files the OfficeMind icon and open them with OfficeMind.

The installer (OfficeMindAI.iss) registers these for all users. This module repeats it
for the current user the first time the installed app runs, so portable copies and
moved installs keep working. It only acts on Windows, only for the packaged app
(never when running from source), and only touches ``HKEY_CURRENT_USER``.
"""
from __future__ import annotations

import sys
from pathlib import Path

from .workspace import BACKUP_EXTENSION, FLOW_EXTENSION

FILE_TYPES = {
    FLOW_EXTENSION: ("OfficeMind.Flow", "OfficeMind workflow", "flow.ico"),
    BACKUP_EXTENSION: ("OfficeMind.Backup", "OfficeMind backup", "omb.ico"),
}


def register_file_types() -> bool:
    """Register the file types for this user. Returns True when something was written."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return False
    try:
        import ctypes
        import winreg
    except ImportError:                       # pragma: no cover - Windows only
        return False
    exe = Path(sys.executable)
    icons = Path(getattr(sys, "_MEIPASS", exe.parent)) / "assets" / "filetypes"
    changed = False
    try:
        for extension, (prog_id, description, icon) in FILE_TYPES.items():
            base = rf"Software\Classes\{prog_id}"
            wanted = {
                rf"Software\Classes\{extension}": prog_id,
                base: description,
                rf"{base}\DefaultIcon": str(icons / icon),
                rf"{base}\shell\open\command": f'"{exe}" "%1"',
            }
            for key_path, value in wanted.items():
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                    try:
                        current = winreg.QueryValueEx(key, "")[0]
                    except FileNotFoundError:
                        current = None
                    if current != value:
                        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, value)
                        changed = True
        if changed:                           # tell Explorer to refresh icons
            ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    except OSError:
        return False
    return changed
