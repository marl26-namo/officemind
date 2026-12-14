"""Google Calendar: create, update, delete and list events."""
from __future__ import annotations

from urllib.parse import quote

from ..base import ActionError, ActionSpec, InputField
from .google import GoogleIntegration

_CALENDAR = InputField("calendar_id", "Calendar", default="primary",
                       help="'primary' is the calendar of the signed-in account.")
_CREATE = (
    _CALENDAR,
    InputField("summary", "Event title", required=True),
    InputField("start", "Starts", required=True,
               help="2026-12-11T09:00:00 for a time, or 2026-12-11 for a whole day."),
    InputField("end", "Ends", required=True),
    InputField("timezone", "Time zone", default="Africa/Blantyre"),
    InputField("description", "Description", "textarea"),
    InputField("location", "Location"),
)
_UPDATE = (
    _CALENDAR,
    InputField("event_id", "Event ID", required=True),
    InputField("summary", "New title"),
    InputField("start", "New start"),
    InputField("end", "New end"),
    InputField("description", "New description", "textarea"),
)
_DELETE = (_CALENDAR, InputField("event_id", "Event ID", required=True))
_LIST = (
    _CALENDAR,
    InputField("query", "Search text (optional)"),
    InputField("limit", "How many events", "number", default=10),
)


def _when(value: str, timezone: str) -> dict:
    text = str(value or "").strip()
    if not text:
        return {}
    if "T" in text:
        out = {"dateTime": text}
        if timezone:
            out["timeZone"] = timezone
        return out
    return {"date": text}


class GoogleCalendarIntegration(GoogleIntegration):
    key = "google_calendar"
    name = "Google Calendar"
    description = "Create, update, delete and list calendar events."
    category = "Calendar"
    connection_type = "Google Calendar"
    color = "#4285f4"
    glyph = "clock"

    def actions(self) -> tuple:
        return (
            ActionSpec("create", "Create event", "Add one event.", _CREATE, "event",
                       changes_data=True),
            ActionSpec("update", "Update event", "Change an existing event.", _UPDATE, "event",
                       changes_data=True),
            ActionSpec("delete", "Delete event", "Remove one event.", _DELETE, "result",
                       changes_data=True),
            ActionSpec("list", "List events", "Read the next events.", _LIST, "events"),
        )

    def execute(self, action, inputs, context, http):
        token = context.get("token") or ""
        calendar = quote(str(inputs.get("calendar_id") or "primary"), safe="")
        base = f"/calendar/v3/calendars/{calendar}/events"
        if action == "create":
            body = {"summary": inputs.get("summary", ""),
                    "start": _when(inputs.get("start"), inputs.get("timezone", "")),
                    "end": _when(inputs.get("end"), inputs.get("timezone", ""))}
            for key in ("description", "location"):
                if inputs.get(key):
                    body[key] = inputs[key]
            if not body["start"] or not body["end"]:
                raise ActionError("Enter when the event starts and ends.")
            answer = self.call(http, "POST", base, token, json_body=body)
            return _event(answer.data or {})
        if action in ("update", "delete"):
            event_id = str(inputs.get("event_id") or "").strip()
            if not event_id:
                raise ActionError("Enter the event ID.")
            path = f"{base}/{quote(event_id, safe='')}"
            if action == "delete":
                self.call(http, "DELETE", path, token)
                return {"deleted": event_id}
            body = {}
            if inputs.get("summary"):
                body["summary"] = inputs["summary"]
            if inputs.get("description"):
                body["description"] = inputs["description"]
            if inputs.get("start"):
                body["start"] = _when(inputs["start"], inputs.get("timezone", ""))
            if inputs.get("end"):
                body["end"] = _when(inputs["end"], inputs.get("timezone", ""))
            if not body:
                raise ActionError("Change at least one field of the event.")
            answer = self.call(http, "PATCH", path, token, json_body=body)
            return _event(answer.data or {})
        limit = max(1, min(250, int(inputs.get("limit") or 10)))
        params = {"maxResults": limit, "singleEvents": "true", "orderBy": "startTime"}
        if inputs.get("query"):
            params["q"] = inputs["query"]
        answer = self.call(http, "GET", base, token, params=params)
        items = (answer.data or {}).get("items") or []
        return {"events": [_event(item) for item in items], "count": len(items)}


def _event(raw: dict) -> dict:
    start = raw.get("start") or {}
    end = raw.get("end") or {}
    return {"id": raw.get("id", ""), "status": raw.get("status", ""),
            "summary": raw.get("summary", ""), "description": raw.get("description", ""),
            "location": raw.get("location", ""),
            "start": start.get("dateTime") or start.get("date") or "",
            "end": end.get("dateTime") or end.get("date") or "",
            "link": raw.get("htmlLink", "")}


INTEGRATIONS = (GoogleCalendarIntegration(),)
