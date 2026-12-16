"""Meeting minutes: assembled from what happened in the meeting, edited as versions, rendered as text and PDF.

Tasks, decisions and governance changes appear as REFERENCES (id and the title at that time); the minutes never copy them
as new records. KPI values are written into the minutes when they are generated, so a later change of a KPI does not
rewrite what was discussed. Finance, restricted documents and monetary values are never part of minutes.
"""

from __future__ import annotations

import copy
import logging
from datetime import datetime
from typing import Any
from uuid import UUID

from services import meeting_registry as reg
from services.ctx import Ctx
from services.dbx import jb, q, q1, x

logger = logging.getLogger(__name__)

QUIET_KINDS = ("checkin", "closing")  # not minuted beyond the fact that they happened

LABELS: dict[str, dict[str, str]] = {
    "en": {
        "minutes": "Minutes", "circle": "Circle", "date": "Date", "duration": "Duration", "minutes_short": "min", "facilitator": "Facilitator", "secretary": "Secretary",
        "participants": "Participants", "guests": "Guests", "absent": "absent", "summary": "Summary", "agenda": "Agenda", "kpis": "KPIs", "projects": "Projects",
        "decisions": "Decisions", "governance": "Governance changes", "tasks": "Follow-up actions", "outcomes": "Other outcomes", "open_tensions": "Open tensions", "deferred": "Deferred topics",
        "retro": "Retrospective themes", "notes": "Notes", "outcome": "Outcome", "due": "due", "status": "Status", "target": "target", "version": "Version", "none": "None",
    },
    "de": {
        "minutes": "Protokoll", "circle": "Kreis", "date": "Datum", "duration": "Dauer", "minutes_short": "Min.", "facilitator": "Moderation", "secretary": "Protokoll",
        "participants": "Teilnehmende", "guests": "Gäste", "absent": "abwesend", "summary": "Zusammenfassung", "agenda": "Agenda", "kpis": "Kennzahlen", "projects": "Projekte",
        "decisions": "Entscheidungen", "governance": "Governance-Änderungen", "tasks": "Folgemaßnahmen", "outcomes": "Weitere Ergebnisse", "open_tensions": "Offene Spannungen", "deferred": "Zurückgestellte Themen",
        "retro": "Themen der Retrospektive", "notes": "Notizen", "outcome": "Ergebnis", "due": "fällig", "status": "Status", "target": "Ziel", "version": "Version", "none": "Keine",
    },
}


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else (str(value) if value is not None and not isinstance(value, (str, int, float, bool, list, dict)) else value)


def actual_minutes(started: datetime | None, ended: datetime | None, paused_seconds: int = 0) -> int | None:
    if started is None or ended is None:
        return None
    return max(0, round(((ended - started).total_seconds() - paused_seconds) / 60))


def build_content(parts: dict[str, Any]) -> dict[str, Any]:
    """Assemble the minutes from the gathered parts. Pure: no database access."""
    m = parts["meeting"]
    agenda = []
    deferred = []
    for a in parts["agenda"]:
        quiet = a["kind"] in QUIET_KINDS
        entry = {
            "id": str(a["id"]), "position": a["position"], "title": a["title"], "kind": a["kind"], "status": a["status"], "deferred": bool(a.get("deferred")),
            "notes": "" if quiet else (a.get("notes") or ""), "outcome": "" if quiet else (a.get("outcome") or ""), "proposer": a.get("proposer_name"),
        }
        agenda.append(entry)
        if not quiet and (a["status"] != "done" or a.get("deferred")):
            deferred.append({"id": str(a["id"]), "title": a["title"]})
    return {
        "meeting": {
            "id": str(m["id"]), "title": m["title"], "type": m["meeting_type"], "template": m.get("template_key"), "circle": parts.get("circle_name"),
            "scheduled_at": _iso(m["scheduled_at"]), "started_at": _iso(m.get("started_at")), "ended_at": _iso(m.get("ended_at")),
            "planned_min": m["duration_min"], "actual_min": actual_minutes(m.get("started_at"), m.get("ended_at"), m.get("paused_seconds") or 0),
        },
        "facilitator": parts.get("facilitator_name"), "secretary": parts.get("secretary_name"),
        "participants": [{"name": p["name"], "attended": bool(p["attended"]), "participation": p["participation"]} for p in parts["participants"]],
        "guests": [{"name": g["name"], "company": g.get("company")} for g in parts["guests"]],
        "summary": "",
        "agenda": agenda,
        "kpis": parts.get("kpis", []),
        "projects": parts.get("projects", []),
        "decisions": [{"id": str(d["id"]), "title": d["title"], "outcome": d["outcome"], "rationale": d.get("rationale") or "", "decided_by": d.get("decided_by_name")} for d in parts["decisions"]],
        "governance_changes": [{"id": str(c["id"]), "summary": c["summary"], "entity_type": c["entity_type"], "op": c["op"], "proposal": c.get("proposal_title")} for c in parts["governance_changes"]],
        "tasks": [{"id": str(t["id"]), "title": t["title"], "assignee": t.get("assignee_name"), "due_date": _iso(t.get("due_date"))} for t in parts["tasks"]],
        "outcomes": [{"id": str(o["id"]), "type": o["outcome_type"], "title": o["title"], "status": o["status"]} for o in parts.get("outcomes", []) if o["outcome_type"] not in ("task", "decision", "proposal")],
        "open_tensions": [{"id": str(t["id"]), "title": t["title"], "priority": t["priority"]} for t in parts["open_tensions"]],
        "deferred": deferred,
        "retro": parts.get("retro", []),
    }


