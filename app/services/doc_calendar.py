"""Document deadlines per agent owner, changed by chat prompts. Plain Python, no Qt.

Kept as one record in ``credentials/`` so it is sealed with the project key.
"""
from __future__ import annotations

import calendar
import json
import re
from datetime import date, timedelta

from . import ai
from .datastore import RecordStore, new_id

FORMATS = ("pdf", "docx")
TRIGGER = re.compile(r"\b(deadlines?|calendar)\b", re.I)
SYSTEM = """You edit a person's document deadline calendar. Today is {today}.
Current items: {items}
Answer with JSON only: {{"ops":[{{"op":"add"|"update"|"remove","id":"(update/remove)",
"title":"","due":"YYYY-MM-DD","format":"pdf"|"docx","monthly":true,"brief":"what it must contain"}}]}}
Send only the fields that change. Use format pdf unless the person names another.
If the person only asks to see the calendar, send an empty ops list."""


def _store(workspace) -> RecordStore:
    return RecordStore(workspace, "credentials")


def items(workspace) -> list[dict]:
    return list((_store(workspace).get("doc_calendar") or {}).get("items") or [])


def _save(workspace, rows: list[dict]) -> None:
    _store(workspace).put({"id": "doc_calendar", "items": rows})


def listing(workspace, owner: str) -> str:
    mine = sorted((i for i in items(workspace) if i["owner"] == owner), key=lambda i: i["due"])
    return "\n".join(f"{i['due']}  {i['title']} ({i['format'].upper()}"
                     f"{', monthly' if i['monthly'] else ''})" for i in mine) or "No deadlines yet."


def prompt(workspace, owner: str, text: str, ask=None) -> str:
    """Apply a chat request to the owner's own items and return the reply."""
    provider = ai.default_provider_id()
    if ask is None and not provider:
        return "No AI provider is set up, so the calendar was not changed."
    ask = ask or (lambda p, s: ai.generate_reply(provider, p, system=s))
    rows = items(workspace)
    mine = [{k: i[k] for k in ("id", "title", "due", "format", "monthly")}
            for i in rows if i["owner"] == owner]
    try:
        answer = ask(text, SYSTEM.format(today=date.today().strftime("%A %Y-%m-%d"),
                                         items=json.dumps(mine)))
        ops = json.loads(answer[answer.index("{"):answer.rindex("}") + 1])["ops"]
        for op in ops:
            change = {k: op[k] for k in ("title", "due", "format", "monthly", "brief") if k in op}
            if "due" in change:
                change["day"] = date.fromisoformat(change["due"]).day
            if change.get("format", "pdf") not in FORMATS:
                raise ValueError("Only PDF and DOCX are supported.")
            if op["op"] == "add":
                if not change.get("title") or "due" not in change:
                    raise ValueError("A new item needs a title and a date.")
                rows.append({"id": new_id("dl"), "owner": owner, "format": "pdf",
                             "monthly": False, "brief": "", "made": "", "tried": "", **change})
                continue
            item = next(i for i in rows if i["id"] == op.get("id") and i["owner"] == owner)
            if op["op"] == "remove":
                rows.remove(item)
            else:
                item.update(change, tried="")
    except Exception as exc:              # noqa: BLE001 - told to the person
        return f"I did not change the calendar: {str(exc) or 'item not found'}"
    _save(workspace, rows)
    return "Your document calendar:\n" + listing(workspace, owner)


def _next_month(item: dict) -> str:
    due = date.fromisoformat(item["due"])
    year, month = (due.year + 1, 1) if due.month == 12 else (due.year, due.month + 1)
    return date(year, month, min(item["day"], calendar.monthrange(year, month)[1])).isoformat()


def run_due(workspace, make, today: date) -> list[str]:
    """Call ``make(item)`` for items due by tomorrow; roll monthly items forward."""
    rows, notes, changed = items(workspace), [], False
    for item in rows:
        due = date.fromisoformat(item["due"])
        if (item["made"] != item["due"] and item["tried"] != today.isoformat()
                and today >= due - timedelta(days=1)):
            item["tried"], changed = today.isoformat(), True
            try:
                notes.append(make(item))
                item["made"] = item["due"]
            except Exception as exc:      # noqa: BLE001 - tried again tomorrow
                notes.append(f"{item['title']} was not prepared: {exc}")
        if item["monthly"] and item["made"] == item["due"] and today > date.fromisoformat(item["due"]):
            item["due"], changed = _next_month(item), True
    if changed:
        _save(workspace, rows)
    return notes
