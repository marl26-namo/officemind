"""When a workflow's schedule trigger is due.

A schedule node (see :mod:`app.services.node_config`) stores its settings in the
``.flow`` file. This module answers one question: **is this schedule due at this
minute?** It supports every mode the panel offers:

* Every N minutes / Every N hours;
* Daily, Weekly and Monthly with a list of times of day;
* a five-part cron expression (``minute hour day month weekday``).

It is a pure function of the settings and the clock, so it is easy to test and it
runs the same on Windows and Linux. Plain Python, no Qt.
"""
from __future__ import annotations

from datetime import datetime

WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def parse_time(text) -> tuple[int, int] | None:
    """``"08:30"`` -> ``(8, 30)``; ``None`` when it is not a time of day."""
    parts = str(text or "").strip().split(":")
    if len(parts) != 2:
        return None
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except (TypeError, ValueError):
        return None
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return hour, minute
    return None


def _number(value, default: int) -> int:
    try:
        return max(1, int(float(str(value).strip())))
    except (TypeError, ValueError):
        return default


def _cron_field(pattern: str, value: int, low: int, high: int) -> bool:
    """One cron field: ``*``, ``*/n``, ``a-b``, ``a,b,c`` and plain numbers."""
    pattern = str(pattern or "*").strip()
    for part in pattern.split(","):
        part = part.strip()
        if not part:
            continue
        step = 1
        if "/" in part:
            part, _, step_text = part.partition("/")
            try:
                step = max(1, int(step_text))
            except ValueError:
                step = 1
        if part == "*":
            start, end = low, high
        elif "-" in part:
            a, _, b = part.partition("-")
            try:
                start, end = int(a), int(b)
            except ValueError:
                continue
        else:
            try:
                start = end = int(part)
            except ValueError:
                continue
        if start <= value <= end and (value - start) % step == 0:
            return True
    return False


def _cron_due(expression: str, now: datetime) -> bool:
    parts = str(expression or "").split()
    if len(parts) != 5:
        return False
    minute, hour, day, month, weekday = parts
    # Cron counts Sunday as 0; Python counts Monday as 0.
    cron_weekday = (now.weekday() + 1) % 7
    return (_cron_field(minute, now.minute, 0, 59)
            and _cron_field(hour, now.hour, 0, 23)
            and _cron_field(day, now.day, 1, 31)
            and _cron_field(month, now.month, 1, 12)
            and _cron_field(weekday, cron_weekday, 0, 6))


def _inside_dates(config: dict, now: datetime) -> bool:
    """Honour the optional start and end dates (``YYYY-MM-DD``)."""
    today = now.date().isoformat()
    start = str(config.get("start") or "").strip()
    end = str(config.get("end") or "").strip()
    if start and today < start:
        return False
    if end and today > end:
        return False
    return True


def local_now(config: dict, now: datetime | None = None) -> datetime:
    """The current time in the schedule's time zone (the local clock on failure)."""
    moment = now or datetime.now()
    zone = str(config.get("timezone") or "").strip()
    if not zone or moment.tzinfo is None:
        return moment
    try:
        from zoneinfo import ZoneInfo
        return moment.astimezone(ZoneInfo(zone))
    except Exception:                     # unknown zone: keep the clock we were given
        return moment


def is_due(config: dict, now: datetime | None = None) -> bool:
    """True when this schedule should start a run at the minute of ``now``."""
    if not isinstance(config, dict):
        return False
    moment = local_now(config, now)
    if not _inside_dates(config, moment):
        return False
    mode = str(config.get("mode") or "Daily")
    if mode == "Document calendar":
        return False                    # started by doc_calendar deadlines
    if mode == "Every N minutes":
        return moment.minute % _number(config.get("every"), 1) == 0
    if mode == "Every N hours":
        return moment.minute == 0 and moment.hour % _number(config.get("every"), 1) == 0
    if mode == "Cron expression":
        return _cron_due(config.get("cron", ""), moment)
    times = [parse_time(t) for t in config.get("times") or []]
    times = [t for t in times if t is not None]
    if not times or (moment.hour, moment.minute) not in times:
        return False
    if mode == "Weekly":
        days = [str(d).strip() for d in config.get("days") or []]
        return WEEKDAY_NAMES[moment.weekday()] in days
    if mode == "Monthly":
        try:
            day = int(config.get("day_of_month", 1))
        except (TypeError, ValueError):
            day = 1
        return moment.day == max(1, min(31, day))
    return mode == "Daily"


def due_key(flow_id: str, node_id: str, now: datetime) -> str:
    """One key for one scheduled run, so the same minute never runs twice."""
    return f"{flow_id}:{node_id}:{now:%Y-%m-%dT%H:%M}"
