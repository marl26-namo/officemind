"""Saved conversations: every chat is kept in the project and can be reopened.

A chat is a short record with an id, a title, the mode (chat or workflow), the time it
changed and its messages. The whole list lives in one encrypted file inside the
workspace (``settings/chats.json``), so it is saved with the project and restored with a
backup. A project with no workspace keeps the chats in memory for this session only.

Plain Python, no Qt.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

FILE = "settings/chats.json"
MAX_CHATS = 60
TITLE_LENGTH = 48
MODES = ("chat", "workflow")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def title_from(text: str) -> str:
    """A short title for the chat, taken from the first words the person writes."""
    words = " ".join(str(text or "").split())
    if not words:
        return "New chat"
    return words[:TITLE_LENGTH] + ("…" if len(words) > TITLE_LENGTH else "")


class ChatStore:
    """The saved chats of one project, newest first."""

    def __init__(self, workspace=None):
        self.workspace = workspace
        self._chats: list[dict] = []
        self._load()

    # -- reading and writing the file
    def _load(self) -> None:
        data = None
        if self.workspace is not None:
            try:
                data = self.workspace.read_json(FILE)
            except Exception:              # a damaged file must not stop the assistant
                data = None
        rows = data.get("chats") if isinstance(data, dict) else None
        self._chats = [chat for chat in rows
                       if isinstance(chat, dict) and chat.get("id")] \
            if isinstance(rows, list) else []

    def _save(self) -> None:
        if self.workspace is None:
            return
        try:
            self.workspace.write_json(FILE, {"chats": self._chats})
        except Exception:                  # a chat that cannot be saved must not stop a reply
            pass

    # -- chats
    def list(self) -> list[dict]:
        """Every chat, newest first, with its title and mode (no messages)."""
        rows = sorted(self._chats, key=lambda c: c.get("updated", ""), reverse=True)
        return [{key: chat.get(key) for key in
                 ("id", "title", "mode", "created", "updated")} for chat in rows]

    def get(self, chat_id: str) -> dict | None:
        return next((chat for chat in self._chats if chat.get("id") == chat_id), None)

    def create(self, title: str = "New chat", mode: str = "chat") -> dict:
        chat = {"id": "chat_" + uuid.uuid4().hex[:10],
                "title": title_from(title) if title != "New chat" else title,
                "mode": mode if mode in MODES else "chat",
                "created": now(), "updated": now(), "messages": []}
        self._chats.insert(0, chat)
        self._chats = self._chats[:MAX_CHATS]
        self._save()
        return chat

    def append(self, chat_id: str, who: str, text: str, kind: str = "text") -> dict | None:
        """Add one line to a chat and move it to the top of the list."""
        chat = self.get(chat_id)
        text = str(text or "").strip()
        if chat is None or not text:
            return chat
        chat.setdefault("messages", []).append(
            {"who": who, "text": text, "kind": kind, "at": now()})
        chat["updated"] = now()
        if who == "user" and chat.get("title") in ("", "New chat"):
            chat["title"] = title_from(text)
        self._chats.sort(key=lambda c: c.get("updated", ""), reverse=True)
        self._save()
        return chat

    def set_mode(self, chat_id: str, mode: str) -> None:
        chat = self.get(chat_id)
        if chat is not None and mode in MODES:
            chat["mode"] = mode
            self._save()

    def rename(self, chat_id: str, title: str) -> None:
        chat = self.get(chat_id)
        if chat is not None and str(title or "").strip():
            chat["title"] = title_from(title)
            self._save()

    def delete(self, chat_id: str) -> None:
        self._chats = [chat for chat in self._chats if chat.get("id") != chat_id]
        self._save()


__all__ = ["ChatStore", "MAX_CHATS", "MODES", "TITLE_LENGTH", "title_from"]