EDITABLE_NOTE_KEYS = ("notes", "outcome")


def apply_edits(content: dict[str, Any], summary: str | None, agenda_notes: dict[str, dict[str, str]] | None) -> dict[str, Any]:
    """A corrected copy of the minutes: only the summary and the notes/outcome of agenda items can be edited by hand."""
    out = copy.deepcopy(content)
    if summary is not None:
        out["summary"] = summary
    for item in out["agenda"]:
        edit = (agenda_notes or {}).get(item["id"])
        if edit and item["kind"] not in QUIET_KINDS:
            for key in EDITABLE_NOTE_KEYS:
                if key in edit:
                    item[key] = edit[key]
    return out


# ---------------------------------------------------------------------- output


def to_lines(content: dict[str, Any], lang: str = "en") -> list[tuple[str, str]]:
    """The minutes as (style, text) lines; style is h1, h2, p, li or meta. Shared by the text and the PDF output."""
    t = LABELS.get(lang, LABELS["en"])
    m = content["meeting"]
    lines: list[tuple[str, str]] = [("h1", f"{t['minutes']}: {m['title']}")]
    when = (m.get("scheduled_at") or "")[:16].replace("T", " ")
    dur = f"{m['actual_min']} {t['minutes_short']}" if m.get("actual_min") is not None else f"{m['planned_min']} {t['minutes_short']}"
    lines.append(("meta", f"{t['circle']}: {m.get('circle') or '-'}   {t['date']}: {when}   {t['duration']}: {dur}"))
    lines.append(("meta", f"{t['facilitator']}: {content.get('facilitator') or '-'}   {t['secretary']}: {content.get('secretary') or '-'}"))
    people = ", ".join(p["name"] + (f" ({t['absent']})" if not p["attended"] else "") for p in content["participants"])
    lines += [("h2", t["participants"]), ("p", people or t["none"])]
    if content["guests"]:
        lines += [("h2", t["guests"]), ("p", ", ".join(g["name"] + (f" ({g['company']})" if g.get("company") else "") for g in content["guests"]))]
    if content.get("summary"):
        lines += [("h2", t["summary"]), ("p", content["summary"])]
    lines.append(("h2", t["agenda"]))
    for a in content["agenda"]:
        lines.append(("li", f"{a['position'] + 1}. {a['title']}"))
        if a.get("notes"):
            lines.append(("p", f"{t['notes']}: {a['notes']}"))
        if a.get("outcome"):
            lines.append(("p", f"{t['outcome']}: {a['outcome']}"))
    sections: list[tuple[str, list[str]]] = [
        (t["kpis"], [f"{k['name']}: {k['current_value']} {k.get('unit') or ''} ({t['target']} {k['target_value']})".replace("  ", " ") for k in content["kpis"]]),
        (t["projects"], [f"{p['name']} ({p['status']})" for p in content["projects"]]),
        (t["decisions"], [d["title"] + (f" - {d['rationale']}" if d.get("rationale") else "") for d in content["decisions"]]),
        (t["governance"], [c["summary"] for c in content["governance_changes"]]),
        (t["tasks"], [f"{x['title']}" + (f" ({x['assignee']})" if x.get("assignee") else "") + (f", {t['due']} {x['due_date'][:10]}" if x.get("due_date") else "") for x in content["tasks"]]),
        (t["outcomes"], [f"{o['title']} ({o['type']})" for o in content.get("outcomes", [])]),
        (t["open_tensions"], [f"{x['title']} ({x['priority']})" for x in content["open_tensions"]]),
        (t["deferred"], [d["title"] for d in content["deferred"]]),
        (t["retro"], [f"{r['title']} ({r['votes']})" for r in content.get("retro", [])]),
    ]
    for title, entries in sections:
        if entries:
            lines.append(("h2", title))
            lines += [("li", e) for e in entries]
    return lines


