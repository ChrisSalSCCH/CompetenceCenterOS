"""Running a meeting: live state for polling clients, pause, phases, ordering and outcomes."""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from routes.goals import _can_edit_goals
from routes.meetings import meeting_detail
from routes.work import ProjectCreate, TaskCreate, _can_manage_project, create_project, create_task
from services.ctx import CtxDep, require_write
from services.dbx import DbDep, err, q, q1, x
from services.events import audit
from services.meeting_access import bump_rev, can_contribute, load_meeting, require_contribute, require_run

router = APIRouter(prefix="/api", tags=["meeting-live"])

OutcomeType = Literal["task", "project", "project_update", "decision", "risk", "tension", "metric_value", "request", "note"]
ProjectStatus = Literal["planned", "active", "on_hold", "done", "cancelled"]
Level = Literal["low", "medium", "high"]
Number = Annotated[Decimal, Field(ge=-1_000_000_000, le=1_000_000_000)]


class PhaseBody(BaseModel):
    phase_key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,38}$")


class ReorderBody(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=200)


class OutcomeCreate(BaseModel):
    outcome_type: OutcomeType
    title: str = Field(min_length=2, max_length=300)
    detail: str = Field(default="", max_length=4000)
    agenda_item_id: UUID | None = None
    assignee_id: UUID | None = None
    role_id: UUID | None = None
    project_id: UUID | None = None
    due_date: date | None = None
    priority: Level | None = None  # tasks, projects and tensions default to medium
    probability: Level = "medium"
    impact: Level = "medium"
    metric_id: UUID | None = None
    value: Number | None = None
    project_status: ProjectStatus | None = None


# ------------------------------------------------------------------ live state


async def fingerprint(db, meeting_id: UUID) -> int:
    """Changes made through other screens (proposals, elections, tasks, retro notes) that belong to this meeting."""
    row = await q1(
        db,
        """SELECT COALESCE(EXTRACT(EPOCH FROM GREATEST(
                 (SELECT MAX(gp.updated_at) FROM governance_proposals gp WHERE gp.meeting_id = :m),
                 (SELECT MAX(pc.updated_at) FROM proposal_comments pc JOIN governance_proposals gp ON gp.id = pc.proposal_id WHERE gp.meeting_id = :m),
                 (SELECT MAX(e.updated_at) FROM role_elections e JOIN agenda_items a ON a.election_id = e.id WHERE a.meeting_id = :m),
                 (SELECT MAX(n.updated_at) FROM election_nominations n JOIN agenda_items a ON a.election_id = n.election_id WHERE a.meeting_id = :m),
                 (SELECT MAX(o.updated_at) FROM election_objections o JOIN agenda_items a ON a.election_id = o.election_id WHERE a.meeting_id = :m),
                 (SELECT MAX(t.updated_at) FROM tasks t WHERE t.meeting_id = :m),
                 (SELECT MAX(r.updated_at) FROM retro_items r WHERE r.meeting_id = :m),
                 (SELECT MAX(v.created_at) FROM retro_votes v JOIN retro_items r ON r.id = v.item_id WHERE r.meeting_id = :m)
               )) * 1000, 0)::bigint AS fp""",
        m=meeting_id,
    )
    return int(row["fp"]) if row else 0


def elapsed_seconds(started: datetime | None, paused_seconds: int, paused_at: datetime | None, now: datetime) -> int:
    """Seconds since `started` without the time the meeting was paused."""
    if started is None:
        return 0
    end = paused_at or now
    return max(0, int((end - started).total_seconds()) - paused_seconds)


