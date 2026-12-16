"""Minutes of meetings: draft from the meeting, review, publication, corrections, PDF; follow-up preparation."""

from __future__ import annotations

import logging
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, Field
from services import meeting_minutes as mm
from services.ctx import CtxDep, require_write
from services.dbx import DbDep, err, jb, q, q1, x
from services.events import audit, notify
from services.meeting_access import can_contribute, can_run_meeting, load_meeting

router = APIRouter(prefix="/api", tags=["meeting-minutes"])
logger = logging.getLogger(__name__)

NO_MINUTES = "There are no minutes for this meeting yet."


class AgendaNote(BaseModel):
    notes: str | None = Field(default=None, max_length=10000)
    outcome: str | None = Field(default=None, max_length=10000)


class MinutesEdit(BaseModel):
    summary: str | None = Field(default=None, max_length=10000)
    agenda_notes: dict[UUID, AgendaNote] | None = None
    change_note: str | None = Field(default=None, max_length=500)


async def _can_edit(db, ctx, m: dict) -> bool:
    """The secretary, the moderation and administrators write the minutes."""
    return ctx.level != "observer" and (m["secretary_id"] == ctx.user_id or await can_run_meeting(db, ctx, m))


async def _minutes(db, ctx, meeting_id: UUID) -> tuple[dict, dict]:
    m = await load_meeting(db, ctx, meeting_id)
    row = await q1(db, "SELECT * FROM meeting_minutes WHERE meeting_id = :m AND organization_id = :o", m=meeting_id, o=ctx.org_id)
    if row is None:
        raise err(404, "MINUTES_NOT_FOUND", NO_MINUTES)
    if row["status"] != "published" and not (ctx.level == "org_admin" or await can_contribute(db, ctx, m)):
        raise err(404, "MINUTES_NOT_FOUND", NO_MINUTES)  # drafts are not visible to outsiders
    return m, row


