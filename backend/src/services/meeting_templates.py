"""Meeting templates, recurrence rules and iCalendar output. Pure functions: no database, easy to test."""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterator
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

Phase = dict[str, Any]


def phase(key: str, title: str, kind: str, minutes: int, *, agenda: bool = False, logged: bool = True, scope: str = "meeting", text: str = "") -> Phase:
    """One step of a meeting flow. `agenda` phases become agenda items; `logged` = appears in the minutes."""
    return {"key": key, "title": title, "kind": kind, "timebox_min": minutes, "agenda": agenda, "logged": logged, "scope": scope, "description": text}


SYSTEM_TEMPLATES: dict[str, dict[str, Any]] = {
    "tactical": {
        "name": "Tactical meeting",
        "meeting_type": "tactical",
        "description": "Operational synchronisation: checklist, metrics, projects and tension processing.",
        "phases": [
            phase("checkin", "Check-in round", "checkin", 5, agenda=True, logged=False, text="Everyone arrives in one sentence. Not minuted."),
            phase("checklist", "Checklist review", "checklist", 5, agenda=True, text="Recurring items: done, not done or not relevant."),
            phase("metrics", "Metrics review", "metrics", 10, agenda=True, text="KPIs against target and trend."),
            phase("projects", "Project updates", "projects", 10, agenda=True, text="Status, milestones and risks since the last meeting."),
            phase("agenda_building", "Agenda building", "custom", 5, text="Collect and prioritise tensions and topics."),
            phase("triage", "Tension processing", "tension", 30, text="Process one tension at a time to a concrete outcome."),
            phase("closing", "Closing round", "closing", 5, agenda=True, logged=False, text="A final reflection from everyone."),
        ],
        "roles": {"facilitator": True, "secretary": True},
        "decision_rules": {"mode": "facilitated", "majority_voting": False},
        "documentation": {"minutes": True, "checkin_logged": False},
    },
    "governance": {
        "name": "Governance meeting",
        "meeting_type": "governance",
        "description": "Integrative decision making on proposals that change the structure of the circle.",
        "phases": [
            phase("checkin", "Check-in round", "checkin", 5, agenda=True, logged=False),
            phase("agenda_building", "Agenda building", "custom", 5, text="Collect the proposals to be processed."),
            phase("presentation", "Presentation", "proposal", 5, scope="item", text="The proposer presents the proposal."),
            phase("clarifying", "Clarifying questions", "proposal", 10, scope="item", text="Questions only; no opinions."),
            phase("reactions", "Reaction round", "proposal", 10, scope="item", text="Each participant reacts once, without discussion."),
            phase("amendment", "Amendment", "proposal", 5, scope="item", text="The proposer may amend the proposal."),
            phase("objections", "Objection round", "proposal", 10, scope="item", text="An objection needs a reason and is tested for validity."),
            phase("integration", "Integration", "proposal", 15, scope="item", text="Resolve valid objections together with the objector."),
            phase("decision", "Decision", "proposal", 5, scope="item", text="Accept or reject: the structure changes only now."),
            phase("implementation", "Implementation", "proposal", 5, scope="item", text="Record the change and follow-up work."),
            phase("closing", "Closing round", "closing", 5, agenda=True, logged=False),
        ],
        "roles": {"facilitator": True, "secretary": True},
        "decision_rules": {"mode": "integrative", "majority_voting": False, "objection_requires_reason": True},
        "documentation": {"minutes": True, "checkin_logged": False},
    },
    "strategy": {
        "name": "Strategy meeting",
        "meeting_type": "strategy",
        "description": "Goals, portfolio, opportunities and risks with a longer horizon.",
        "phases": [
            phase("checkin", "Check-in round", "checkin", 5, agenda=True, logged=False),
            phase("goals", "Goals and OKR", "custom", 20, agenda=True),
            phase("metrics", "Metrics and finance", "metrics", 15, agenda=True),
            phase("portfolio", "Project portfolio", "projects", 20, agenda=True),
            phase("opportunities", "Opportunities", "opportunity", 20, agenda=True),
            phase("risks", "Risks", "risk", 10, agenda=True),
            phase("decisions", "Priorities and decisions", "custom", 20, agenda=True),
            phase("closing", "Closing round", "closing", 5, agenda=True, logged=False),
        ],
        "roles": {"facilitator": True, "secretary": True},
        "decision_rules": {"mode": "facilitated", "majority_voting": False},
        "documentation": {"minutes": True, "checkin_logged": False},
    },
    "retrospective": {
        "name": "Retrospective",
        "meeting_type": "retrospective",
        "description": "Collect, group and vote on observations, then agree on improvements.",
        "phases": [
            phase("checkin", "Check-in round", "checkin", 5, agenda=True, logged=False),
            phase("collect", "Collect", "retro", 10, agenda=True, text="Everyone adds notes privately; they are revealed after this phase."),
            phase("group", "Group", "retro", 10, text="Cluster notes with a common theme."),
            phase("vote", "Vote", "retro", 5, text="Dot voting on the themes that matter most."),
            phase("discuss", "Discuss", "retro", 20, text="Talk about the top themes."),
            phase("actions", "Agree on actions", "custom", 10, text="Each action becomes a regular task."),
            phase("closing", "Closing round", "closing", 5, agenda=True, logged=False),
        ],
        "roles": {"facilitator": True, "secretary": False},
        "decision_rules": {"mode": "facilitated", "majority_voting": False},
        "documentation": {"minutes": True, "checkin_logged": False},
    },
    "sync": {
        "name": "Sync meeting",
        "meeting_type": "sync",
        "description": "A short alignment with free topics and follow-ups.",
        "phases": [
            phase("checkin", "Check-in round", "checkin", 3, agenda=True, logged=False),
            phase("topics", "Topics", "custom", 20),
            phase("closing", "Closing round", "closing", 2, agenda=True, logged=False),
        ],
        "roles": {"facilitator": True, "secretary": False},
        "decision_rules": {"mode": "facilitated", "majority_voting": False},
        "documentation": {"minutes": True, "checkin_logged": False},
    },
    "general": {
        "name": "General circle meeting",
        "meeting_type": "general",
        "description": "Open circle meeting with topics.",
        "phases": [
            phase("checkin", "Check-in round", "checkin", 5, agenda=True, logged=False),
            phase("topics", "Topics", "custom", 40, agenda=True),
            phase("closing", "Closing round", "closing", 5, agenda=True, logged=False),
        ],
        "roles": {"facilitator": True, "secretary": False},
        "decision_rules": {"mode": "facilitated", "majority_voting": False},
        "documentation": {"minutes": True, "checkin_logged": False},
    },
    "custom": {
        "name": "Custom meeting",
        "meeting_type": "custom",
        "description": "Free agenda without a fixed flow.",
        "phases": [],
        "roles": {"facilitator": True, "secretary": False},
        "decision_rules": {"mode": "facilitated", "majority_voting": False},
        "documentation": {"minutes": True, "checkin_logged": False},
    },
}