@router.get("/meetings/{meeting_id}/live", summary="Live state; send ?since=<rev> to only get data when something changed")
async def live_state(meeting_id: UUID, ctx: CtxDep, db: DbDep, since: Annotated[str | None, Query(max_length=40)] = None) -> dict:
    m = await load_meeting(db, ctx, meeting_id)
    now = datetime.now(timezone.utc)
    rev = f"{m['live_rev']}-{await fingerprint(db, meeting_id)}"
    base = {"rev": rev, "server_time": now.isoformat()}
    if since is not None and since == rev:
        return {**base, "changed": False}
    detail = await meeting_detail(meeting_id, ctx, db)
    outcomes = await _outcomes(db, ctx, meeting_id)
    return {
        **base, "changed": True, "meeting": detail, "outcomes": outcomes,
        "phase_elapsed_s": elapsed_seconds(m["phase_started_at"], m["paused_seconds"], m["paused_at"], now),
        "meeting_elapsed_s": elapsed_seconds(m["started_at"], 0, None, now) if m["status"] == "in_progress" else 0,
    }


# ------------------------------------------------------------------- controls


@router.post("/meetings/{meeting_id}/pause", summary="Pause the meeting (stops the timer)")
async def pause(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_run(db, ctx, meeting_id)
    if m["status"] != "in_progress":
        raise err(409, "MEETING_NOT_RUNNING", "Only a running meeting can be paused.")
    if not m["paused"]:
        await x(db, "UPDATE meetings SET paused = TRUE, paused_at = NOW() WHERE id = :id", id=meeting_id)
        await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


@router.post("/meetings/{meeting_id}/resume", summary="Resume a paused meeting")
async def resume(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_run(db, ctx, meeting_id)
    if m["paused"]:
        await x(db, "UPDATE meetings SET paused = FALSE, paused_seconds = paused_seconds + COALESCE(EXTRACT(EPOCH FROM (NOW() - paused_at))::int, 0), paused_at = NULL WHERE id = :id", id=meeting_id)
        await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


def first_step_of_phase(agenda: list[dict[str, Any]], phase_key: str) -> int | None:
    """Index of the first agenda item that belongs to a phase, if any."""
    for i, item in enumerate(agenda):
        if item.get("phase_key") == phase_key:
            return i
    return None


@router.post("/meetings/{meeting_id}/phase", summary="Move the meeting to a phase of its template")
async def set_phase(meeting_id: UUID, body: PhaseBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_run(db, ctx, meeting_id)
    phases = m["phases_snapshot"] or []
    meta = next((p for p in phases if p["key"] == body.phase_key), None)
    if meta is None:
        raise err(422, "UNKNOWN_PHASE", "This phase does not exist in the meeting's template.", "phase_key")
    agenda = await q(db, "SELECT id, phase_key FROM agenda_items WHERE meeting_id = :m ORDER BY position", m=meeting_id)
    step = first_step_of_phase(agenda, body.phase_key) if meta.get("scope") != "item" else None
    await x(
        db,
        """UPDATE meetings SET phase_key = :p, phase_started_at = NOW(), paused = FALSE, paused_at = NULL, paused_seconds = 0,
                  current_step = COALESCE(:s, current_step) WHERE id = :id""",
        id=meeting_id, p=body.phase_key, s=step,
    )
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True, "step": step}


@router.post("/meetings/{meeting_id}/agenda/{item_id}/phase", summary="Move one agenda item (e.g. a proposal) to the next phase of its process")
async def set_item_phase(meeting_id: UUID, item_id: UUID, body: PhaseBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_run(db, ctx, meeting_id)
    if body.phase_key not in {p["key"] for p in (m["phases_snapshot"] or [])}:
        raise err(422, "UNKNOWN_PHASE", "This phase does not exist in the meeting's template.", "phase_key")
    item = await q1(db, "SELECT id FROM agenda_items WHERE id = :i AND meeting_id = :m", i=item_id, m=meeting_id)
    if item is None:
        raise err(404, "AGENDA_NOT_FOUND", "Agenda item not found.")
    await x(db, "UPDATE agenda_items SET phase_key = :p, updated_at = NOW() WHERE id = :i", p=body.phase_key, i=item_id)
    await x(db, "UPDATE meetings SET phase_key = :p, phase_started_at = NOW(), paused = FALSE, paused_at = NULL, paused_seconds = 0 WHERE id = :id", p=body.phase_key, id=meeting_id)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


@router.post("/meetings/{meeting_id}/agenda/reorder", summary="Set the order (priority) of the agenda")
async def reorder_agenda(meeting_id: UUID, body: ReorderBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    await require_run(db, ctx, meeting_id)
    existing = {r["id"] for r in await q(db, "SELECT id FROM agenda_items WHERE meeting_id = :m", m=meeting_id)}
    if set(body.ids) - existing:
        raise err(404, "AGENDA_NOT_FOUND", "Unknown agenda item in the new order.", "ids")
    rest = [r["id"] for r in await q(db, "SELECT id FROM agenda_items WHERE meeting_id = :m AND id <> ALL(:ids) ORDER BY position", m=meeting_id, ids=body.ids)]
    for pos, item_id in enumerate([*body.ids, *rest]):
        await x(db, "UPDATE agenda_items SET position = :p, priority = :p, updated_at = NOW() WHERE id = :i", p=pos, i=item_id)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


# -------------------------------------------------------------------- outcomes


async def _outcomes(db, ctx, meeting_id: UUID) -> list[dict]:
    return await q(
        db,
        """SELECT o.id, o.outcome_type, o.entity_type, o.entity_id, o.title, o.detail, o.status, o.agenda_item_id, o.created_at,
                  u.display_name AS triggered_by_name, r.name AS role_name
           FROM meeting_outcomes o LEFT JOIN users u ON u.id = o.triggered_by LEFT JOIN roles r ON r.id = o.responsible_role_id
           WHERE o.meeting_id = :m AND o.organization_id = :o ORDER BY o.created_at""",
        m=meeting_id, o=ctx.org_id,
    )


@router.get("/meetings/{meeting_id}/outcomes", summary="Everything this meeting produced")
async def list_outcomes(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> list[dict]:
    await load_meeting(db, ctx, meeting_id)
    return await _outcomes(db, ctx, meeting_id)


async def _responsible_role(db, ctx, circle_id: UUID, preferred: UUID | None) -> tuple[UUID | None, UUID | None]:
    """(role, first holder) that should look at a request: the given role, else the circle's lead."""
    role_id = preferred
    if role_id is None:
        lead = await q1(db, "SELECT id FROM roles WHERE circle_id = :c AND role_type = 'CIRCLE_LEAD' AND deleted_at IS NULL", c=circle_id)
        role_id = lead["id"] if lead else None
    if role_id is None:
        return None, None
    holder = await q1(db, "SELECT user_id FROM role_assignments WHERE role_id = :r AND deleted_at IS NULL ORDER BY created_at LIMIT 1", r=role_id)
    return role_id, holder["user_id"] if holder else None


async def _make_request(db, ctx, m: dict, body: OutcomeCreate, text: str, preferred_role: UUID | None) -> tuple[str, UUID, UUID | None]:
    """A person without the right to change something asks the responsible role instead: this creates a task for it."""
    role_id, holder = await _responsible_role(db, ctx, m["circle_id"], preferred_role)
    res = await create_task(
        TaskCreate(title=text[:200], description=f"Request from meeting '{m['title']}' by {ctx.name}.\n\n{body.detail}".strip()[:10000], assignee_id=holder, role_id=role_id,
                   circle_id=m["circle_id"], meeting_id=m["id"], due_date=body.due_date, priority=body.priority or "medium"),
        ctx, db,
    )
    return "task", res["id"], role_id


async def _create_entity(db, ctx, m: dict, body: OutcomeCreate) -> tuple[str, str | None, UUID | None, UUID | None]:
    """Create what the outcome describes with the existing rules; returns (stored outcome type, entity type, entity id, role)."""
    kind = body.outcome_type
    if kind == "task":
        res = await create_task(
            TaskCreate(title=body.title[:200], description=body.detail, assignee_id=body.assignee_id, role_id=body.role_id, project_id=body.project_id, circle_id=m["circle_id"],
                       meeting_id=m["id"], due_date=body.due_date, priority=body.priority or "medium"),
            ctx, db,
        )
        return kind, "task", res["id"], body.role_id
    if kind == "project":
        res = await create_project(ProjectCreate(name=body.title[:200], description=body.detail, circle_id=m["circle_id"], owning_role_id=body.role_id, due_date=body.due_date, priority=body.priority or "medium"), ctx, db)
        return kind, "project", res["id"], body.role_id
    if kind == "decision":
        row = await q1(
            db,
            """INSERT INTO governance_decisions (organization_id, circle_id, meeting_id, title, outcome, rationale, decided_by)
               VALUES (:o, :c, :m, :t, 'recorded', :r, :u) RETURNING id""",
            o=ctx.org_id, c=m["circle_id"], m=m["id"], t=body.title[:200], r=body.detail, u=ctx.user_id,
        )
        return kind, "decision", row["id"], None
    if kind == "risk":
        row = await q1(
            db,
            """INSERT INTO risks (organization_id, circle_id, project_id, title, description, probability, impact, owner_id, source_meeting_id, created_by, updated_by)
               VALUES (:o, :c, :p, :t, :d, :pr, :im, :ow, :m, :u, :u) RETURNING id""",
            o=ctx.org_id, c=m["circle_id"], p=body.project_id or m.get("project_id"), t=body.title[:200], d=body.detail, pr=body.probability, im=body.impact, ow=body.assignee_id, m=m["id"], u=ctx.user_id,
        )
        return kind, "risk", row["id"], None
    if kind == "tension":
        row = await q1(
            db,
            """INSERT INTO tensions (organization_id, title, description, creator_id, context_type, circle_id, priority, created_by, updated_by)
               VALUES (:o, :t, :d, :u, 'circle', :c, :p, :u, :u) RETURNING id""",
            o=ctx.org_id, t=body.title[:200], d=body.detail, u=ctx.user_id, c=m["circle_id"], p=body.priority or "medium",
        )
        return kind, "tension", row["id"], None
    if kind == "metric_value":
        return await _metric_value(db, ctx, m, body)
    if kind == "project_update":
        return await _project_update(db, ctx, m, body)
    if kind == "request":
        et, eid, role = await _make_request(db, ctx, m, body, body.title, body.role_id)
        return kind, et, eid, role
    return kind, None, None, None


async def _metric_value(db, ctx, m: dict, body: OutcomeCreate) -> tuple[str, str | None, UUID | None, UUID | None]:
    if body.metric_id is None or body.value is None:
        raise err(422, "METRIC_REQUIRED", "Choose a KPI and a value.", "metric_id")
    metric = await q1(db, "SELECT * FROM metrics WHERE id = :i AND organization_id = :o AND deleted_at IS NULL", i=body.metric_id, o=ctx.org_id)
    if metric is None:
        raise err(404, "METRIC_NOT_FOUND", "KPI not found.", "metric_id")
    if not await _can_edit_goals(db, ctx, metric["circle_id"]):
        # No right to change this KPI: ask the role that is responsible for it.
        text = f"Update KPI '{metric['name']}' to {body.value}"
        et, eid, role = await _make_request(db, ctx, m, body, text, metric["role_id"])
        return "request", et, eid, role
    await x(db, "INSERT INTO metric_readings (organization_id, metric_id, value, note, recorded_by) VALUES (:o, :m, :v, :n, :u)", o=ctx.org_id, m=metric["id"], v=body.value, n=f"Meeting: {m['title']}"[:300], u=ctx.user_id)
    await x(db, "UPDATE metrics SET current_value = :v, updated_at = NOW(), updated_by = :u WHERE id = :id", v=body.value, u=ctx.user_id, id=metric["id"])
    return "metric_value", "metric", metric["id"], None


async def _project_update(db, ctx, m: dict, body: OutcomeCreate) -> tuple[str, str | None, UUID | None, UUID | None]:
    if body.project_id is None or (body.project_status is None and body.priority is None):
        raise err(422, "PROJECT_REQUIRED", "Choose a project and its new status or priority.", "project_id")
    p = await q1(db, "SELECT * FROM projects WHERE id = :i AND organization_id = :o AND deleted_at IS NULL", i=body.project_id, o=ctx.org_id)
    if p is None:
        raise err(404, "PROJECT_NOT_FOUND", "Project not found.", "project_id")
    if not await _can_manage_project(db, ctx, p):
        # Not on the project team: ask the role that owns the project instead of changing it.
        wanted = body.project_status or f"priority {body.priority}"
        et, eid, role = await _make_request(db, ctx, m, body, f"Set project '{p['name']}' to {wanted}", p["owning_role_id"])
        return "request", et, eid, role
    await x(db, "UPDATE projects SET status = COALESCE(CAST(:s AS varchar), status), priority = COALESCE(CAST(:pr AS varchar), priority), updated_at = NOW(), updated_by = :u WHERE id = :i", s=body.project_status, pr=body.priority, u=ctx.user_id, i=p["id"])
    return "project_update", "project", p["id"], p["owning_role_id"]


@router.post("/meetings/{meeting_id}/outcomes", summary="Record an outcome; the entity is created with the normal rules, or requested from the responsible role")
async def add_outcome(meeting_id: UUID, body: OutcomeCreate, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_contribute(db, ctx, meeting_id)
    if body.agenda_item_id and await q1(db, "SELECT 1 AS ok FROM agenda_items WHERE id = :i AND meeting_id = :m", i=body.agenda_item_id, m=meeting_id) is None:
        raise err(404, "AGENDA_NOT_FOUND", "Agenda item not found.", "agenda_item_id")
    stored_type, entity_type, entity_id, role_id = await _create_entity(db, ctx, m, body)
    row = await q1(
        db,
        """INSERT INTO meeting_outcomes (organization_id, meeting_id, agenda_item_id, outcome_type, entity_type, entity_id, title, detail, triggered_by, responsible_role_id)
           VALUES (:o, :m, :a, :t, :et, :ei, :ti, :d, :u, :r) RETURNING id""",
        o=ctx.org_id, m=meeting_id, a=body.agenda_item_id, t=stored_type, et=entity_type, ei=entity_id, ti=body.title[:300], d=body.detail, u=ctx.user_id, r=role_id,
    )
    if body.project_id and stored_type in ("decision", "risk", "project_update"):
        # A decision about a project is findable from the project: link it as a reference of the meeting.
        await x(
            db,
            """INSERT INTO meeting_entity_refs (organization_id, meeting_id, agenda_item_id, entity_type, entity_id, mode, created_by, updated_by)
               SELECT :o, :m, :a, 'project', :p, 'live', :u, :u
               WHERE NOT EXISTS (SELECT 1 FROM meeting_entity_refs WHERE meeting_id = :m AND entity_type = 'project' AND entity_id = :p AND deleted_at IS NULL)""",
            o=ctx.org_id, m=meeting_id, a=body.agenda_item_id, p=body.project_id, u=ctx.user_id,
        )
    await audit(db, ctx, f"meeting.outcome.{stored_type}", "meeting", meeting_id, body.title)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"id": row["id"], "outcome_type": stored_type, "entity_type": entity_type, "entity_id": entity_id, "requested": stored_type == "request" and body.outcome_type != "request"}


@router.patch("/meetings/outcomes/{outcome_id}", summary="Mark an outcome as implemented or dismissed")
async def update_outcome(outcome_id: UUID, status: Literal["open", "implemented", "dismissed"], ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    row = await q1(db, "SELECT meeting_id FROM meeting_outcomes WHERE id = :i AND organization_id = :o", i=outcome_id, o=ctx.org_id)
    if row is None:
        raise err(404, "OUTCOME_NOT_FOUND", "Outcome not found.")
    m = await load_meeting(db, ctx, row["meeting_id"])
    if not await can_contribute(db, ctx, m):
        raise err(403, "MEETING_FORBIDDEN", "Only participants, the facilitator or the secretary can change this meeting.")
    await x(db, "UPDATE meeting_outcomes SET status = :s, updated_at = NOW() WHERE id = :i", s=status, i=outcome_id)
    await bump_rev(db, m["id"])
    await db.commit()
    return {"ok": True}
