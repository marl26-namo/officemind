"""The schedule calendar: when each workflow will start next.

The calendar reads the schedule trigger of each workflow and works out the
occurrences for a range of days. It is the same rule the runner uses
(:mod:`app.services.run_schedule`), so the calendar cannot show a time that will
not run.

Plain Python, no Qt.
"""
from __future__ import annotations

import calendar as _calendar
from datetime import date, datetime, time, timedelta

from ...services import run_schedule

MAX_EVENTS = 2000
WEEKDAYS = run_schedule.WEEKDAY_NAMES


def _schedule_nodes(flow: dict) -> list[dict]:
    return [n for n in flow.get("nodes") or [] if n.get("type") == "schedule"]


def _number(value, default: int) -> int:
    try:
        return max(1, int(float(str(value).strip())))
    except (TypeError, ValueError):
        return default


def _times(config: dict, day: date) -> list[time]:
    """The times of day this schedule starts on ``day``."""
    mode = str(config.get("mode") or "Daily")
    if mode == "Every N minutes":
        step = _number(config.get("every"), 15)
        return [time(hour, minute) for hour in range(24)
                for minute in range(0, 60, step)][:1440 // step]
    if mode == "Every N hours":
        step = _number(config.get("every"), 1)
        return [time(hour, 0) for hour in range(0, 24, step)]
    if mode == "Cron expression":
        out = []
        for hour in range(24):
            for minute in range(60):
                moment = datetime.combine(day, time(hour, minute))
                if run_schedule._cron_due(str(config.get("cron") or ""), moment):
                    out.append(time(hour, minute))
                    if len(out) >= 96:
                        return out
        return out
    if mode == "Weekly":
        days = [str(d).strip() for d in config.get("days") or []]
        if WEEKDAYS[day.weekday()] not in days:
            return []
    if mode == "Monthly":
        try:
            wanted = max(1, min(31, int(config.get("day_of_month", 1))))
        except (TypeError, ValueError):
            wanted = 1
        if day.day != wanted:
            return []
    if mode == "Document calendar":
        return []
    out = []
    for text in config.get("times") or []:
        parsed = run_schedule.parse_time(text)
        if parsed:
            out.append(time(parsed[0], parsed[1]))
    return sorted(out)


def _inside(config: dict, day: date) -> bool:
    text = day.isoformat()
    start = str(config.get("start") or "").strip()
    end = str(config.get("end") or "").strip()
    return (not start or text >= start) and (not end or text <= end)


def events(flows: list[dict], start: datetime | None = None, *, days: int = 31,
           limit: int = MAX_EVENTS) -> list[dict]:
    """Every scheduled start in the range, oldest first."""
    moment = start or datetime.now()
    first = moment.date()
    out: list[dict] = []
    for offset in range(max(1, int(days))):
        day = first + timedelta(days=offset)
        for flow in flows:
            for node in _schedule_nodes(flow):
                config = node.get("config") or {}
                if not _inside(config, day):
                    continue
                for clock in _times(config, day):
                    when = datetime.combine(day, clock)
                    if when < moment:
                        continue
                    out.append({
                        "flow_id": flow.get("id", ""), "flow": flow.get("name", "Workflow"),
                        "node_id": node.get("id", ""), "when": when.isoformat(timespec="minutes"),
                        "title": f"{flow.get('name', 'Workflow')} starts",
                        "status": flow.get("status", ""),
                        "active": str(flow.get("status")) in ("active", "running"),
                    })
                    if len(out) >= limit:
                        return sorted(out, key=lambda e: e["when"])
    return sorted(out, key=lambda e: e["when"])


def upcoming(flows: list[dict], count: int = 10, start: datetime | None = None) -> list[dict]:
    return events(flows, start, days=31)[:max(1, int(count))]


def month(flows: list[dict], year: int, month: int, *,
          start: datetime | None = None) -> dict:
    """A month grid with the events of each day, for the calendar screen."""
    first = date(year, month, 1)
    last = date(year, month, _calendar.monthrange(year, month)[1])
    moment = start or datetime.combine(first, time(0, 0))
    rows = events(flows, moment, days=(last - first).days + 1)
    by_day: dict[str, list[dict]] = {}
    for event in rows:
        by_day.setdefault(str(event["when"])[:10], []).append(event)
    weeks = _calendar.Calendar().monthdatescalendar(first.year, first.month)
    grid = []
    for week in weeks:
        grid.append([{"date": day.isoformat(), "day": day.day,
                      "in_month": day.month == month,
                      "events": by_day.get(day.isoformat(), [])} for day in week])
    return {"year": year, "month": month, "month_name": _calendar.month_name[month],
            "grid": grid, "count": len(rows)}