RETRO_METHODS: dict[str, dict[str, Any]] = {
    "ssc": {"name": "Start, Stop, Continue", "columns": [["start", "Start"], ["stop", "Stop"], ["continue", "Continue"]]},
    "well_improve": {"name": "Went well / To improve", "columns": [["well", "Went well"], ["improve", "To improve"]]},
    "mad_sad_glad": {"name": "Mad, Sad, Glad", "columns": [["mad", "Mad"], ["sad", "Sad"], ["glad", "Glad"]]},
    "four_ls": {"name": "4 Ls", "columns": [["liked", "Liked"], ["learned", "Learned"], ["lacked", "Lacked"], ["longed", "Longed for"]]},
    "custom": {"name": "Own columns", "columns": [["a", "Column 1"], ["b", "Column 2"]]},
}

PHASE_KINDS = ("checkin", "checklist", "metrics", "projects", "tension", "custom", "closing", "proposal", "election", "opportunity", "document", "risk", "retro")


def validate_phases(phases: list[Phase]) -> str | None:
    """An error text when the phase list cannot work as a meeting flow, else None."""
    keys: set[str] = set()
    for p in phases:
        key = str(p.get("key", ""))
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,38}", key):
            return f"Invalid phase key: {key!r}"
        if key in keys:
            return f"Duplicate phase key: {key}"
        keys.add(key)
        if p.get("kind") not in PHASE_KINDS:
            return f"Invalid phase kind in {key}"
        minutes = p.get("timebox_min")
        if minutes is not None and not (isinstance(minutes, int) and 1 <= minutes <= 480):
            return f"Invalid timebox in {key}"
    return None


