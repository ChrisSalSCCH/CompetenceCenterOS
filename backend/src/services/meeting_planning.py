"""Planning of meetings: template lookup, participant rules, creation of single meetings and series instances."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from config import get_settings
from services.ctx import Ctx
from services.dbx import err, jb, q, q1, x
from services.events import audit, notify
from services.meeting_templates import SYSTEM_TEMPLATES, expand_rrule
from services.standard_roles import FACILITATOR, SECRETARY, circle_members, function_holders, voting_member_ids

SERIES_HORIZON_DAYS = 90


def workspace_base() -> str:
    """Public address of the application, used in calendar entries."""
    configured = os.getenv("PUBLIC_BASE_URL")
    if configured:
        return configured.rstrip("/")
    origins = get_settings().cors_origins
    return (origins[0] if origins else "").rstrip("/")


# ------------------------------------------------------------------ templates


async def ensure_system_templates(db, org_id: UUID) -> None:
    """Every organization owns an editable copy of the system templates (created once, never overwritten)."""
    have = {r["key"] for r in await q(db, "SELECT key FROM meeting_templates WHERE organization_id = :o AND deleted_at IS NULL", o=org_id)}
    created = False
    for key, t in SYSTEM_TEMPLATES.items():
        if key in have:
            continue
        row = await q1(
            db,
            """INSERT INTO meeting_templates (organization_id, key, name, meeting_type, description, phases, roles, decision_rules, documentation, is_system)
               VALUES (:o, :k, :n, :mt, :d, CAST(:ph AS jsonb), CAST(:r AS jsonb), CAST(:dr AS jsonb), CAST(:doc AS jsonb), TRUE) RETURNING id""",
            o=org_id, k=key, n=t["name"], mt=t["meeting_type"], d=t["description"], ph=jb(t["phases"]), r=jb(t["roles"]), dr=jb(t["decision_rules"]), doc=jb(t["documentation"]),
        )
        await x(
            db,
            "INSERT INTO meeting_template_history (organization_id, template_id, version, snapshot) VALUES (:o, :t, 1, CAST(:s AS jsonb))",
            o=org_id, t=row["id"], s=jb({**t, "key": key}),
        )
        created = True
    if created:
        await db.commit()


async def get_template(db, org_id: UUID, key: str) -> dict[str, Any]:
    await ensure_system_templates(db, org_id)
    row = await q1(db, "SELECT * FROM meeting_templates WHERE organization_id = :o AND key = :k AND deleted_at IS NULL", o=org_id, k=key)
    if row is None:
        raise err(404, "TEMPLATE_NOT_FOUND", "Meeting template not found.", "template_key")
    return row


# ---------------------------------------------------------------- participants


async def _active_member(db, org_id: UUID, user_id: UUID) -> bool:
    return await q1(db, "SELECT 1 AS ok FROM memberships WHERE user_id = :u AND organization_id = :o AND active", u=user_id, o=org_id) is not None


async def resolve_participants(db, ctx: Ctx, circle_id: UUID, project_id: UUID | None, rules: dict[str, Any] | None, meeting_type: str) -> dict[UUID, dict[str, Any]]:
    """user_id -> {participation, role_id}. Rules: circle_members (default true), project_team, role_ids, user_ids."""
    rules = rules or {}
    found: dict[UUID, dict[str, Any]] = {}
    if rules.get("circle_members", True):
        for m in await circle_members(db, ctx.org_id, circle_id):
            if rules.get("exclude_representatives") and m.get("role_type") == "CIRCLE_REPRESENTATIVE":
                continue
            found.setdefault(m["user_id"], {"role_id": m.get("role_id")})
    if rules.get("project_team") and project_id:
        team = await q(db, "SELECT user_id FROM project_people WHERE project_id = :p AND organization_id = :o", p=project_id, o=ctx.org_id)
        manager = await q1(db, "SELECT manager_id FROM projects WHERE id = :p AND organization_id = :o", p=project_id, o=ctx.org_id)
        for uid in [t["user_id"] for t in team] + ([manager["manager_id"]] if manager and manager["manager_id"] else []):
            found.setdefault(uid, {"role_id": None})
    for rid in rules.get("role_ids", []) or []:
        rows = await q(
            db,
            "SELECT ra.user_id FROM role_assignments ra JOIN roles r ON r.id = ra.role_id AND r.deleted_at IS NULL WHERE ra.role_id = :r AND ra.organization_id = :o AND ra.deleted_at IS NULL",
            r=UUID(str(rid)), o=ctx.org_id,
        )
        for row in rows:
            found.setdefault(row["user_id"], {"role_id": UUID(str(rid))})
    for uid in rules.get("user_ids", []) or []:
        user_id = UUID(str(uid))
        if await _active_member(db, ctx.org_id, user_id):
            found.setdefault(user_id, {"role_id": None})
    voters = set(await voting_member_ids(db, ctx.org_id, circle_id)) if meeting_type == "governance" else set()
    for uid, info in found.items():
        info["participation"] = "voting" if uid in voters else "participant"
    return found


# ---------------------------------------------------------------- conflicts


async def find_conflicts(db, org_id: UUID, user_ids: list[UUID], start: datetime, duration_min: int, exclude: UUID | None = None) -> list[dict[str, Any]]:
    """Participants who already attend another meeting at the same time."""
    if not user_ids:
        return []
    return await q(
        db,
        """SELECT mp.user_id, u.display_name AS name, m.id AS meeting_id, m.title, m.scheduled_at, m.duration_min
           FROM meeting_participants mp JOIN meetings m ON m.id = mp.meeting_id JOIN users u ON u.id = mp.user_id
           WHERE mp.user_id = ANY(:ids) AND m.organization_id = :o AND m.deleted_at IS NULL AND m.status IN ('scheduled','in_progress')
             AND (CAST(:ex AS uuid) IS NULL OR m.id <> :ex)
             AND m.scheduled_at < :end AND m.scheduled_at + make_interval(mins => m.duration_min) > :start
           ORDER BY m.scheduled_at, u.display_name LIMIT 50""",
        ids=user_ids, o=org_id, ex=exclude, start=start, end=start + timedelta(minutes=duration_min),
    )


# ---------------------------------------------------------------- creation


async def create_meeting_record(
    db,
    ctx: Ctx,
    *,
    circle_id: UUID,
    title: str,
    meeting_type: str,
    scheduled_at: datetime,
    duration_min: int,
    facilitator_id: UUID | None = None,
    secretary_id: UUID | None = None,
    participant_ids: list[UUID] | None = None,
    participant_rules: dict[str, Any] | None = None,
    tension_ids: list[UUID] | None = None,
    template_key: str | None = None,
    project_id: UUID | None = None,
    teams_link: str | None = None,
    retro_method: str | None = None,
    guests: list[dict[str, Any]] | None = None,
    default_agenda: list[str] | None = None,
    series_id: UUID | None = None,
    series_occurrence: datetime | None = None,
    notify_participants: bool = True,
) -> UUID:
    """Create a meeting from a template. The template's phases are copied into the meeting (`phases_snapshot`), so later edits of the template never change it."""
    tpl = await get_template(db, ctx.org_id, template_key or meeting_type)
    phases = tpl["phases"] if isinstance(tpl["phases"], list) else []
    standard = await function_holders(db, ctx.org_id, circle_id)
    facilitator = facilitator_id or standard[FACILITATOR] or ctx.user_id
    secretary = secretary_id or standard[SECRETARY]
    fac_sub = standard[FACILITATOR] is not None and facilitator != standard[FACILITATOR]
    sec_sub = standard[SECRETARY] is not None and secretary != standard[SECRETARY]
    first_phase = phases[0]["key"] if phases else None
    row = await q1(
        db,
        """INSERT INTO meetings (organization_id, circle_id, project_id, title, meeting_type, scheduled_at, duration_min, facilitator_id, secretary_id,
                                 facilitator_is_substitute, secretary_is_substitute, template_key, template_version, phases_snapshot, phase_key,
                                 teams_link, retro_method, series_id, series_occurrence, created_by, updated_by)
           VALUES (:o, :c, :pr, :t, :mt, :s, :d, :f, :sec, :fs, :ss, :tk, :tv, CAST(:ph AS jsonb), :pk, :tl, :rm, :si, :so, :u, :u) RETURNING id""",
        o=ctx.org_id, c=circle_id, pr=project_id, t=title, mt=tpl["meeting_type"], s=scheduled_at, d=duration_min, f=facilitator, sec=secretary, fs=fac_sub, ss=sec_sub,
        tk=tpl["key"], tv=tpl["version"], ph=jb(phases), pk=first_phase, tl=teams_link, rm=retro_method, si=series_id, so=series_occurrence, u=ctx.user_id,
    )
    mid = row["id"]

    if participant_ids is not None:
        valid = {uid: {"participation": "participant", "role_id": None} for uid in participant_ids if await _active_member(db, ctx.org_id, uid)}
    else:
        valid = await resolve_participants(db, ctx, circle_id, project_id, participant_rules, tpl["meeting_type"])
    for uid in (ctx.user_id, facilitator, secretary):
        if uid:
            valid.setdefault(uid, {"participation": "participant", "role_id": None})
    for uid, info in valid.items():
        await x(
            db,
            """INSERT INTO meeting_participants (organization_id, meeting_id, user_id, participation, role_id) VALUES (:o, :m, :u, :p, :r)
               ON CONFLICT DO NOTHING""",
            o=ctx.org_id, m=mid, u=uid, p=info["participation"], r=info.get("role_id"),
        )
    for g in guests or []:
        await x(
            db,
            "INSERT INTO meeting_guests (organization_id, meeting_id, name, email, company, created_by) VALUES (:o, :m, :n, :e, :c, :u)",
            o=ctx.org_id, m=mid, n=str(g.get("name", ""))[:160], e=g.get("email"), c=g.get("company"), u=ctx.user_id,
        )

    await _build_agenda(db, ctx, mid, phases, tension_ids or [], default_agenda or [])

    if notify_participants:
        await notify(db, ctx.org_id, list(valid), "meeting", f"Invitation: {title}", scheduled_at.isoformat(), f"/meetings/{mid}", exclude=ctx.user_id)
    await audit(db, ctx, "meeting.created", "meeting", mid, title)
    return mid