@router.get("/meetings/{meeting_id}/minutes", summary="Minutes of a meeting (drafts only for participants)")
async def get_minutes(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    m, row = await _minutes(db, ctx, meeting_id)
    content = row["content"] or {}
    # Tasks are references: their state is read now, the title is the one written at that time.
    ids = [UUID(t["id"]) for t in content.get("tasks", [])]
    states = {r["id"]: r["status"] for r in await q(db, "SELECT id, status FROM tasks WHERE id = ANY(:ids) AND organization_id = :o AND deleted_at IS NULL", ids=ids, o=ctx.org_id)} if ids else {}
    tasks = [{**t, "current_status": states.get(UUID(t["id"]))} for t in content.get("tasks", [])]
    return {**row, "content": {**content, "tasks": tasks}, "can_edit": await _can_edit(db, ctx, m)}


@router.post("/meetings/{meeting_id}/minutes/generate", summary="Build (or rebuild) the draft minutes from what happened in the meeting")
async def generate(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await load_meeting(db, ctx, meeting_id)
    if not await _can_edit(db, ctx, m):
        raise err(403, "MINUTES_FORBIDDEN", "Only the secretary or the moderation can write the minutes.")
    row = await mm.save_draft(db, ctx, m)
    if row["status"] == "published":
        raise err(409, "MINUTES_PUBLISHED", "Published minutes are corrected, not rebuilt.")
    await db.commit()
    return {"id": row["id"], "version": row["version"]}


@router.patch("/meetings/{meeting_id}/minutes", summary="Edit the summary or the notes of agenda items; corrections of published minutes need a reason and become a new version")
async def edit_minutes(meeting_id: UUID, body: MinutesEdit, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m, row = await _minutes(db, ctx, meeting_id)
    if not await _can_edit(db, ctx, m):
        raise err(403, "MINUTES_FORBIDDEN", "Only the secretary or the moderation can write the minutes.")
    published = row["status"] == "published"
    if published and not (body.change_note or "").strip():
        raise err(422, "CHANGE_NOTE_REQUIRED", "Say why the published minutes are corrected.", "change_note")
    notes = {str(k): v.model_dump(exclude_unset=True, exclude_none=True) for k, v in (body.agenda_notes or {}).items()}
    content = mm.apply_edits(row["content"], body.summary, notes)
    version = row["version"] + 1
    new_status = "published" if published else "draft"  # editing a reviewed draft means it needs to be reviewed again
    await x(db, "UPDATE meeting_minutes SET content = CAST(:c AS jsonb), version = :v, status = :s, updated_at = NOW(), updated_by = :u WHERE id = :i", c=jb(content), v=version, s=new_status, u=ctx.user_id, i=row["id"])
    await x(
        db,
        "INSERT INTO meeting_minutes_versions (organization_id, minutes_id, version, content, change_note, changed_by) VALUES (:o, :i, :v, CAST(:c AS jsonb), :n, :u)",
        o=ctx.org_id, i=row["id"], v=version, c=jb(content), n=(body.change_note or "Edited").strip(), u=ctx.user_id,
    )
    await audit(db, ctx, "minutes.corrected" if published else "minutes.edited", "meeting", meeting_id, m["title"])
    await db.commit()
    return {"version": version, "status": new_status}


@router.post("/meetings/{meeting_id}/minutes/review", summary="Mark the draft as checked")
async def review(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m, row = await _minutes(db, ctx, meeting_id)
    if not await _can_edit(db, ctx, m):
        raise err(403, "MINUTES_FORBIDDEN", "Only the secretary or the moderation can review the minutes.")
    if row["status"] != "draft":
        raise err(409, "NOT_A_DRAFT", "Only a draft can be marked as checked.")
    await x(db, "UPDATE meeting_minutes SET status = 'reviewed', reviewed_by = :u, updated_at = NOW() WHERE id = :i", u=ctx.user_id, i=row["id"])
    await db.commit()
    return {"status": "reviewed"}


@router.post("/meetings/{meeting_id}/minutes/publish", summary="Publish checked minutes to all participants")
async def publish(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m, row = await _minutes(db, ctx, meeting_id)
    if not await _can_edit(db, ctx, m):
        raise err(403, "MINUTES_FORBIDDEN", "Only the secretary or the moderation can publish the minutes.")
    if row["status"] != "reviewed":
        raise err(409, "NOT_REVIEWED", "Check the minutes first, then publish them.")
    await x(db, "UPDATE meeting_minutes SET status = 'published', published_by = :u, published_at = NOW(), updated_at = NOW() WHERE id = :i", u=ctx.user_id, i=row["id"])
    people = [p["user_id"] for p in await q(db, "SELECT user_id FROM meeting_participants WHERE meeting_id = :m", m=meeting_id)]
    await notify(db, ctx.org_id, people, "meeting", f"Minutes published: {m['title']}", "", f"/meetings/{meeting_id}", exclude=ctx.user_id)
    await audit(db, ctx, "minutes.published", "meeting", meeting_id, m["title"])
    await db.commit()
    return {"status": "published"}


@router.get("/meetings/{meeting_id}/minutes/versions", summary="All versions of the minutes with the reason of each change")
async def versions(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> list[dict]:
    _, row = await _minutes(db, ctx, meeting_id)
    return await q(
        db,
        """SELECT v.version, v.change_note, v.created_at, u.display_name AS changed_by_name FROM meeting_minutes_versions v LEFT JOIN users u ON u.id = v.changed_by
           WHERE v.minutes_id = :i ORDER BY v.version DESC""",
        i=row["id"],
    )


@router.get("/meetings/{meeting_id}/minutes.pdf", summary="The minutes as a PDF document")
async def minutes_pdf(meeting_id: UUID, ctx: CtxDep, db: DbDep, lang: Literal["en", "de"] = Query(default="en")) -> Response:
    _, row = await _minutes(db, ctx, meeting_id)
    data = mm.render_pdf(row["content"], lang)
    return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": 'attachment; filename="minutes.pdf"'})


@router.get("/meeting-minutes", summary="Archive of published minutes")
async def archive(ctx: CtxDep, db: DbDep, circle_id: UUID | None = None, project_id: UUID | None = None, text: str | None = Query(default=None, max_length=100)) -> list[dict]:
    pattern = f"%{text.strip()}%" if text and text.strip() else None
    return await q(
        db,
        """SELECT mm.meeting_id, m.title, m.meeting_type, m.scheduled_at, c.name AS circle_name, mm.published_at, mm.version
           FROM meeting_minutes mm JOIN meetings m ON m.id = mm.meeting_id JOIN circles c ON c.id = m.circle_id
           WHERE mm.organization_id = :o AND mm.status = 'published' AND m.deleted_at IS NULL AND (CAST(:c AS uuid) IS NULL OR m.circle_id = :c)
             AND (CAST(:p AS uuid) IS NULL OR m.project_id = :p OR EXISTS (SELECT 1 FROM meeting_entity_refs r WHERE r.meeting_id = m.id AND r.entity_type = 'project' AND r.entity_id = :p AND r.deleted_at IS NULL))
             AND (CAST(:t AS varchar) IS NULL OR m.title ILIKE :t OR mm.content::text ILIKE :t)
           ORDER BY m.scheduled_at DESC LIMIT 100""",
        o=ctx.org_id, c=circle_id, p=project_id, t=pattern,
    )


# ------------------------------------------------------------------ follow-up


@router.post("/meetings/{meeting_id}/carry-over", summary="Move unfinished topics to the next meeting (never twice)")
async def carry_over(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await load_meeting(db, ctx, meeting_id)
    if not await _can_edit(db, ctx, m):
        raise err(403, "MEETING_FORBIDDEN", "Only the secretary or the moderation can carry topics over.")
    result = await mm.carry_over(db, ctx, m)
    await db.commit()
    return result


@router.get("/meetings/{meeting_id}/preparation", summary="What to look at before the meeting: open actions, carried topics, last decisions, open tensions")
async def preparation(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> dict[str, Any]:
    m = await load_meeting(db, ctx, meeting_id)
    previous = await q1(
        db,
        """SELECT id, title, scheduled_at FROM meetings WHERE organization_id = :o AND circle_id = :c AND meeting_type = :t AND status = 'completed' AND deleted_at IS NULL
             AND scheduled_at < :s ORDER BY scheduled_at DESC LIMIT 1""",
        o=ctx.org_id, c=m["circle_id"], t=m["meeting_type"], s=m["scheduled_at"],
    )
    open_actions = await q(
        db,
        """SELECT t.id, t.title, t.status, t.due_date, u.display_name AS assignee_name, (t.due_date < CURRENT_DATE) AS overdue FROM tasks t
           JOIN meetings mt ON mt.id = t.meeting_id LEFT JOIN users u ON u.id = t.assignee_id
           WHERE t.organization_id = :o AND t.deleted_at IS NULL AND t.status <> 'done' AND mt.circle_id = :c AND mt.id <> :m ORDER BY t.due_date NULLS LAST LIMIT 50""",
        o=ctx.org_id, c=m["circle_id"], m=meeting_id,
    )
    carried = await q(db, "SELECT a.id, a.title, a.kind, a.carried_from_id FROM agenda_items a WHERE a.meeting_id = :m AND a.carried_from_id IS NOT NULL ORDER BY a.position", m=meeting_id)
    decisions = await q(db, "SELECT id, title, outcome, created_at FROM governance_decisions WHERE meeting_id = :p ORDER BY created_at", p=previous["id"]) if previous else []
    tensions = await q(db, "SELECT id, title, priority FROM tensions WHERE circle_id = :c AND organization_id = :o AND deleted_at IS NULL AND status IN ('open','processing') ORDER BY created_at LIMIT 30", c=m["circle_id"], o=ctx.org_id)
    return {"previous": previous, "open_actions": open_actions, "carried": carried, "last_decisions": decisions, "open_tensions": tensions}


async def draft_on_finish(db, ctx, meeting_id: UUID) -> None:
    """Called when a meeting ends: build the draft minutes and carry open topics over. A failure here must never block closing the meeting."""
    try:
        async with db.begin_nested():
            m = await load_meeting(db, ctx, meeting_id)
            await mm.save_draft(db, ctx, m)
            await mm.carry_over(db, ctx, m)
    except Exception:
        logger.exception("Could not prepare the minutes of meeting %s", meeting_id)
