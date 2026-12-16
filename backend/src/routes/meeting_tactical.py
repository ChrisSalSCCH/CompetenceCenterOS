"""Tactical meeting: recurring checklists, metrics and project reviews, tension processing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field
from routes.goals import _can_edit_goals
from services import meeting_registry as reg
from services.ctx import CtxDep, require_circle, require_write
from services.dbx import DbDep, err, q, q1, set_clause, x
from services.events import audit
from services.meeting_access import bump_rev, load_meeting, require_contribute

router = APIRouter(prefix="/api", tags=["meeting-tactical"])

Frequency = Literal["weekly", "biweekly", "monthly", "quarterly"]
FREQUENCY_DAYS = {"weekly": 7, "biweekly": 14, "monthly": 28, "quarterly": 84}
ITEM_NOT_FOUND = "Checklist item not found."


class ChecklistCreate(BaseModel):
    text: str = Field(min_length=2, max_length=300)
    frequency: Frequency = "weekly"
    role_id: UUID | None = None


class ChecklistUpdate(BaseModel):
    text: str | None = Field(default=None, min_length=2, max_length=300)
    frequency: Frequency | None = None
    role_id: UUID | None = None
    position: int | None = Field(default=None, ge=0, le=1000)


class ChecklistResult(BaseModel):
    status: Literal["done", "not_done", "not_relevant"]
    comment: str | None = Field(default=None, max_length=1000)


class TensionResolve(BaseModel):
    status: Literal["resolved", "dropped"] = "resolved"
    note: str = Field(default="", max_length=4000)


def is_due(frequency: str, last_result_at: datetime | None, now: datetime) -> bool:
    """A recurring item is due when it was never checked or its interval has passed (with a day of tolerance)."""
    if last_result_at is None:
        return True
    return now - last_result_at >= timedelta(days=FREQUENCY_DAYS.get(frequency, 7) - 1)


# ------------------------------------------------------------------ checklist


@router.get("/circles/{circle_id}/checklist", summary="Recurring checklist items of a circle")
async def circle_checklist(circle_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    await require_circle(db, ctx, circle_id)
    items = await q(
        db,
        """SELECT i.id, i.text, i.frequency, i.position, i.role_id, r.name AS role_name FROM circle_checklist_items i LEFT JOIN roles r ON r.id = i.role_id
           WHERE i.circle_id = :c AND i.organization_id = :o AND i.deleted_at IS NULL ORDER BY i.position, i.created_at""",
        c=circle_id, o=ctx.org_id,
    )
    return {"items": items, "can_edit": await _can_edit_goals(db, ctx, circle_id)}


async def _require_edit(db, ctx, circle_id: UUID) -> None:
    require_write(ctx)
    if not await _can_edit_goals(db, ctx, circle_id):
        raise err(403, "CHECKLIST_FORBIDDEN", "Only members holding a role in this circle or governance roles can change its checklist.")


@router.post("/circles/{circle_id}/checklist", summary="Add a recurring checklist item")
async def add_checklist_item(circle_id: UUID, body: ChecklistCreate, ctx: CtxDep, db: DbDep) -> dict:
    await require_circle(db, ctx, circle_id)
    await _require_edit(db, ctx, circle_id)
    if body.role_id and await q1(db, "SELECT 1 AS ok FROM roles WHERE id = :r AND circle_id = :c AND deleted_at IS NULL", r=body.role_id, c=circle_id) is None:
        raise err(404, "ROLE_NOT_FOUND", "Role not found in this circle.", "role_id")
    last = await q1(db, "SELECT COALESCE(MAX(position), -1) AS p FROM circle_checklist_items WHERE circle_id = :c AND deleted_at IS NULL", c=circle_id)
    row = await q1(
        db,
        """INSERT INTO circle_checklist_items (organization_id, circle_id, role_id, text, frequency, position, created_by, updated_by)
           VALUES (:o, :c, :r, :t, :f, :p, :u, :u) RETURNING id""",
        o=ctx.org_id, c=circle_id, r=body.role_id, t=body.text.strip(), f=body.frequency, p=last["p"] + 1, u=ctx.user_id,
    )
    await db.commit()
    return {"id": row["id"]}


async def _item(db, ctx, item_id: UUID) -> dict:
    row = await q1(db, "SELECT * FROM circle_checklist_items WHERE id = :i AND organization_id = :o AND deleted_at IS NULL", i=item_id, o=ctx.org_id)
    if row is None:
        raise err(404, "CHECKLIST_ITEM_NOT_FOUND", ITEM_NOT_FOUND)
    return row


@router.patch("/checklist-items/{item_id}", summary="Change a checklist item")
async def update_checklist_item(item_id: UUID, body: ChecklistUpdate, ctx: CtxDep, db: DbDep) -> dict:
    item = await _item(db, ctx, item_id)
    await _require_edit(db, ctx, item["circle_id"])
    sets, params = set_clause(body.model_dump(exclude_unset=True), {"text", "frequency", "role_id", "position"})
    if sets:
        await x(db, f"UPDATE circle_checklist_items SET {sets}, updated_at = NOW(), updated_by = :u WHERE id = :id", id=item_id, u=ctx.user_id, **params)  # noqa: S608 - fixed column names
    await db.commit()
    return {"ok": True}


@router.delete("/checklist-items/{item_id}", summary="Remove a checklist item (soft)")
async def delete_checklist_item(item_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    item = await _item(db, ctx, item_id)
    await _require_edit(db, ctx, item["circle_id"])
    await x(db, "UPDATE circle_checklist_items SET deleted_at = NOW(), updated_by = :u WHERE id = :id", id=item_id, u=ctx.user_id)
    await db.commit()
    return {"ok": True}


@router.get("/meetings/{meeting_id}/checklist", summary="Checklist of the meeting's circle with this meeting's results and the history")
async def meeting_checklist(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> list[dict]:
    m = await load_meeting(db, ctx, meeting_id)
    items = await q(
        db,
        """SELECT i.id, i.text, i.frequency, r.name AS role_name FROM circle_checklist_items i LEFT JOIN roles r ON r.id = i.role_id
           WHERE i.circle_id = :c AND i.organization_id = :o AND i.deleted_at IS NULL ORDER BY i.position, i.created_at""",
        c=m["circle_id"], o=ctx.org_id,
    )
    now = datetime.now(timezone.utc)
    out = []
    for it in items:
        history = await q(
            db,
            """SELECT cr.status, cr.comment, cr.meeting_id, cr.updated_at AS at FROM checklist_results cr JOIN meetings mt ON mt.id = cr.meeting_id
               WHERE cr.item_id = :i AND cr.meeting_id <> :m ORDER BY cr.updated_at DESC LIMIT 5""",
            i=it["id"], m=meeting_id,
        )
        current = await q1(db, "SELECT status, comment FROM checklist_results WHERE item_id = :i AND meeting_id = :m", i=it["id"], m=meeting_id)
        last_at = next((h["at"] for h in history if h["status"] != "not_relevant"), None)
        out.append({**it, "result": current, "history": history, "due": current is not None or is_due(it["frequency"], last_at, now)})
    return out


@router.put("/meetings/{meeting_id}/checklist/{item_id}", summary="Record done / not done / not relevant for one item")
async def record_checklist(meeting_id: UUID, item_id: UUID, body: ChecklistResult, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_contribute(db, ctx, meeting_id)
    item = await q1(db, "SELECT id FROM circle_checklist_items WHERE id = :i AND circle_id = :c AND deleted_at IS NULL", i=item_id, c=m["circle_id"])
    if item is None:
        raise err(404, "CHECKLIST_ITEM_NOT_FOUND", ITEM_NOT_FOUND)
    await x(
        db,
        """INSERT INTO checklist_results (organization_id, meeting_id, item_id, status, comment, recorded_by) VALUES (:o, :m, :i, :s, :c, :u)
           ON CONFLICT (meeting_id, item_id) DO UPDATE SET status = EXCLUDED.status, comment = EXCLUDED.comment, recorded_by = EXCLUDED.recorded_by, updated_at = NOW()""",
        o=ctx.org_id, m=meeting_id, i=item_id, s=body.status, c=body.comment, u=ctx.user_id,
    )
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


# --------------------------------------------------------------------- reviews


async def _last_meeting_time(db, ctx, m: dict) -> datetime:
    """The end of the previous completed meeting of this circle and type; before that, 30 days ago."""
    row = await q1(
        db,
        """SELECT COALESCE(ended_at, scheduled_at) AS at FROM meetings WHERE organization_id = :o AND circle_id = :c AND meeting_type = :t AND status = 'completed'
             AND deleted_at IS NULL AND id <> :m AND scheduled_at < :s ORDER BY scheduled_at DESC LIMIT 1""",
        o=ctx.org_id, c=m["circle_id"], t=m["meeting_type"], m=m["id"], s=m["scheduled_at"],
    )
    return row["at"] if row else datetime.now(timezone.utc) - timedelta(days=30)


async def _metric_changes(db, card: dict[str, Any], since: datetime) -> dict[str, Any]:
    prev = await q1(db, "SELECT value FROM metric_readings WHERE metric_id = :i AND recorded_at <= :s ORDER BY recorded_at DESC LIMIT 1", i=card["entity_id"], s=since)
    current = card["summary"]["current_value"]
    previous = prev["value"] if prev else None
    return {"previous_value": previous, "change_since_last": None if previous is None else float(current) - float(previous)}


async def _project_changes(db, project_id: str, since: datetime) -> dict[str, Any]:
    row = await q1(
        db,
        """SELECT (SELECT COUNT(*) FROM tasks t WHERE t.project_id = :p AND t.deleted_at IS NULL AND t.completed_at > :s) AS tasks_done,
                  (SELECT COUNT(*) FROM tasks t WHERE t.project_id = :p AND t.deleted_at IS NULL AND t.created_at > :s) AS tasks_new,
                  (SELECT COUNT(*) FROM risks r WHERE r.project_id = :p AND r.deleted_at IS NULL AND r.created_at > :s) AS risks_new""",
        p=UUID(project_id), s=since,
    )
    return dict(row or {})


@router.get("/meetings/{meeting_id}/review/{kind}", summary="Review data of the meeting's circle with changes since the last meeting", responses={404: {"description": "Unknown review"}})
async def review(meeting_id: UUID, kind: Literal["metrics", "projects", "risks", "opportunities", "objectives", "finance"], ctx: CtxDep, db: DbDep) -> dict:
    m = await load_meeting(db, ctx, meeting_id)
    since = await _last_meeting_time(db, ctx, m)
    cid = m["circle_id"]
    if kind == "metrics":
        ids = [(r["id"], "metric") for r in await q(db, "SELECT id FROM metrics WHERE circle_id = :c AND organization_id = :o AND deleted_at IS NULL ORDER BY name", c=cid, o=ctx.org_id)]
    elif kind == "projects":
        ids = [(r["id"], "project") for r in await q(db, "SELECT id FROM projects WHERE circle_id = :c AND organization_id = :o AND deleted_at IS NULL AND status IN ('planned','active','on_hold') ORDER BY name", c=cid, o=ctx.org_id)]
    elif kind == "risks":
        ids = [(r["id"], "risk") for r in await q(db, "SELECT id FROM risks WHERE circle_id = :c AND organization_id = :o AND deleted_at IS NULL AND status IN ('open','mitigating') ORDER BY created_at", c=cid, o=ctx.org_id)]
    elif kind == "opportunities":
        ids = [(r["id"], "opportunity") for r in await q(db, "SELECT id FROM opportunities WHERE circle_id = :c AND organization_id = :o AND deleted_at IS NULL AND stage NOT IN ('won','lost') ORDER BY expected_close NULLS LAST", c=cid, o=ctx.org_id)]
    elif kind == "finance":
        # Only what the caller may see: the registry returns nothing for projects without finance access.
        ids = [(r["id"], "finance") for r in await q(db, "SELECT id FROM projects WHERE circle_id = :c AND organization_id = :o AND deleted_at IS NULL AND status IN ('planned','active','on_hold') ORDER BY name", c=cid, o=ctx.org_id)]
    else:
        ids = [(r["id"], "objective") for r in await q(db, "SELECT id FROM objectives WHERE circle_id = :c AND organization_id = :o AND deleted_at IS NULL ORDER BY created_at", c=cid, o=ctx.org_id)]
    cards = []
    for entity_id, entity_type in ids:
        c = await reg.load(db, ctx, entity_type, entity_id)
        if c is None:
            continue
        if kind == "metrics":
            c["summary"].update(await _metric_changes(db, c, since))
        elif kind == "projects":
            c["summary"]["changes"] = await _project_changes(db, c["entity_id"], since)
        cards.append(c)
    return {"since": since, "cards": cards}


# -------------------------------------------------------------------- tensions


@router.post("/meetings/{meeting_id}/agenda/{item_id}/resolve-tension", summary="Close the tension of an agenda item (resolved or dropped)")
async def resolve_tension(meeting_id: UUID, item_id: UUID, body: TensionResolve, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    await require_contribute(db, ctx, meeting_id)
    item = await q1(db, "SELECT id, tension_id, title FROM agenda_items WHERE id = :i AND meeting_id = :m", i=item_id, m=meeting_id)
    if item is None or item["tension_id"] is None:
        raise err(404, "TENSION_ITEM_NOT_FOUND", "This agenda item has no tension.")
    await x(
        db,
        """UPDATE tensions SET status = :s, resolution_note = :n, outcome_type = CASE WHEN CAST(:s AS varchar) = 'resolved' THEN 'resolution' ELSE outcome_type END,
                  resolved_at = NOW(), updated_at = NOW(), updated_by = :u WHERE id = :t AND organization_id = :o""",
        s=body.status, n=body.note or None, u=ctx.user_id, t=item["tension_id"], o=ctx.org_id,
    )
    await x(db, "UPDATE agenda_items SET status = 'done', outcome = COALESCE(NULLIF(:n, ''), outcome), updated_at = NOW() WHERE id = :i", n=body.note, i=item_id)
    await audit(db, ctx, f"tension.{body.status}", "tension", item["tension_id"], item["title"])
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}