def render_text(content: dict[str, Any], lang: str = "en") -> str:
    prefix = {"h1": "# ", "h2": "\n## ", "p": "", "li": "- ", "meta": ""}
    return "\n".join(prefix[s] + text for s, text in to_lines(content, lang)) + "\n"


def _latin1(text: str) -> str:
    """The built-in PDF fonts cover Latin-1; typographic characters outside it are replaced by plain ones."""
    table = {"–": "-", "—": "-", "‘": "'", "’": "'", "“": '"', "”": '"', "…": "...", "\u2192": "->", "€": "EUR"}
    return "".join(table.get(c, c) for c in text).encode("latin-1", "replace").decode("latin-1")


def render_pdf(content: dict[str, Any], lang: str = "en") -> bytes:
    from fpdf import FPDF  # imported here so the rest of the module works without the PDF library

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_margins(18, 16, 18)
    pdf.set_x(18)
    styles = {"h1": ("Helvetica", "B", 17, 9), "h2": ("Helvetica", "B", 12, 7), "p": ("Helvetica", "", 10, 5), "li": ("Helvetica", "", 10, 5), "meta": ("Helvetica", "", 9, 5)}
    for style, text in to_lines(content, lang):
        font, weight, size, height = styles[style]
        pdf.set_font(font, weight, size)
        if style == "h2":
            pdf.ln(3)
        if style == "li":
            pdf.set_x(24)
            pdf.multi_cell(0, height, _latin1("- " + text), new_x="LMARGIN", new_y="NEXT")
        else:
            pdf.multi_cell(0, height, _latin1(text), new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


# ------------------------------------------------------------------- gathering


async def _kpis(db, ctx: Ctx, m: dict, phases: list[dict]) -> list[dict[str, Any]]:
    ids: list[UUID] = []
    if any(p.get("kind") == "metrics" for p in phases):
        ids += [r["id"] for r in await q(db, "SELECT id FROM metrics WHERE circle_id = :c AND organization_id = :o AND deleted_at IS NULL ORDER BY name", c=m["circle_id"], o=ctx.org_id)]
    ids += [r["entity_id"] for r in await q(db, "SELECT entity_id FROM meeting_entity_refs WHERE meeting_id = :m AND entity_type = 'metric' AND deleted_at IS NULL", m=m["id"])]
    out: list[dict[str, Any]] = []
    for mid in dict.fromkeys(ids):
        card = await reg.load(db, ctx, "metric", mid)
        if card:
            s = card["summary"]
            out.append({"id": card["entity_id"], "name": card["title"], "unit": s["unit"], "current_value": float(s["current_value"]), "target_value": float(s["target_value"]), "deviation": s["deviation"]})
    return out


async def _projects(db, ctx: Ctx, m: dict, phases: list[dict]) -> list[dict[str, Any]]:
    ids: list[UUID] = []
    if any(p.get("kind") == "projects" for p in phases):
        ids += [r["id"] for r in await q(db, "SELECT id FROM projects WHERE circle_id = :c AND organization_id = :o AND deleted_at IS NULL AND status IN ('planned','active','on_hold') ORDER BY name", c=m["circle_id"], o=ctx.org_id)]
    ids += [r["entity_id"] for r in await q(db, "SELECT entity_id FROM meeting_entity_refs WHERE meeting_id = :m AND entity_type = 'project' AND deleted_at IS NULL", m=m["id"])]
    out = []
    for pid in dict.fromkeys(ids):
        card = await reg.load(db, ctx, "project", pid)
        if card:
            out.append({"id": card["entity_id"], "name": card["title"], "status": card["status"], "overdue_milestones": card["summary"]["overdue_milestones"]})
    return out


async def _retro(db, meeting_id: UUID) -> list[dict[str, Any]]:
    """Themes (clusters or single notes) with their dots; authors are never written down."""
    rows = await q(
        db,
        """SELECT r.id, r.body, r.column_key, r.group_id, (SELECT COUNT(*) FROM retro_votes v WHERE v.item_id = r.id) AS votes
           FROM retro_items r WHERE r.meeting_id = :m AND r.deleted_at IS NULL ORDER BY r.created_at""",
        m=meeting_id,
    )
    heads = [r for r in rows if r["group_id"] is None]
    out = []
    for h in heads:
        members = [r["body"] for r in rows if r["group_id"] == h["id"]]
        out.append({"title": " / ".join([h["body"], *members]), "column": h["column_key"], "votes": int(h["votes"])})
    return sorted(out, key=lambda r: -r["votes"])


async def gather(db, ctx: Ctx, m: dict) -> dict[str, Any]:
    mid = m["id"]
    phases = m["phases_snapshot"] or []
    circle = await q1(db, "SELECT name FROM circles WHERE id = :c", c=m["circle_id"])
    fac = await q1(db, "SELECT display_name FROM users WHERE id = :u", u=m["facilitator_id"]) if m["facilitator_id"] else None
    sec = await q1(db, "SELECT display_name FROM users WHERE id = :u", u=m["secretary_id"]) if m["secretary_id"] else None
    return {
        "meeting": m, "circle_name": circle["name"] if circle else None, "facilitator_name": fac["display_name"] if fac else None, "secretary_name": sec["display_name"] if sec else None,
        "participants": await q(db, "SELECT u.display_name AS name, mp.attended, mp.participation FROM meeting_participants mp JOIN users u ON u.id = mp.user_id WHERE mp.meeting_id = :m ORDER BY u.display_name", m=mid),
        "guests": await q(db, "SELECT name, company FROM meeting_guests WHERE meeting_id = :m ORDER BY name", m=mid),
        "agenda": await q(db, "SELECT a.*, u.display_name AS proposer_name FROM agenda_items a LEFT JOIN users u ON u.id = a.proposer_id WHERE a.meeting_id = :m ORDER BY a.position", m=mid),
        "decisions": await q(db, "SELECT d.id, d.title, d.outcome, d.rationale, u.display_name AS decided_by_name FROM governance_decisions d LEFT JOIN users u ON u.id = d.decided_by WHERE d.meeting_id = :m ORDER BY d.created_at", m=mid),
        "governance_changes": await q(
            db,
            """SELECT gc.id, gc.summary, gc.entity_type, gc.op, gp.title AS proposal_title FROM governance_changes gc JOIN governance_proposals gp ON gp.id = gc.proposal_id
               WHERE gp.meeting_id = :m AND gc.organization_id = :o ORDER BY gc.created_at""",
            m=mid, o=ctx.org_id,
        ),
        "tasks": await q(db, "SELECT t.id, t.title, t.due_date, u.display_name AS assignee_name FROM tasks t LEFT JOIN users u ON u.id = t.assignee_id WHERE t.meeting_id = :m AND t.deleted_at IS NULL ORDER BY t.created_at", m=mid),
        "outcomes": await q(db, "SELECT id, outcome_type, title, status FROM meeting_outcomes WHERE meeting_id = :m ORDER BY created_at", m=mid),
        "open_tensions": await q(db, "SELECT id, title, priority FROM tensions WHERE circle_id = :c AND organization_id = :o AND deleted_at IS NULL AND status IN ('open','processing') ORDER BY created_at", c=m["circle_id"], o=ctx.org_id),
        "kpis": await _kpis(db, ctx, m, phases), "projects": await _projects(db, ctx, m, phases),
        "retro": await _retro(db, mid) if m["meeting_type"] == "retrospective" else [],
    }


async def save_draft(db, ctx: Ctx, m: dict) -> dict[str, Any]:
    """Create the draft minutes of a meeting or rebuild an existing draft. Published minutes are never rebuilt."""
    content = build_content(await gather(db, ctx, m))
    existing = await q1(db, "SELECT * FROM meeting_minutes WHERE meeting_id = :m", m=m["id"])
    if existing is None:
        row = await q1(
            db,
            "INSERT INTO meeting_minutes (organization_id, meeting_id, content, created_by, updated_by) VALUES (:o, :m, CAST(:c AS jsonb), :u, :u) RETURNING *",
            o=ctx.org_id, m=m["id"], c=jb(content), u=ctx.user_id,
        )
        version = 1
    else:
        if existing["status"] == "published":
            return existing
        previous = existing["content"] or {}
        content["summary"] = previous.get("summary", "")  # hand-written parts survive a rebuild
        notes = {a["id"]: {k: a[k] for k in EDITABLE_NOTE_KEYS} for a in previous.get("agenda", [])}
        content = apply_edits(content, None, notes)
        version = existing["version"] + 1
        row = await q1(
            db,
            "UPDATE meeting_minutes SET content = CAST(:c AS jsonb), version = :v, status = 'draft', updated_at = NOW(), updated_by = :u WHERE id = :i RETURNING *",
            c=jb(content), v=version, u=ctx.user_id, i=existing["id"],
        )
    await x(
        db,
        "INSERT INTO meeting_minutes_versions (organization_id, minutes_id, version, content, change_note, changed_by) VALUES (:o, :i, :v, CAST(:c AS jsonb), :n, :u)",
        o=ctx.org_id, i=row["id"], v=version, c=jb(content), n="Generated from the meeting", u=ctx.user_id,
    )
    return row


# ----------------------------------------------------------------- carry over


async def next_meeting(db, ctx: Ctx, m: dict) -> dict | None:
    """The next scheduled meeting of the same series (or circle and type)."""
    return await q1(
        db,
        """SELECT id, title, scheduled_at FROM meetings WHERE organization_id = :o AND circle_id = :c AND meeting_type = :t AND status = 'scheduled' AND deleted_at IS NULL
             AND scheduled_at > :s AND series_id IS NOT DISTINCT FROM :series ORDER BY scheduled_at LIMIT 1""",
        o=ctx.org_id, c=m["circle_id"], t=m["meeting_type"], s=m["scheduled_at"], series=m["series_id"],
    )


async def carry_over(db, ctx: Ctx, m: dict) -> dict[str, Any]:
    """Topics that were not finished go to the next meeting once; actions stay where they are (they are tasks, not agenda items)."""
    nxt = await next_meeting(db, ctx, m)
    if nxt is None:
        return {"carried": 0, "next": None}
    items = await q(
        db,
        """SELECT * FROM agenda_items WHERE meeting_id = :m AND kind NOT IN ('checkin','closing') AND (status <> 'done' OR deferred) ORDER BY position""",
        m=m["id"],
    )
    carried = 0
    for it in items:
        if await q1(db, "SELECT 1 AS ok FROM agenda_items WHERE meeting_id = :n AND carried_from_id = :i", n=nxt["id"], i=it["id"]):
            continue
        closing = await q1(db, "SELECT position FROM agenda_items WHERE meeting_id = :n AND kind = 'closing' ORDER BY position LIMIT 1", n=nxt["id"])
        last = await q1(db, "SELECT COALESCE(MAX(position), -1) AS p FROM agenda_items WHERE meeting_id = :n", n=nxt["id"])
        if closing:
            await x(db, "UPDATE agenda_items SET position = position + 1 WHERE meeting_id = :n AND position >= :p", n=nxt["id"], p=closing["position"])
            pos = closing["position"]
        else:
            pos = last["p"] + 1
        await x(
            db,
            """INSERT INTO agenda_items (organization_id, meeting_id, position, title, kind, tension_id, project_id, proposal_id, election_id, proposer_id, role_id, description, desired_outcome,
                                         item_type, carried_from_id, notes)
               VALUES (:o, :n, :p, :t, :k, :tid, :pid, :prop, :el, :pr, :r, :d, :do, :it, :i, :nt)""",
            o=ctx.org_id, n=nxt["id"], p=pos, t=it["title"], k=it["kind"], tid=it["tension_id"], pid=it["project_id"], prop=it["proposal_id"], el=it["election_id"], pr=it["proposer_id"],
            r=it["role_id"], d=it["description"], do=it["desired_outcome"], it=it["item_type"], i=it["id"], nt=(it["notes"] or "")[:10000],
        )
        carried += 1
    if carried:
        await x(db, "UPDATE meetings SET live_rev = live_rev + 1 WHERE id = :n", n=nxt["id"])
    return {"carried": carried, "next": nxt["id"]}
