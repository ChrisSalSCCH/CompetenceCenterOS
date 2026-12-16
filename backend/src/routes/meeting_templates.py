"""Meeting templates, recurring series, calendar export and scheduling conflicts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field
from services.ctx import CtxDep, require_admin, require_circle, require_write
from services.dbx import DbDep, err, jb, q, q1, set_clause, x
from services.events import audit
from services.meeting_access import load_meeting
from services.meeting_planning import ensure_system_templates, find_conflicts, generate_instances, get_template, workspace_base
from services.meeting_templates import RETRO_METHODS, build_ics, expand_rrule, meeting_event, parse_rrule, validate_phases

router = APIRouter(prefix="/api", tags=["meeting-templates"])

MeetingKind = Literal["tactical", "governance", "strategy", "retrospective", "sync", "general", "custom"]
SERIES_NOT_FOUND = "Meeting series not found."
KEY_PATTERN = r"^[a-z][a-z0-9_]{1,38}$"


class PhaseBody(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,38}$")
    title: str = Field(min_length=1, max_length=120)
    kind: str = Field(max_length=20)
    timebox_min: int | None = Field(default=None, ge=1, le=480)
    agenda: bool = False
    logged: bool = True
    scope: Literal["meeting", "item"] = "meeting"
    description: str = Field(default="", max_length=500)


class TemplateCreate(BaseModel):
    key: str = Field(pattern=KEY_PATTERN)
    name: str = Field(min_length=2, max_length=120)
    meeting_type: MeetingKind = "custom"
    description: str = Field(default="", max_length=1000)
    phases: list[PhaseBody] = Field(default_factory=list, max_length=30)
    roles: dict[str, Any] = Field(default_factory=dict)
    decision_rules: dict[str, Any] = Field(default_factory=dict)
    documentation: dict[str, Any] = Field(default_factory=dict)


class TemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=1000)
    phases: list[PhaseBody] | None = Field(default=None, max_length=30)
    roles: dict[str, Any] | None = None
    decision_rules: dict[str, Any] | None = None
    documentation: dict[str, Any] | None = None


class SeriesCreate(BaseModel):
    circle_id: UUID
    project_id: UUID | None = None
    title: str = Field(min_length=3, max_length=200)
    template_key: str = Field(default="tactical", pattern=KEY_PATTERN)
    rrule: str = Field(min_length=5, max_length=300)
    first_start: datetime
    duration_min: int = Field(default=60, ge=5, le=600)
    timezone: str = Field(default="Europe/Vienna", max_length=60)
    teams_link: str | None = Field(default=None, max_length=1000, pattern=r"^https://")
    facilitator_id: UUID | None = None
    secretary_id: UUID | None = None
    participant_rules: dict[str, Any] = Field(default_factory=dict)
    default_agenda: list[str] = Field(default_factory=list, max_length=20)


class SeriesUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=200)
    rrule: str | None = Field(default=None, min_length=5, max_length=300)
    first_start: datetime | None = None
    duration_min: int | None = Field(default=None, ge=5, le=600)
    timezone: str | None = Field(default=None, max_length=60)
    teams_link: str | None = Field(default=None, max_length=1000, pattern=r"^https://")
    facilitator_id: UUID | None = None
    secretary_id: UUID | None = None
    participant_rules: dict[str, Any] | None = None
    default_agenda: list[str] | None = Field(default=None, max_length=20)
    active: bool | None = None


class ConflictCheck(BaseModel):
    user_ids: list[UUID] = Field(max_length=200)
    scheduled_at: datetime
    duration_min: int = Field(default=60, ge=5, le=600)
    exclude_meeting_id: UUID | None = None


# ------------------------------------------------------------------ templates


@router.get("/meeting-templates", summary="Meeting templates of the organization")
async def list_templates(ctx: CtxDep, db: DbDep) -> dict:
    await ensure_system_templates(db, ctx.org_id)
    rows = await q(db, "SELECT * FROM meeting_templates WHERE organization_id = :o AND deleted_at IS NULL ORDER BY is_system DESC, name", o=ctx.org_id)
    return {"templates": rows, "retro_methods": RETRO_METHODS}


@router.get("/meeting-templates/{key}", summary="One meeting template", responses={404: {"description": "Not found"}})
async def get_one_template(key: str, ctx: CtxDep, db: DbDep) -> dict:
    return await get_template(db, ctx.org_id, key)


@router.get("/meeting-templates/{key}/history", summary="Versions of a template")
async def template_history(key: str, ctx: CtxDep, db: DbDep) -> list[dict]:
    tpl = await get_template(db, ctx.org_id, key)
    return await q(db, "SELECT version, snapshot, created_at FROM meeting_template_history WHERE template_id = :t ORDER BY version DESC", t=tpl["id"])


def _check_phases(phases: list[PhaseBody]) -> list[dict]:
    data = [p.model_dump() for p in phases]
    problem = validate_phases(data)
    if problem:
        raise err(422, "INVALID_PHASES", problem, "phases")
    return data


@router.post("/meeting-templates", summary="Create a custom template", responses={409: {"description": "Key already used"}})
async def create_template(body: TemplateCreate, ctx: CtxDep, db: DbDep) -> dict:
    require_admin(ctx)
    await ensure_system_templates(db, ctx.org_id)
    if await q1(db, "SELECT 1 AS ok FROM meeting_templates WHERE organization_id = :o AND key = :k AND deleted_at IS NULL", o=ctx.org_id, k=body.key):
        raise err(409, "TEMPLATE_EXISTS", "A template with this key already exists.", "key")
    phases = _check_phases(body.phases)
    row = await q1(
        db,
        """INSERT INTO meeting_templates (organization_id, key, name, meeting_type, description, phases, roles, decision_rules, documentation, created_by, updated_by)
           VALUES (:o, :k, :n, :mt, :d, CAST(:ph AS jsonb), CAST(:r AS jsonb), CAST(:dr AS jsonb), CAST(:doc AS jsonb), :u, :u) RETURNING id""",
        o=ctx.org_id, k=body.key, n=body.name, mt=body.meeting_type, d=body.description, ph=jb(phases), r=jb(body.roles), dr=jb(body.decision_rules), doc=jb(body.documentation), u=ctx.user_id,
    )
    await x(db, "INSERT INTO meeting_template_history (organization_id, template_id, version, snapshot, changed_by) VALUES (:o, :t, 1, CAST(:s AS jsonb), :u)", o=ctx.org_id, t=row["id"], s=jb({**body.model_dump(), "phases": phases}), u=ctx.user_id)
    await audit(db, ctx, "meeting_template.created", "meeting_template", row["id"], body.name)
    await db.commit()
    return {"id": row["id"], "key": body.key}


@router.patch("/meeting-templates/{key}", summary="Edit a template (new version; existing meetings keep theirs)")
async def update_template(key: str, body: TemplateUpdate, ctx: CtxDep, db: DbDep) -> dict:
    require_admin(ctx)
    tpl = await get_template(db, ctx.org_id, key)
    data = body.model_dump(exclude_unset=True)
    if "phases" in data and body.phases is not None:
        data["phases"] = _check_phases(body.phases)
    json_cols = {"phases", "roles", "decision_rules", "documentation"}
    plain, params = set_clause({k: v for k, v in data.items() if k not in json_cols}, {"name", "description"})
    sets = [plain] if plain else []
    for col in json_cols & set(data):
        sets.append(f"{col} = CAST(:j_{col} AS jsonb)")
        params[f"j_{col}"] = jb(data[col])
    if not sets:
        return {"version": tpl["version"]}
    version = tpl["version"] + 1
    await x(db, f"UPDATE meeting_templates SET {', '.join(sets)}, version = :ver, updated_at = NOW(), updated_by = :u WHERE id = :id", id=tpl["id"], ver=version, u=ctx.user_id, **params)  # noqa: S608 - fixed column names
    merged = {**{k: tpl[k] for k in ("name", "description", "phases", "roles", "decision_rules", "documentation")}, **data}
    await x(db, "INSERT INTO meeting_template_history (organization_id, template_id, version, snapshot, changed_by) VALUES (:o, :t, :v, CAST(:s AS jsonb), :u)", o=ctx.org_id, t=tpl["id"], v=version, s=jb(merged), u=ctx.user_id)
    await audit(db, ctx, "meeting_template.updated", "meeting_template", tpl["id"], f"{tpl['name']} v{version}")
    await db.commit()
    return {"version": version}


@router.delete("/meeting-templates/{key}", summary="Delete a custom template (system templates stay)")
async def delete_template(key: str, ctx: CtxDep, db: DbDep) -> dict:
    require_admin(ctx)
    tpl = await get_template(db, ctx.org_id, key)
    if tpl["is_system"]:
        raise err(409, "SYSTEM_TEMPLATE", "System templates cannot be deleted; edit them instead.")
    await x(db, "UPDATE meeting_templates SET deleted_at = NOW(), updated_by = :u WHERE id = :id", id=tpl["id"], u=ctx.user_id)
    await db.commit()
    return {"ok": True}


# --------------------------------------------------------------------- series


def _check_rule(body_rrule: str, tz: str, first_start: datetime) -> None:
    try:
        parse_rrule(body_rrule)
        expand_rrule(body_rrule, first_start, tz, first_start, 1)
    except ValueError as e:
        raise err(422, "INVALID_RRULE", str(e), "rrule") from e


async def _series(db, ctx, series_id: UUID) -> dict:
    row = await q1(db, "SELECT * FROM meeting_series WHERE id = :i AND organization_id = :o AND deleted_at IS NULL", i=series_id, o=ctx.org_id)
    if row is None:
        raise err(404, "SERIES_NOT_FOUND", SERIES_NOT_FOUND)
    return row


@router.get("/meeting-series", summary="Recurring meeting series")
async def list_series(ctx: CtxDep, db: DbDep, circle_id: UUID | None = None) -> list[dict]:
    return await q(
        db,
        """SELECT s.*, c.name AS circle_name,
                  (SELECT MIN(m.scheduled_at) FROM meetings m WHERE m.series_id = s.id AND m.deleted_at IS NULL AND m.scheduled_at > NOW() AND m.status = 'scheduled') AS next_at,
                  (SELECT COUNT(*) FROM meetings m WHERE m.series_id = s.id AND m.deleted_at IS NULL) AS instance_count
           FROM meeting_series s JOIN circles c ON c.id = s.circle_id
           WHERE s.organization_id = :o AND s.deleted_at IS NULL AND (CAST(:c AS uuid) IS NULL OR s.circle_id = :c) ORDER BY s.title""",
        o=ctx.org_id, c=circle_id,
    )


@router.get("/meeting-series/{series_id}", summary="One series with its instances")
async def get_series(series_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    s = await _series(db, ctx, series_id)
    instances = await q(
        db,
        "SELECT id, title, scheduled_at, duration_min, status, series_detached FROM meetings WHERE series_id = :s AND deleted_at IS NULL ORDER BY scheduled_at DESC LIMIT 60",
        s=series_id,
    )
    return {**s, "instances": instances}


@router.post("/meeting-series", summary="Create a series and its upcoming meetings")
async def create_series(body: SeriesCreate, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    await require_circle(db, ctx, body.circle_id)
    tpl = await get_template(db, ctx.org_id, body.template_key)
    _check_rule(body.rrule, body.timezone, body.first_start)
    row = await q1(
        db,
        """INSERT INTO meeting_series (organization_id, circle_id, project_id, title, template_key, template_version, rrule, first_start, duration_min, timezone, teams_link,
                                       facilitator_id, secretary_id, participant_rules, default_agenda, created_by, updated_by)
           VALUES (:o, :c, :pr, :t, :tk, :tv, :rr, :fs, :d, :tz, :tl, :f, :sec,
                   CAST(:pr_rules AS jsonb), CAST(:da AS jsonb), :u, :u) RETURNING id""",
        o=ctx.org_id, c=body.circle_id, pr=body.project_id, t=body.title, tk=body.template_key, tv=tpl["version"], rr=body.rrule, fs=body.first_start, d=body.duration_min, tz=body.timezone,
        tl=body.teams_link, f=body.facilitator_id, sec=body.secretary_id, pr_rules=jb(body.participant_rules), da=jb(body.default_agenda), u=ctx.user_id,
    )
    series = await _series(db, ctx, row["id"])
    created = await generate_instances(db, ctx, series)
    await audit(db, ctx, "meeting_series.created", "meeting_series", row["id"], body.title)
    await db.commit()
    return {"id": row["id"], "created": len(created)}


@router.post("/meeting-series/{series_id}/extend", summary="Generate the missing upcoming meetings")
async def extend_series(series_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    series = await _series(db, ctx, series_id)
    created = await generate_instances(db, ctx, series) if series["active"] else []
    await db.commit()
    return {"created": len(created)}


async def _future_instances(db, series_id: UUID) -> list[dict]:
    return await q(
        db,
        """SELECT id, scheduled_at, series_occurrence FROM meetings WHERE series_id = :s AND deleted_at IS NULL AND status = 'scheduled'
             AND NOT series_detached AND scheduled_at > NOW() ORDER BY scheduled_at""",
        s=series_id,
    )


@router.patch("/meeting-series/{series_id}", summary="Change a series; only future, untouched meetings follow")
async def update_series(series_id: UUID, body: SeriesUpdate, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    series = await _series(db, ctx, series_id)
    data = body.model_dump(exclude_unset=True)
    merged = {**series, **{k: v for k, v in data.items() if v is not None or k in ("teams_link", "facilitator_id", "secretary_id")}}
    timing_changed = any(k in data for k in ("rrule", "first_start", "timezone"))
    if timing_changed:
        _check_rule(merged["rrule"], merged["timezone"], merged["first_start"])
    plain, params = set_clause({k: v for k, v in data.items() if k not in ("participant_rules", "default_agenda")}, {"title", "rrule", "first_start", "duration_min", "timezone", "teams_link", "facilitator_id", "secretary_id", "active"})
    sets = [plain] if plain else []
    for col in ("participant_rules", "default_agenda"):
        if col in data:
            sets.append(f"{col} = CAST(:j_{col} AS jsonb)")
            params[f"j_{col}"] = jb(data[col])
    if sets:
        await x(db, f"UPDATE meeting_series SET {', '.join(sets)}, updated_at = NOW(), updated_by = :u WHERE id = :id", id=series_id, u=ctx.user_id, **params)  # noqa: S608 - fixed column names
    future = await _future_instances(db, series_id)
    plain_fields = {k: data[k] for k in ("title", "duration_min", "teams_link", "facilitator_id", "secretary_id") if k in data}
    for f in future:
        if plain_fields:
            cols, p = set_clause(plain_fields, set(plain_fields))
            await x(db, f"UPDATE meetings SET {cols}, ical_sequence = ical_sequence + 1, live_rev = live_rev + 1, updated_at = NOW() WHERE id = :id", id=f["id"], **p)  # noqa: S608 - fixed column names
    if timing_changed:
        now = datetime.now(timezone.utc)
        occurrences = [o for o in expand_rrule(merged["rrule"], merged["first_start"], merged["timezone"], now + timedelta(days=365)) if o > now]
        taken = {r["series_occurrence"] for r in await q(db, "SELECT series_occurrence FROM meetings WHERE series_id = :s AND series_occurrence IS NOT NULL AND id <> ALL(:ids)", s=series_id, ids=[f["id"] for f in future] or [UUID(int=0)])}
        occurrences = [o for o in occurrences if o not in taken]
        for f, occ in zip(future, occurrences):
            await x(db, "UPDATE meetings SET scheduled_at = :s, series_occurrence = :s, ical_sequence = ical_sequence + 1, live_rev = live_rev + 1, updated_at = NOW() WHERE id = :id", s=occ, id=f["id"])
        for f in future[len(occurrences):]:
            await x(db, "UPDATE meetings SET deleted_at = NOW() WHERE id = :id", id=f["id"])
    fresh = await _series(db, ctx, series_id)
    created = await generate_instances(db, ctx, fresh) if fresh["active"] else []
    await db.commit()
    return {"ok": True, "created": len(created), "updated": len(future)}


@router.delete("/meeting-series/{series_id}", summary="End a series; future untouched meetings are removed, past ones stay")
async def delete_series(series_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    await _series(db, ctx, series_id)
    future = await _future_instances(db, series_id)
    for f in future:
        await x(db, "UPDATE meetings SET deleted_at = NOW() WHERE id = :id", id=f["id"])
    await x(db, "UPDATE meeting_series SET deleted_at = NOW(), active = FALSE, updated_by = :u WHERE id = :id", id=series_id, u=ctx.user_id)
    await db.commit()
    return {"ok": True, "removed": len(future)}


# ------------------------------------------------------------------- calendar


async def _events(db, ctx, where: str, **params: Any) -> list[dict]:
    meetings = await q(
        db,
        f"""SELECT m.*, c.name AS circle_name, f.display_name AS facilitator_name, f.email AS facilitator_email FROM meetings m
            JOIN circles c ON c.id = m.circle_id LEFT JOIN users f ON f.id = m.facilitator_id
            WHERE m.organization_id = :o AND m.deleted_at IS NULL AND {where} ORDER BY m.scheduled_at""",  # noqa: S608 - constants only
        o=ctx.org_id, **params,
    )
    base = workspace_base()
    events = []
    for m in meetings:
        people = await q(db, "SELECT u.display_name AS name, u.email FROM meeting_participants mp JOIN users u ON u.id = mp.user_id WHERE mp.meeting_id = :m ORDER BY u.display_name", m=m["id"])
        organizer = {"name": m["facilitator_name"], "email": m["facilitator_email"]} if m["facilitator_email"] else None
        events.append(meeting_event(m, workspace_url=f"{base}/meetings/{m['id']}", organizer=organizer, attendees=people))
    return events


def _ics_response(events: list[dict], filename: str) -> Response:
    return Response(content=build_ics(events), media_type="text/calendar; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/meetings/{meeting_id}/calendar.ics", summary="iCalendar entry of a meeting (stable UID, SEQUENCE grows on change)")
async def meeting_ics(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> Response:
    await load_meeting(db, ctx, meeting_id)
    return _ics_response(await _events(db, ctx, "m.id = :m", m=meeting_id), "meeting.ics")


@router.get("/meeting-series/{series_id}/calendar.ics", summary="iCalendar feed of all upcoming meetings of a series")
async def series_ics(series_id: UUID, ctx: CtxDep, db: DbDep) -> Response:
    await _series(db, ctx, series_id)
    return _ics_response(await _events(db, ctx, "m.series_id = :s AND m.scheduled_at > NOW() - INTERVAL '1 day'", s=series_id), "series.ics")


# ------------------------------------------------------------------ conflicts


@router.post("/meetings/conflict-check", summary="Which of these people already attend another meeting at that time?")
async def conflict_check(body: ConflictCheck, ctx: CtxDep, db: DbDep) -> list[dict]:
    return await find_conflicts(db, ctx.org_id, body.user_ids, body.scheduled_at, body.duration_min, body.exclude_meeting_id)


@router.get("/meetings/{meeting_id}/conflicts", summary="Scheduling conflicts of a meeting's participants")
async def meeting_conflicts(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> list[dict]:
    m = await load_meeting(db, ctx, meeting_id)
    ids = [r["user_id"] for r in await q(db, "SELECT user_id FROM meeting_participants WHERE meeting_id = :m", m=meeting_id)]
    return await find_conflicts(db, ctx.org_id, ids, m["scheduled_at"], m["duration_min"], meeting_id)
