"""Optional assistants around a meeting: preparation, in-meeting help and follow-up.

They only ever PROPOSE. A person with the right to change the meeting accepts a suggestion, and accepting creates an
ordinary agenda item, task or note. Suggestions cannot be governance changes, role assignments, personnel decisions or
commitments of other people: those kinds do not exist, and accepted tasks are unassigned unless the accepting person
chooses someone. Without an AI provider every agent works with plain rules.
"""

from __future__ import annotations

import re
from typing import Any, Literal
from uuid import UUID

from services import meeting_registry as reg
from services.ctx import Ctx
from services.dbx import q
from services.llm import chat, load_provider, parse_json_block

Agent = Literal["preparation", "assistant", "followup"]
ALLOWED_KINDS = ("agenda_item", "task", "note", "question")
MAX_SUGGESTIONS = 10
ACTION_PATTERN = re.compile(r"^\s*(?:[-*]\s*\[\s*\]\s*|todo\s*[:\-]\s*|action\s*[:\-]\s*|aufgabe\s*[:\-]\s*|massnahme\s*[:\-]\s*|maßnahme\s*[:\-]\s*)(.+)$", re.IGNORECASE | re.MULTILINE)

SYSTEM_PROMPT = (
    "You help a team prepare, run and follow up a circle meeting. You only suggest agenda items, tasks, short notes or questions. "
    "You never suggest governance changes, role assignments, hiring or personnel decisions, and you never make commitments on behalf of people. "
    'Reply with JSON only: {"suggestions":[{"kind":"agenda_item|task|note|question","title":"...","detail":"..."}]}. Maximum 6 suggestions, each title under 120 characters.'
)


def suggestion(agent: str, kind: str, title: str, detail: str = "", key: str = "", **payload: Any) -> dict[str, Any]:
    return {"agent": agent, "kind": kind, "title": title.strip()[:300], "detail": detail.strip()[:4000], "payload": {**payload, "key": key or f"{agent}:{kind}:{title.strip().lower()[:80]}"}, "source": "rules"}


def actions_from_notes(text: str) -> list[str]:
    """Lines a person wrote as an action ("TODO: ...", "- [ ] ...", "Action: ...")."""
    return [m.group(1).strip()[:200] for m in ACTION_PATTERN.finditer(text or "") if len(m.group(1).strip()) >= 3]


def sanitize_llm(data: dict[str, Any] | None, agent: str) -> list[dict[str, Any]]:
    """Keep only well-formed suggestions of the allowed kinds; everything else the model says is dropped."""
    out: list[dict[str, Any]] = []
    for raw in (data or {}).get("suggestions", [])[:MAX_SUGGESTIONS]:
        if not isinstance(raw, dict) or raw.get("kind") not in ALLOWED_KINDS:
            continue
        title = str(raw.get("title", "")).strip()
        if len(title) < 3:
            continue
        s = suggestion(agent, raw["kind"], title, str(raw.get("detail", "")))
        s["source"] = "llm"
        out.append(s)
    return out


def new_only(candidates: list[dict[str, Any]], known_keys: set[str], agenda_titles: set[str]) -> list[dict[str, Any]]:
    """Drop what was suggested before and agenda items that already exist."""
    out, seen = [], set(known_keys)
    for c in candidates:
        key = c["payload"]["key"]
        if key in seen or (c["kind"] == "agenda_item" and c["title"].strip().lower() in agenda_titles):
            continue
        seen.add(key)
        out.append(c)
    return out[:MAX_SUGGESTIONS]


# ----------------------------------------------------------------------- rules


