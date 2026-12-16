"""Meetings: scheduling, agenda, guided facilitation, decisions."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field
from services.ctx import CtxDep, can_govern, require_circle, require_write
from services.dbx import DbDep, err, q, q1, set_clause, x
from services.events import audit, notify
from services.meeting_access import bump_rev, require_contribute
from services.meeting_planning import create_meeting_record, find_conflicts
from services.standard_roles import FACILITATOR, SECRETARY, function_holders, queue_calendar_event, role_holder_ids

router = APIRouter(prefix="/api", tags=["meetings"])

MeetingType = Literal["tactical", "governance", "strategy", "retrospective", "sync", "general", "custom"]
MEETING_NOT_FOUND = "Meeting not found."


class GuestBody(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    email: str | None = Field(default=None, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    company: str | None = Field(default=None, max_length=160)


class MeetingCreate(BaseModel):
    circle_id: UUID
    project_id: UUID | None = None
    title: str = Field(min_length=3, max_length=200)
    meeting_type: MeetingType = "tactical"
    template_key: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,38}$")  # default: the template named like the type
    scheduled_at: datetime
    duration_min: int = Field(default=60, ge=5, le=600)
    facilitator_id: UUID | None = None  # default: holder of the circle's Facilitator role
    secretary_id: UUID | None = None  # default: holder of the circle's Secretary role
    participant_ids: list[UUID] | None = Field(default=None, max_length=100)
    participant_rules: dict[str, Any] | None = None  # circle_members, project_team, role_ids, user_ids
    guests: list[GuestBody] = Field(default_factory=list, max_length=30)
    tension_ids: list[UUID] = Field(default_factory=list, max_length=50)
    teams_link: str | None = Field(default=None, max_length=1000, pattern=r"^https://")
    retro_method: Literal["ssc", "well_improve", "mad_sad_glad", "four_ls", "custom"] | None = None


class MeetingUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    scheduled_at: datetime | None = None
    duration_min: int | None = Field(default=None, ge=5, le=600)
    facilitator_id: UUID | None = None
    secretary_id: UUID | None = None
    teams_link: str | None = Field(default=None, max_length=1000, pattern=r"^https://")
    notes: str | None = Field(default=None, max_length=20000)
    checkin_notes: str | None = Field(default=None, max_length=20000)
    status: Literal["scheduled", "cancelled"] | None = None


class StepBody(BaseModel):
    step: int = Field(ge=0, le=200)


class ParticipantsBody(BaseModel):
    user_ids: list[UUID] = Field(max_length=100)


class AttendanceBody(BaseModel):
    user_id: UUID
    attended: bool


AgendaKind = Literal["checklist", "metrics", "projects", "tension", "custom", "proposal", "election", "opportunity", "document", "risk", "retro"]


class AgendaCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    kind: AgendaKind = "custom"
    tension_id: UUID | None = None
    project_id: UUID | None = None
    proposal_id: UUID | None = None
    election_id: UUID | None = None
    role_id: UUID | None = None  # the role the topic is brought in for
    description: str = Field(default="", max_length=4000)
    desired_outcome: str = Field(default="", max_length=500)
    timebox_min: int | None = Field(default=None, ge=1, le=480)
    phase_key: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,38}$")


class AgendaUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    notes: str | None = Field(default=None, max_length=10000)
    outcome: str | None = Field(default=None, max_length=10000)
    status: Literal["pending", "done"] | None = None
    description: str | None = Field(default=None, max_length=4000)
    desired_outcome: str | None = Field(default=None, max_length=500)
    role_id: UUID | None = None
    timebox_min: int | None = Field(default=None, ge=1, le=480)
    deferred: bool | None = None


class DecisionCreate(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    rationale: str = Field(default="", max_length=4000)


async def _meeting(db, ctx, meeting_id: UUID) -> dict:
    m = await q1(db, "SELECT * FROM meetings WHERE id = :id AND organization_id = :o AND deleted_at IS NULL", id=meeting_id, o=ctx.org_id)
    if m is None:
        raise err(404, "MEETING_NOT_FOUND", MEETING_NOT_FOUND)
    return m


async def _can_run(db, ctx, m: dict) -> bool:
    return m["facilitator_id"] == ctx.user_id or ctx.level == "org_admin" or await can_govern(db, ctx, m["circle_id"])


async def _renumber(db, meeting_id: UUID) -> None:
    rows = await q(db, "SELECT id FROM agenda_items WHERE meeting_id = :m ORDER BY position, created_at", m=meeting_id)
    for i, r in enumerate(rows):
        await x(db, "UPDATE agenda_items SET position = :p WHERE id = :id", p=i, id=r["id"])


@router.get("/meetings", summary="List meetings")
async def list_meetings(ctx: CtxDep, db: DbDep, circle_id: UUID | None = None, project_id: UUID | None = None, scope: Literal["all", "upcoming", "past", "mine"] = "all") -> list[dict]:
    where = ["m.organization_id = :o", "m.deleted_at IS NULL"]
    params: dict[str, Any] = {"o": ctx.org_id}
    if project_id:
        where.append("(m.project_id = :pr OR EXISTS (SELECT 1 FROM meeting_entity_refs r WHERE r.meeting_id = m.id AND r.entity_type = 'project' AND r.entity_id = :pr AND r.deleted_at IS NULL))")
        params["pr"] = project_id
    if circle_id:
        where.append("m.circle_id = :c")
        params["c"] = circle_id
    if scope == "upcoming":
        where.append("m.status IN ('scheduled','in_progress')")
    elif scope == "past":
        where.append("m.status IN ('completed','cancelled')")
    elif scope == "mine":
        where.append("m.id IN (SELECT meeting_id FROM meeting_participants WHERE user_id = :u)")
        params["u"] = ctx.user_id
    return await q(
        db,
        f"""SELECT m.id, m.title, m.meeting_type, m.scheduled_at, m.duration_min, m.status, m.circle_id, c.name AS circle_name,
                   m.facilitator_id, f.display_name AS facilitator_name, m.series_id, m.template_key, m.project_id, m.teams_link,
                   (SELECT COUNT(*) FROM meeting_participants mp WHERE mp.meeting_id = m.id) AS participant_count
            FROM meetings m JOIN circles c ON c.id = m.circle_id LEFT JOIN users f ON f.id = m.facilitator_id
            WHERE {' AND '.join(where)} ORDER BY m.scheduled_at DESC LIMIT 200""",  # noqa: S608 - constants only
        **params,
    )


@router.post("/meetings", summary="Schedule a meeting from a template")
async def create_meeting(body: MeetingCreate, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    await require_circle(db, ctx, body.circle_id)
    # The circle's Facilitator and Secretary run the meeting; naming someone else makes them a substitute.
    mid = await create_meeting_record(
        db, ctx, circle_id=body.circle_id, title=body.title, meeting_type=body.meeting_type, scheduled_at=body.scheduled_at, duration_min=body.duration_min,
        facilitator_id=body.facilitator_id, secretary_id=body.secretary_id, participant_ids=body.participant_ids, participant_rules=body.participant_rules,
        tension_ids=body.tension_ids, template_key=body.template_key, project_id=body.project_id, teams_link=body.teams_link, retro_method=body.retro_method,
        guests=[g.model_dump() for g in body.guests],
    )
    ids = [r["user_id"] for r in await q(db, "SELECT user_id FROM meeting_participants WHERE meeting_id = :m", m=mid)]
    conflicts = await find_conflicts(db, ctx.org_id, ids, body.scheduled_at, body.duration_min, mid)
    await db.commit()
    return {"id": mid, "conflicts": conflicts}


@router.get("/meetings/{meeting_id}", summary="Meeting detail with agenda, decisions and prepared context", responses={404: {"description": MEETING_NOT_FOUND}})
async def meeting_detail(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    m = await _meeting(db, ctx, meeting_id)
    circle = await q1(db, "SELECT id, name FROM circles WHERE id = :c", c=m["circle_id"])
    fac = await q1(db, "SELECT display_name FROM users WHERE id = :u", u=m["facilitator_id"]) if m["facilitator_id"] else None
    participants = await q(
        db,
        """SELECT mp.user_id, mp.attended, mp.participation, u.display_name AS name, ms.avatar_color FROM meeting_participants mp
           JOIN users u ON u.id = mp.user_id LEFT JOIN memberships ms ON ms.user_id = mp.user_id AND ms.organization_id = mp.organization_id
           WHERE mp.meeting_id = :m ORDER BY u.display_name""",
        m=meeting_id,
    )
    agenda = await q(
        db,
        """SELECT ai.id, ai.position, ai.title, ai.kind, ai.notes, ai.outcome, ai.status, ai.tension_id, ai.project_id, ai.phase_key, ai.proposal_id, ai.election_id,
                  ai.description, ai.desired_outcome, ai.timebox_min, ai.deferred, ai.carried_from_id, ai.proposer_id, ai.role_id,
                  t.title AS tension_title, t.description AS tension_description, t.status AS tension_status, t.priority AS tension_priority,
                  tu.display_name AS tension_creator, p.name AS project_name
           FROM agenda_items ai LEFT JOIN tensions t ON t.id = ai.tension_id LEFT JOIN users tu ON tu.id = t.creator_id
           LEFT JOIN projects p ON p.id = ai.project_id WHERE ai.meeting_id = :m ORDER BY ai.position""",
        m=meeting_id,
    )
    decisions = await q(
        db,
        """SELECT gd.id, gd.title, gd.rationale, gd.outcome, gd.created_at, u.display_name AS decided_by_name
           FROM governance_decisions gd LEFT JOIN users u ON u.id = gd.decided_by WHERE gd.meeting_id = :m ORDER BY gd.created_at""",
        m=meeting_id,
    )
    tasks = await q(
        db,
        """SELECT t.id, t.title, t.status, t.due_date, u.display_name AS assignee_name FROM tasks t LEFT JOIN users u ON u.id = t.assignee_id
           WHERE t.meeting_id = :m AND t.deleted_at IS NULL ORDER BY t.created_at""",
        m=meeting_id,
    )
    proposals = await q(db, "SELECT id, title, status FROM governance_proposals WHERE meeting_id = :m AND deleted_at IS NULL", m=meeting_id)
    metrics = await q(db, "SELECT id, name, unit, target_value, current_value, direction FROM metrics WHERE circle_id = :c AND organization_id = :o AND deleted_at IS NULL ORDER BY name", c=m["circle_id"], o=ctx.org_id)
    projects = await q(db, "SELECT id, name, status, due_date FROM projects WHERE circle_id = :c AND organization_id = :o AND deleted_at IS NULL AND status IN ('planned','active','on_hold') ORDER BY name", c=m["circle_id"], o=ctx.org_id)
    open_tensions = await q(
        db,
        """SELECT t.id, t.title, t.priority FROM tensions t WHERE t.circle_id = :c AND t.organization_id = :o AND t.deleted_at IS NULL
             AND t.status IN ('open','processing') AND t.id NOT IN (SELECT tension_id FROM agenda_items WHERE meeting_id = :m AND tension_id IS NOT NULL)
           ORDER BY t.created_at""",
        c=m["circle_id"], o=ctx.org_id, m=meeting_id,
    )
    sec = await q1(db, "SELECT display_name FROM users WHERE id = :u", u=m["secretary_id"]) if m["secretary_id"] else None
    standard = await function_holders(db, ctx.org_id, m["circle_id"])
    elections = await q(
        db,
        """SELECT e.id, e.status, r.name AS role_name FROM role_elections e JOIN roles r ON r.id = e.role_id
           WHERE e.circle_id = :c AND e.organization_id = :o AND e.status IN ('nominating','proposed') ORDER BY e.created_at""",
        c=m["circle_id"], o=ctx.org_id,
    )
    run = await _can_run(db, ctx, m) and ctx.level != "observer"
    secretaries = await role_holder_ids(db, ctx.org_id, m["circle_id"], SECRETARY)
    return {
        **m,
        "circle_name": circle["name"] if circle else None,
        "secretary_name": sec["display_name"] if sec else None,
        "standard_facilitator_id": standard[FACILITATOR],
        "standard_secretary_id": standard[SECRETARY],
        "running_elections": elections,
        "can_document": run or (ctx.level != "observer" and (ctx.user_id == m["secretary_id"] or ctx.user_id in secretaries)),
        "facilitator_name": fac["display_name"] if fac else None,
        "participants": participants,
        "agenda": agenda,
        "decisions": decisions,
        "tasks": tasks,
        "proposals": proposals,
        "metrics": metrics,
        "projects": projects,
        "open_tensions": open_tensions,
        "can_run": await _can_run(db, ctx, m) and ctx.level != "observer",
    }


@router.patch("/meetings/{meeting_id}", summary="Edit meeting details or notes")
async def update_meeting(meeting_id: UUID, body: MeetingUpdate, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await _meeting(db, ctx, meeting_id)
    if not await _can_run(db, ctx, m) and set(body.model_fields_set) - {"notes", "checkin_notes"}:
        raise err(403, "MEETING_FORBIDDEN", "Only the facilitator or a governance role can change the meeting setup.")
    data = body.model_dump(exclude_unset=True)
    sets, params = set_clause(data, {"title", "scheduled_at", "duration_min", "facilitator_id", "secretary_id", "teams_link", "notes", "checkin_notes", "status"})
    calendar_fields = {"title", "scheduled_at", "duration_min", "teams_link", "status"}
    setup_fields = calendar_fields | {"facilitator_id", "secretary_id"}
    standard = await function_holders(db, ctx.org_id, m["circle_id"])
    flags: dict[str, Any] = {}
    for field, key, flag in (("facilitator_id", FACILITATOR, "facilitator_is_substitute"), ("secretary_id", SECRETARY, "secretary_is_substitute")):
        if field in data:
            flags[flag] = standard[key] is not None and data[field] != standard[key]
    if sets:
        extra = "".join(f", {k} = :{k}" for k in flags)
        if calendar_fields & set(data):
            extra += ", ical_sequence = ical_sequence + 1"  # calendars update the existing entry instead of duplicating it
        if m["series_id"] and setup_fields & set(data):
            extra += ", series_detached = TRUE"  # edited on its own: later series changes leave it alone
        await x(db, f"UPDATE meetings SET {sets}{extra}, live_rev = live_rev + 1, updated_at = NOW(), updated_by = :u WHERE id = :id", id=meeting_id, u=ctx.user_id, **params, **flags)  # noqa: S608
        for field in ("facilitator_id", "secretary_id"):
            if data.get(field):
                await x(db, "INSERT INTO meeting_participants (organization_id, meeting_id, user_id) VALUES (:o, :m, :u) ON CONFLICT DO NOTHING", o=ctx.org_id, m=meeting_id, u=data[field])
        if "facilitator_id" in data or "secretary_id" in data:
            await queue_calendar_event(db, ctx.org_id, meeting_id, "organizer_changed", {k: str(data[k]) for k in ("facilitator_id", "secretary_id") if data.get(k)})
        if "scheduled_at" in data:
            await queue_calendar_event(db, ctx.org_id, meeting_id, "rescheduled", {"scheduled_at": data["scheduled_at"].isoformat()})
        if data.get("status") == "cancelled":
            await queue_calendar_event(db, ctx.org_id, meeting_id, "cancelled", {})
    await db.commit()
    return {"ok": True}


@router.delete("/meetings/{meeting_id}", summary="Delete a meeting")
async def delete_meeting(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await _meeting(db, ctx, meeting_id)
    if not await _can_run(db, ctx, m):
        raise err(403, "MEETING_FORBIDDEN", "Only the facilitator or a governance role can delete the meeting.")
    await x(db, "UPDATE meetings SET deleted_at = NOW() WHERE id = :id", id=meeting_id)
    await db.commit()
    return {"ok": True}


@router.post("/meetings/{meeting_id}/start", summary="Start the guided meeting")
async def start_meeting(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await _meeting(db, ctx, meeting_id)
    if not await _can_run(db, ctx, m):
        raise err(403, "MEETING_FORBIDDEN", "Only the facilitator can run the meeting.")
    if m["status"] not in ("scheduled", "in_progress"):
        raise err(409, "MEETING_CLOSED", "This meeting can no longer be started.")
    phases = m["phases_snapshot"] or []
    await x(
        db,
        """UPDATE meetings SET status = 'in_progress', started_at = COALESCE(started_at, NOW()), phase_key = COALESCE(phase_key, :pk),
                  phase_started_at = COALESCE(phase_started_at, NOW()), paused = FALSE, paused_at = NULL, updated_at = NOW() WHERE id = :id""",
        id=meeting_id, pk=phases[0]["key"] if phases else None,
    )
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


@router.post("/meetings/{meeting_id}/step", summary="Move to an agenda step")
async def set_step(meeting_id: UUID, body: StepBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await _meeting(db, ctx, meeting_id)
    if not await _can_run(db, ctx, m):
        raise err(403, "MEETING_FORBIDDEN", "Only the facilitator can run the meeting.")
    item = await q1(db, "SELECT phase_key FROM agenda_items WHERE meeting_id = :m ORDER BY position OFFSET :s LIMIT 1", m=meeting_id, s=body.step)
    phase = item["phase_key"] if item else None
    await x(
        db,
        """UPDATE meetings SET current_step = :s, phase_key = COALESCE(CAST(:pk AS varchar), phase_key),
                  phase_started_at = CASE WHEN CAST(:pk AS varchar) IS DISTINCT FROM phase_key THEN NOW() ELSE phase_started_at END,
                  paused_seconds = CASE WHEN CAST(:pk AS varchar) IS DISTINCT FROM phase_key THEN 0 ELSE paused_seconds END, updated_at = NOW() WHERE id = :id""",
        s=body.step, pk=phase, id=meeting_id,
    )
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


@router.post("/meetings/{meeting_id}/finish", summary="Close the meeting")
async def finish_meeting(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await _meeting(db, ctx, meeting_id)
    if not await _can_run(db, ctx, m):
        raise err(403, "MEETING_FORBIDDEN", "Only the facilitator can run the meeting.")
    await x(db, "UPDATE meetings SET status = 'completed', ended_at = NOW(), paused = FALSE, paused_at = NULL, updated_at = NOW() WHERE id = :id", id=meeting_id)
    await bump_rev(db, meeting_id)
    from routes.meeting_minutes import draft_on_finish  # local import: the minutes module imports this one's helpers indirectly

    await draft_on_finish(db, ctx, meeting_id)
    parts = await q(db, "SELECT user_id FROM meeting_participants WHERE meeting_id = :m", m=meeting_id)
    open_tasks = await q1(db, "SELECT COUNT(*) AS n FROM tasks WHERE meeting_id = :m AND deleted_at IS NULL AND status <> 'done'", m=meeting_id)
    await notify(db, ctx.org_id, [p["user_id"] for p in parts], "meeting", f"Meeting completed: {m['title']}", f"{open_tasks['n']} follow-up action(s) open", f"/meetings/{meeting_id}", exclude=ctx.user_id)
    await audit(db, ctx, "meeting.completed", "meeting", meeting_id, m["title"])
    await db.commit()
    return {"ok": True}


@router.put("/meetings/{meeting_id}/participants", summary="Replace participants")
async def set_participants(meeting_id: UUID, body: ParticipantsBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await _meeting(db, ctx, meeting_id)
    if not await _can_run(db, ctx, m):
        raise err(403, "MEETING_FORBIDDEN", "Only the facilitator can change participants.")
    await x(db, "DELETE FROM meeting_participants WHERE meeting_id = :m AND user_id <> ALL(:ids)", m=meeting_id, ids=body.user_ids or [ctx.user_id])
    for uid in body.user_ids:
        await x(db, "INSERT INTO meeting_participants (organization_id, meeting_id, user_id) VALUES (:o, :m, :u) ON CONFLICT DO NOTHING", o=ctx.org_id, m=meeting_id, u=uid)
    await notify(db, ctx.org_id, body.user_ids, "meeting", f"Invitation: {m['title']}", "", f"/meetings/{meeting_id}", exclude=ctx.user_id)
    await x(db, "UPDATE meetings SET ical_sequence = ical_sequence + 1 WHERE id = :id", id=meeting_id)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


@router.post("/meetings/{meeting_id}/attendance", summary="Record attendance")
async def attendance(meeting_id: UUID, body: AttendanceBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await _meeting(db, ctx, meeting_id)
    if not await _can_run(db, ctx, m):
        raise err(403, "MEETING_FORBIDDEN", "Only the facilitator can record attendance.")
    await x(db, "UPDATE meeting_participants SET attended = :a WHERE meeting_id = :m AND user_id = :u", a=body.attended, m=meeting_id, u=body.user_id)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


@router.post("/meetings/{meeting_id}/agenda", summary="Add an agenda item (before the closing round)")
async def add_agenda(meeting_id: UUID, body: AgendaCreate, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    await require_contribute(db, ctx, meeting_id)
    title = body.title
    kind = "tension" if body.tension_id else body.kind
    if body.proposal_id:
        prop = await q1(db, "SELECT title FROM governance_proposals WHERE id = :p AND organization_id = :o AND deleted_at IS NULL", p=body.proposal_id, o=ctx.org_id)
        if prop is None:
            raise err(404, "PROPOSAL_NOT_FOUND", "Proposal not found.", "proposal_id")
        title, kind = prop["title"][:200], "proposal"
    if body.tension_id:
        t = await q1(db, "SELECT title FROM tensions WHERE id = :t AND organization_id = :o AND deleted_at IS NULL", t=body.tension_id, o=ctx.org_id)
        if t is None:
            raise err(404, "TENSION_NOT_FOUND", "Tension not found.")
        title = t["title"]
    closing = await q1(db, "SELECT position FROM agenda_items WHERE meeting_id = :m AND kind = 'closing' ORDER BY position LIMIT 1", m=meeting_id)
    last = await q1(db, "SELECT COALESCE(MAX(position), -1) AS p FROM agenda_items WHERE meeting_id = :m", m=meeting_id)
    if closing:
        await x(db, "UPDATE agenda_items SET position = position + 1 WHERE meeting_id = :m AND position >= :p", m=meeting_id, p=closing["position"])
        pos = closing["position"]
    else:
        pos = last["p"] + 1
    row = await q1(
        db,
        """INSERT INTO agenda_items (organization_id, meeting_id, position, title, kind, tension_id, project_id, proposal_id, election_id, role_id, description,
                                     desired_outcome, timebox_min, phase_key, proposer_id, item_type)
           VALUES (:o, :m, :p, :t, :k, :tid, :pid, :prop, :el, :r, :d, :do, :tb, :ph, :u, :it) RETURNING id""",
        o=ctx.org_id, m=meeting_id, p=pos, t=title, k=kind, tid=body.tension_id, pid=body.project_id, prop=body.proposal_id, el=body.election_id, r=body.role_id,
        d=body.description, do=body.desired_outcome, tb=body.timebox_min, ph=body.phase_key, u=ctx.user_id, it=kind if kind in ("tension", "proposal", "election", "risk", "opportunity", "document") else "topic",
    )
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"id": row["id"]}


@router.patch("/agenda/{item_id}", summary="Update agenda item notes/outcome/status")
async def update_agenda(item_id: UUID, body: AgendaUpdate, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    item = await q1(db, "SELECT meeting_id FROM agenda_items WHERE id = :id AND organization_id = :o", id=item_id, o=ctx.org_id)
    if item is None:
        raise err(404, "AGENDA_NOT_FOUND", "Agenda item not found.")
    await require_contribute(db, ctx, item["meeting_id"])
    sets, params = set_clause(body.model_dump(exclude_unset=True), {"title", "notes", "outcome", "status", "description", "desired_outcome", "role_id", "timebox_min", "deferred"})
    if sets:
        await x(db, f"UPDATE agenda_items SET {sets}, updated_at = NOW() WHERE id = :id AND organization_id = :o", id=item_id, o=ctx.org_id, **params)  # noqa: S608
        await bump_rev(db, item["meeting_id"])
    await db.commit()
    return {"ok": True}


@router.delete("/agenda/{item_id}", summary="Remove an agenda item")
async def delete_agenda(item_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    item = await q1(db, "SELECT meeting_id FROM agenda_items WHERE id = :id AND organization_id = :o", id=item_id, o=ctx.org_id)
    if item is None:
        raise err(404, "AGENDA_NOT_FOUND", "Agenda item not found.")
    await require_contribute(db, ctx, item["meeting_id"])
    await x(db, "DELETE FROM agenda_items WHERE id = :id", id=item_id)
    await _renumber(db, item["meeting_id"])
    await bump_rev(db, item["meeting_id"])
    await db.commit()
    return {"ok": True}


@router.post("/meetings/{meeting_id}/decisions", summary="Record a decision made in the meeting")
async def add_decision(meeting_id: UUID, body: DecisionCreate, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_contribute(db, ctx, meeting_id)
    row = await q1(
        db,
        """INSERT INTO governance_decisions (organization_id, circle_id, meeting_id, title, outcome, rationale, decided_by)
           VALUES (:o, :c, :m, :t, 'recorded', :r, :u) RETURNING id""",
        o=ctx.org_id, c=m["circle_id"], m=meeting_id, t=body.title, r=body.rationale, u=ctx.user_id,
    )
    await audit(db, ctx, "decision.recorded", "meeting", meeting_id, body.title)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"id": row["id"]}