def agenda_from_phases(phases: list[Phase]) -> list[Phase]:
    return [p for p in phases if p.get("agenda")]


# ------------------------------------------------------------- recurrence

_WEEKDAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
MAX_ITERATIONS = 4000


def load_tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def parse_rrule(rrule: str) -> dict[str, Any]:
    """Parse the supported subset of RFC 5545: FREQ (DAILY, WEEKLY, MONTHLY), INTERVAL, BYDAY, BYMONTHDAY, COUNT, UNTIL."""
    parts: dict[str, str] = {}
    for chunk in rrule.replace("RRULE:", "").split(";"):
        if chunk.strip():
            key, _, value = chunk.partition("=")
            parts[key.strip().upper()] = value.strip().upper()
    freq = parts.get("FREQ")
    if freq not in ("DAILY", "WEEKLY", "MONTHLY"):
        raise ValueError("Only FREQ=DAILY, WEEKLY or MONTHLY is supported.")
    interval = int(parts.get("INTERVAL", "1"))
    if not 1 <= interval <= 52:
        raise ValueError("INTERVAL must be between 1 and 52.")
    byday: list[tuple[int | None, int]] = []
    for token in filter(None, parts.get("BYDAY", "").split(",")):
        m = re.fullmatch(r"([+-]?[1-5])?(MO|TU|WE|TH|FR|SA|SU)", token)
        if not m:
            raise ValueError(f"Invalid BYDAY value: {token}")
        byday.append((int(m.group(1)) if m.group(1) else None, _WEEKDAYS[m.group(2)]))
    monthday = int(parts["BYMONTHDAY"]) if "BYMONTHDAY" in parts else None
    if monthday is not None and not 1 <= monthday <= 31:
        raise ValueError("BYMONTHDAY must be between 1 and 31.")
    count = int(parts["COUNT"]) if "COUNT" in parts else None
    if count is not None and not 1 <= count <= 500:
        raise ValueError("COUNT must be between 1 and 500.")
    until: datetime | None = None
    if "UNTIL" in parts:
        raw = parts["UNTIL"].rstrip("Z")
        until = datetime.strptime(raw[:15] if "T" in raw else raw[:8], "%Y%m%dT%H%M%S" if "T" in raw else "%Y%m%d").replace(tzinfo=timezone.utc)
        if "T" not in raw:
            until += timedelta(days=1) - timedelta(seconds=1)
    return {"freq": freq, "interval": interval, "byday": byday, "bymonthday": monthday, "count": count, "until": until}


def nth_weekday(year: int, month: int, ordinal: int, weekday: int) -> date | None:
    """The n-th (1..5) or last (-1) given weekday of a month, or None when it does not exist."""
    days = [d for d in range(1, calendar.monthrange(year, month)[1] + 1) if date(year, month, d).weekday() == weekday]
    try:
        return date(year, month, days[ordinal - 1] if ordinal > 0 else days[ordinal])
    except IndexError:
        return None


def _dates(rule: dict[str, Any], start: date) -> Iterator[date]:
    interval = rule["interval"]
    if rule["freq"] == "DAILY":
        for k in range(MAX_ITERATIONS):
            yield start + timedelta(days=k * interval)
    elif rule["freq"] == "WEEKLY":
        weekdays = sorted({wd for _, wd in rule["byday"]}) or [start.weekday()]
        week0 = start - timedelta(days=start.weekday())
        for k in range(MAX_ITERATIONS):
            for wd in weekdays:
                d = week0 + timedelta(days=7 * interval * k + wd)
                if d >= start:
                    yield d
    else:
        for k in range(MAX_ITERATIONS):
            index = start.month - 1 + k * interval
            year, month = start.year + index // 12, index % 12 + 1
            candidates: list[date | None] = []
            if rule["byday"]:
                candidates = [nth_weekday(year, month, o or 1, wd) for o, wd in rule["byday"]]
            else:
                day = rule["bymonthday"] or start.day
                candidates = [date(year, month, day)] if day <= calendar.monthrange(year, month)[1] else []
            for d in sorted(c for c in candidates if c):
                if d >= start:
                    yield d