async def _tension_title(db, ctx: Ctx, tension_id: UUID) -> str | None:
    t = await q1(db, "SELECT title FROM tensions WHERE id = :t AND organization_id = :o AND deleted_at IS NULL", t=tension_id, o=ctx.org_id)
    return t["title"] if t else None


async def _build_agenda(db, ctx: Ctx, meeting_id: UUID, phases: list[dict[str, Any]], tension_ids: list[UUID], extra: list[str]) -> None:
    """Agenda items follow the template; tensions are processed where the template has its tension phase, other topics go before the closing round."""
    planned: list[dict[str, Any]] = []
    tensions_placed = False
    for p in phases:
        if p.get("agenda"):
            planned.append({"title": p["title"], "kind": p["kind"], "phase_key": p["key"], "timebox": p.get("timebox_min"), "tension_id": None, "type": "topic"})
        elif p["kind"] == "tension" and tension_ids:
            for tid in tension_ids:
                title = await _tension_title(db, ctx, tid)
                if title:
                    planned.append({"title": title, "kind": "tension", "phase_key": p["key"], "timebox": None, "tension_id": tid, "type": "tension"})
            tensions_placed = True
    loose: list[dict[str, Any]] = []
    if not tensions_placed:
        for tid in tension_ids:
            title = await _tension_title(db, ctx, tid)
            if title:
                loose.append({"title": title, "kind": "tension", "phase_key": None, "timebox": None, "tension_id": tid, "type": "tension"})
    loose += [{"title": t, "kind": "custom", "phase_key": None, "timebox": None, "tension_id": None, "type": "custom"} for t in extra if t.strip()]
    closing = next((i for i, a in enumerate(planned) if a["kind"] == "closing"), len(planned))
    planned[closing:closing] = loose
    for pos, a in enumerate(planned):
        await x(
            db,
            """INSERT INTO agenda_items (organization_id, meeting_id, position, title, kind, tension_id, phase_key, timebox_min, item_type)
               VALUES (:o, :m, :p, :t, :k, :tid, :pk, :tb, :it)""",
            o=ctx.org_id, m=meeting_id, p=pos, t=a["title"][:200], k=a["kind"], tid=a["tension_id"], pk=a["phase_key"], tb=a["timebox"], it=a["type"],
        )


