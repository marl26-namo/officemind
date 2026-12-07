"""Heuristic message understanding: intent, dates, amounts, forward targets.

Deliberately rule-based so it runs offline on the workstation and is easy to
audit. ``Engine`` accepts an optional ``classifier`` hook if an AI model should
take over for messages these rules can't place.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
WEEKDAYS = {d: i for i, d in enumerate(
    ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"])}


@dataclass
class Intent:
    name: str
    data: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------- dates
_MONTH_NAMES = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_DATE_RE = re.compile(
    r"(?P<iso>\b(?P<iy>\d{4})-(?P<im>\d{1,2})-(?P<id>\d{1,2})\b)"
    r"|(?P<dmy>\b(?P<dd>\d{1,2})/(?P<dmo>\d{1,2})/(?P<dyr>\d{4})\b)"
    rf"|(?P<dm>\b(?P<a_d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<a_m>{_MONTH_NAMES})\b(?:,?\s+(?P<a_y>\d{{4}}))?)"
    rf"|(?P<md>\b(?P<b_m>{_MONTH_NAMES})\s+(?P<b_d>\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(?P<b_y>\d{{4}}))?)"
    rf"|(?P<rel>\b(?:next\s+)?(?P<word>today|tomorrow|{'|'.join(WEEKDAYS)})\b)", re.I)


def _mk(today: date, y: int | None, m: int, d: int) -> date | None:
    try:
        if y:
            return date(y, m, d)
        candidate = date(today.year, m, d)
        return candidate if candidate >= today else date(today.year + 1, m, d)
    except ValueError:
        return None


def find_dates(text: str, today: date) -> list[date]:
    found: list[date] = []
    for m in _DATE_RE.finditer(text):
        got = None
        if m["iso"]:
            got = _mk(today, int(m["iy"]), int(m["im"]), int(m["id"]))
        elif m["dmy"]:  # day/month/year, not US month/day
            got = _mk(today, int(m["dyr"]), int(m["dmo"]), int(m["dd"]))
        elif m["dm"]:
            got = _mk(today, int(m["a_y"]) if m["a_y"] else None,
                      MONTHS[m["a_m"][:3].lower()], int(m["a_d"]))
        elif m["md"]:
            got = _mk(today, int(m["b_y"]) if m["b_y"] else None,
                      MONTHS[m["b_m"][:3].lower()], int(m["b_d"]))
        elif m["rel"]:
            word = m["word"].lower()
            if word == "today":
                got = today
            elif word == "tomorrow":
                got = today + timedelta(days=1)
            else:
                ahead = (WEEKDAYS[word] - today.weekday()) % 7
                got = today + timedelta(days=ahead or 7)
        if got:
            found.append(got)
    return found


def add_working_days(start: date, days: int, holidays: set[date] = frozenset()) -> date:
    """Last day of a block of ``days`` working days that begins on ``start``."""
    current, counted = start, 1 if is_working(start, holidays) else 0
    while counted < days:
        current += timedelta(days=1)
        if is_working(current, holidays):
            counted += 1
    return current


def is_working(day: date, holidays: set[date] = frozenset()) -> bool:
    return day.weekday() < 5 and day not in holidays


def working_days(start: date, end: date, holidays: set[date] = frozenset()) -> int:
    return sum(is_working(start + timedelta(days=i), holidays)
               for i in range((end - start).days + 1))


def parse_leave_dates(text: str, today: date, holidays: set[date] = frozenset()) -> tuple[date, date] | None:
    dates = find_dates(text, today)
    duration = re.search(r"\b(?:for\s+)?(\d{1,3})\s*(?:working\s+|business\s+)?days?\b", text, re.I)
    if not dates:
        return None
    start = dates[0]
    if len(dates) >= 2:
        end = dates[1]
        if end < start:  # "from 28 Dec to 3 Jan" parsed in one year
            return None
        return start, end
    if duration:
        return start, add_working_days(start, int(duration.group(1)), holidays)
    return start, start


# ---------------------------------------------------------------- amounts
_CUR = r"(USD|MWK|ZAR|EUR|GBP|KES|TZS|ZMW|UGX|\$|€|£|MK|K)"
_NUM = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s?(k|m)?\b"
_AMOUNT_RE = re.compile(rf"(?:\b{_CUR}\s?{_NUM})|(?:{_CUR}\s?{_NUM})|(?:\b{_NUM}\s?{_CUR}\b)", re.I)
_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "MK": "MWK", "K": "MWK"}


def parse_amount(text: str) -> tuple[float, str] | None:
    """Amount with an explicit currency; plain numbers are ignored on purpose."""
    best = None
    for m in _AMOUNT_RE.finditer(text):
        groups = m.groups()
        if groups[0]:
            cur, num, suf = groups[0], groups[1], groups[2]
        elif groups[3]:
            cur, num, suf = groups[3], groups[4], groups[5]
        else:
            num, suf, cur = groups[6], groups[7], groups[8]
        value = float(num.replace(",", ""))
        value *= {"k": 1_000, "m": 1_000_000}.get((suf or "").lower(), 1)
        cur = _SYMBOLS.get(cur.upper() if cur.upper() in ("MK", "K") else cur, cur.upper())
        if best is None or value > best[0]:
            best = (value, cur)
    return best


# ---------------------------------------------------------------- intents
DECISION_RE = re.compile(
    r"^\s*(approve|approved|yes|ok|okay|confirm|reject|rejected|decline|deny|denied|no)\b[\s:,.-]*"
    r"(?:#?([a-z]{2,4})-?(\d+)|#?(\d+))?[\s:,.-]*(.*)$", re.I | re.S)
WEAK_WORDS = {"yes", "ok", "okay", "confirm", "no"}
APPROVE_WORDS = {"approve", "approved", "yes", "ok", "okay", "confirm"}
CODE_PREFIX = {"leave": "LV", "document": "DOC", "transaction": "TXN", "forward": "FWD", "custom": "REQ"}


def request_code(kind: str, request_id: int) -> str:
    return f"{CODE_PREFIX.get(kind, 'REQ')}-{request_id}"


def parse_decision(text: str) -> dict[str, Any] | None:
    first = text.strip().splitlines()[0] if text.strip() else ""
    m = DECISION_RE.match(first)
    if not m:
        return None
    word = m.group(1).lower()
    number = m.group(3) or m.group(4)
    if m.group(2) and m.group(2).upper() not in CODE_PREFIX.values():
        return None  # "no thanks" etc.: the word after isn't a request code
    comment = m.group(5).strip()[:300]
    if word in WEAK_WORDS and not number and comment:
        return None  # "no thanks", "ok see you then": not an answer to a request
    return {"approve": word in APPROVE_WORDS, "request_id": int(number) if number else None,
            "comment": comment}


LEAVE_TYPES = [("sick", r"\bsick|ill\b|unwell|doctor|medical"), ("maternity", r"maternity"),
               ("paternity", r"paternity"), ("compassionate", r"compassionate|bereave|funeral"),
               ("unpaid", r"unpaid"), ("annual", r"annual|vacation|holiday")]
_LEAVE_NOUN = re.compile(r"\b(leave|vacation|time off|day off|days off|off sick|holiday)\b", re.I)
_LEAVE_CUE = re.compile(r"\b(need|request|apply|applying|take|taking|want|book|going|would like|"
                        r"i'll be|i will be|off sick|requesting|put me down)\b", re.I)
_FORWARD_PATTERNS = [
    re.compile(r"^\s*(?:please\s+)?(?:forward|pass on|relay|send)\s+(?:this|it|that|the\s+\w+)?\s*"
               r"(?:message\s+|email\s+|mail\s+)?to\s+(?P<t>[^:,\n-]{2,60}?)\s*(?:[:,\n-]+\s*(?P<m>.*))?$", re.I | re.S),
    re.compile(r"^\s*(?:please\s+)?let\s+(?P<t>[^:,\n]{2,60}?)\s+know\s+(?:that\s+)?(?P<m>.+)$", re.I | re.S),
    re.compile(r"^\s*(?:please\s+)?(?:tell|inform|notify)\s+(?P<t>[^:,\n]{2,60}?)\s+"
               r"(?:know\s+)?(?:that\s+)?(?P<m>.+)$", re.I | re.S),
    re.compile(r"^\s*(?:please\s+)?(?:ask)\s+(?P<t>[^:,\n]{2,60}?)\s+(?P<m>(?:to|if|whether|about)\b.+)$", re.I | re.S),
    re.compile(r"^\s*(?:please\s+)?(?:message|email|whatsapp|send)\s+(?P<t>[^:,\n]{2,60}?)\s*[:,-]\s*(?P<m>.+)$", re.I | re.S),
]
_TX_NOUN = re.compile(r"\b(payment|pay|invoice|expense|purchase order|purchase|reimburse\w*|refund|"
                      r"transfer|requisition|petty cash|budget|po)\b", re.I)
_DOC_VERB = re.compile(r"\b(approve|approval|sign|review|authori[sz]e|sign off|countersign)\b", re.I)
_DOC_NOUN = re.compile(r"\b(document|contract|report|policy|proposal|letter|memo|agreement|draft|"
                       r"file|attachment|attached|doc|minutes)\b", re.I)


def parse_intent(text: str, today: date, has_attachments: bool = False,
                 holidays: set[date] = frozenset()) -> Intent:
    body = text.strip()
    low = body.lower()
    if re.fullmatch(r"(help|menu|\?|hi|hello|hey)[!. ]*", low):
        return Intent("help")
    cancel = re.match(r"^\s*cancel\b[\s:#-]*(?:[a-z]{2,4}-?)?(\d+)?", low)
    if cancel:
        return Intent("cancel", {"request_id": int(cancel.group(1)) if cancel.group(1) else None})
    if re.search(r"\b(leave balance|days? (?:of leave )?(?:left|remaining)|how many (?:leave )?days)\b", low):
        return Intent("balance")
    if re.fullmatch(r"(status|my requests|pending|what'?s pending)[?! .]*", low):
        return Intent("status")
    for pattern in _FORWARD_PATTERNS:
        m = pattern.match(body)
        if m:
            return Intent("forward_message", {"target_text": m["t"].strip(),
                                              "message": (m["m"] or "").strip()})
    if _LEAVE_NOUN.search(body) and (_LEAVE_CUE.search(body) or find_dates(body, today)):
        kind = next((name for name, rx in LEAVE_TYPES if re.search(rx, low)), "annual")
        dates = parse_leave_dates(body, today, holidays)
        data: dict[str, Any] = {"leave_type": kind, "reason": body[:300]}
        if dates:
            data.update(start=dates[0].isoformat(), end=dates[1].isoformat(),
                        days=working_days(dates[0], dates[1], holidays))
        return Intent("leave_request", data)
    amount = parse_amount(body)
    if amount or (_TX_NOUN.search(body) and _DOC_VERB.search(body)):
        data = {"title": body.splitlines()[0][:120]}
        if amount:
            data.update(amount=amount[0], currency=amount[1])
        return Intent("transaction_approval", data)
    if _DOC_VERB.search(body) and (_DOC_NOUN.search(body) or has_attachments):
        return Intent("document_approval", {"title": body.splitlines()[0][:120]})
    return Intent("unknown")