async def preparation_rules(db, ctx: Ctx, m: dict, tension_ids_on_agenda: set[UUID]) -> list[dict[str, Any]]:
    cid = m["circle_id"]
    out: list[dict[str, Any]] = []
    for p in await reg.run_query(db, ctx, "overdue_milestones", cid):
        out.append(suggestion("preparation", "agenda_item", f"Overdue milestone: {p['title']}", p["subtitle"], f"prep:milestone:{p['entity_id']}", entity_type="project", entity_id=p["entity_id"], agenda_kind="projects"))
    for k in await reg.run_query(db, ctx, "critical_metrics", cid):
        out.append(suggestion("preparation", "agenda_item", f"KPI far from target: {k['title']}", k["subtitle"], f"prep:metric:{k['entity_id']}", entity_type="metric", entity_id=k["entity_id"], agenda_kind="metrics"))
    for r in await reg.run_query(db, ctx, "open_risks", cid):
        if r["subtitle"] == "high":
            out.append(suggestion("preparation", "agenda_item", f"High-impact risk: {r['title']}", "", f"prep:risk:{r['entity_id']}", entity_type="risk", entity_id=r["entity_id"], agenda_kind="risk"))
    for t in await reg.run_query(db, ctx, "open_tensions", cid):
        if UUID(t["entity_id"]) not in tension_ids_on_agenda:
            out.append(suggestion("preparation", "agenda_item", t["title"], f"Open tension ({t['subtitle']})", f"prep:tension:{t['entity_id']}", tension_id=t["entity_id"], agenda_kind="tension"))
    overdue = [a for a in await reg.run_query(db, ctx, "open_actions", cid)]
    if overdue:
        out.append(suggestion("preparation", "agenda_item", f"Review {len(overdue)} open follow-up action(s)", "\n".join(a["title"] for a in overdue[:8]), "prep:open-actions", agenda_kind="custom"))
    return out[: MAX_SUGGESTIONS * 2]


async def assistant_rules(db, m: dict) -> list[dict[str, Any]]:
    """In the meeting: point at agenda items that were handled without writing down an outcome."""
    rows = await q(db, "SELECT id, title, kind, notes, outcome, status FROM agenda_items WHERE meeting_id = :m ORDER BY position", m=m["id"])
    out = []
    for a in rows:
        if a["kind"] in ("checkin", "closing"):
            continue
        if (a["notes"] or "").strip() and not (a["outcome"] or "").strip():
            out.append(suggestion("assistant", "question", f"What is the outcome of '{a['title']}'?", "There are notes but no outcome yet.", f"assist:outcome:{a['id']}"))
    return out


async def followup_rules(db, ctx: Ctx, m: dict) -> list[dict[str, Any]]:
    out = []
    rows = await q(db, "SELECT id, title, notes, outcome FROM agenda_items WHERE meeting_id = :m ORDER BY position", m=m["id"])
    for a in rows:
        for line in actions_from_notes(f"{a['notes'] or ''}\n{a['outcome'] or ''}"):
            out.append(suggestion("followup", "task", line, f"From the notes of '{a['title']}'", f"follow:task:{a['id']}:{line.lower()[:60]}", agenda_item_id=str(a["id"])))
    for line in actions_from_notes(m.get("notes") or ""):
        out.append(suggestion("followup", "task", line, "From the meeting notes", f"follow:task:meeting:{line.lower()[:60]}"))
    unfinished = await q(db, "SELECT id, title FROM agenda_items WHERE meeting_id = :m AND kind NOT IN ('checkin','closing') AND status <> 'done' ORDER BY position", m=m["id"])
    for a in unfinished:
        out.append(suggestion("followup", "note", f"Not finished: {a['title']}", "Carry it over to the next meeting.", f"follow:open:{a['id']}"))
    return out


# ------------------------------------------------------------------------- LLM


async def llm_suggestions(db, ctx: Ctx, m: dict, agent: str) -> tuple[list[dict[str, Any]], str | None]:
    """(suggestions, problem). A missing or failing provider is not an error for the caller: rules still apply."""
    provider = await load_provider(db, ctx.org_id)
    if provider is None:
        return [], "No AI provider is configured."
    rows = await q(db, "SELECT title, kind, notes, outcome, status FROM agenda_items WHERE meeting_id = :m ORDER BY position", m=m["id"])
    lines = [f"- [{a['status']}] {a['title']} ({a['kind']})" + (f"\n  notes: {a['notes'][:800]}" if a["notes"] else "") + (f"\n  outcome: {a['outcome'][:400]}" if a["outcome"] else "") for a in rows]
    task = {"preparation": "Suggest topics worth putting on the agenda.", "assistant": "Suggest short notes or open questions for the topics so far.", "followup": "Suggest follow-up tasks and notes from the notes below."}[agent]
    user = f"Meeting: {m['title']} ({m['meeting_type']}).\n{task}\n\nAgenda:\n" + "\n".join(lines) + f"\n\nMeeting notes: {(m.get('notes') or '')[:2000]}"
    try:
        reply = await chat(provider, [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}])
    except RuntimeError as exc:
        return [], str(exc)
    return sanitize_llm(parse_json_block(reply), agent), None