# ------------------------------------------------------------------ series


async def generate_instances(db, ctx: Ctx, series: dict[str, Any], until: datetime | None = None) -> list[UUID]:
    """Create the missing instances of a series up to the horizon. Occurrences that ever existed (even deleted or moved) are never recreated."""
    now = datetime.now(timezone.utc)
    horizon = until or now + timedelta(days=SERIES_HORIZON_DAYS)
    try:
        occurrences = expand_rrule(series["rrule"], series["first_start"], series["timezone"], horizon)
    except ValueError as e:
        raise err(422, "INVALID_RRULE", str(e), "rrule") from e
    known = {r["series_occurrence"] for r in await q(db, "SELECT series_occurrence FROM meetings WHERE series_id = :s AND series_occurrence IS NOT NULL", s=series["id"])}
    created: list[UUID] = []
    for occ in occurrences:
        if occ in known or occ < now - timedelta(days=1):
            continue
        created.append(
            await create_meeting_record(
                db, ctx, circle_id=series["circle_id"], title=series["title"], meeting_type=series["template_key"], scheduled_at=occ, duration_min=series["duration_min"],
                facilitator_id=series["facilitator_id"], secretary_id=series["secretary_id"], participant_rules=series["participant_rules"], template_key=series["template_key"],
                project_id=series["project_id"], teams_link=series["teams_link"], default_agenda=list(series["default_agenda"] or []), series_id=series["id"],
                series_occurrence=occ, notify_participants=False,
            )
        )
    return created