def expand_rrule(rrule: str, first_start: datetime, tz_name: str, horizon_until: datetime, limit: int = 60) -> list[datetime]:
    """Occurrences (UTC) from the first start up to the horizon. The wall-clock time in `tz_name` stays the same across DST changes."""
    rule = parse_rrule(rrule)
    tz = load_tz(tz_name)
    first_local = first_start.astimezone(tz)
    wall = first_local.time().replace(tzinfo=None)
    out: list[datetime] = []
    for d in _dates(rule, first_local.date()):
        occurrence = datetime.combine(d, wall, tzinfo=tz).astimezone(timezone.utc)
        if occurrence > horizon_until or (rule["until"] and occurrence > rule["until"]):
            break
        out.append(occurrence)
        if len(out) >= limit or (rule["count"] and len(out) >= rule["count"]):
            break
    return out


# ----------------------------------------------------------------- iCalendar


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Fold a content line at 75 octets (RFC 5545 3.1) without splitting a multi-byte character."""
    encoded = line.encode("utf-8")
    if len(encoded) <= 75:
        return line
    chunks: list[str] = []
    current = ""
    limit = 75
    for ch in line:
        if len((current + ch).encode("utf-8")) > limit:
            chunks.append(current)
            current, limit = ch, 74
        else:
            current += ch
    chunks.append(current)
    return "\r\n ".join(chunks)


def _stamp(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def build_ics(events: list[dict[str, Any]], method: str = "PUBLISH") -> str:
    """An iCalendar document. The UID of an event never changes; SEQUENCE grows with every change, so calendars update instead of duplicating."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//scch//kernel//EN", "CALSCALE:GREGORIAN", f"METHOD:{method}"]
    now = _stamp(datetime.now(timezone.utc))
    for e in events:
        lines += [
            "BEGIN:VEVENT", f"UID:{e['uid']}", f"SEQUENCE:{e.get('sequence', 0)}", f"DTSTAMP:{now}",
            f"DTSTART:{_stamp(e['start'])}", f"DTEND:{_stamp(e['end'])}", f"SUMMARY:{_escape(e['summary'])}",
            f"STATUS:{e.get('status', 'CONFIRMED')}",
        ]
        if e.get("description"):
            lines.append(f"DESCRIPTION:{_escape(e['description'])}")
        if e.get("location"):
            lines.append(f"LOCATION:{_escape(e['location'])}")
        if e.get("url"):
            lines.append(f"URL:{e['url']}")
        if e.get("organizer_email"):
            lines.append(f"ORGANIZER;CN={_escape(e.get('organizer_name') or e['organizer_email'])}:mailto:{e['organizer_email']}")
        for a in e.get("attendees", []):
            if a.get("email"):
                lines.append(f"ATTENDEE;CN={_escape(a.get('name') or a['email'])};ROLE=REQ-PARTICIPANT:mailto:{a['email']}")
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"


def meeting_event(m: dict[str, Any], *, workspace_url: str, organizer: dict[str, Any] | None, attendees: list[dict[str, Any]]) -> dict[str, Any]:
    """The calendar event of one meeting."""
    parts = [m.get("circle_name") or "", f"Workspace: {workspace_url}"]
    if m.get("teams_link"):
        parts.append(f"Teams: {m['teams_link']}")
    return {
        "uid": f"{m['ical_uid']}@kernel", "sequence": m.get("ical_sequence", 0), "start": m["scheduled_at"],
        "end": m["scheduled_at"] + timedelta(minutes=m["duration_min"]), "summary": m["title"], "description": "\n".join(p for p in parts if p),
        "location": m.get("teams_link") or "", "url": workspace_url, "status": "CANCELLED" if m["status"] == "cancelled" else "CONFIRMED",
        "organizer_name": organizer.get("name") if organizer else None, "organizer_email": organizer.get("email") if organizer else None, "attendees": attendees,
    }
