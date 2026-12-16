"""Meeting references: search any entity, attach it to a meeting or agenda item, freeze it as a snapshot."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from services import meeting_registry as reg
from services.commercial_db import money_hidden
from services.ctx import CtxDep, require_write
from services.dbx import DbDep, err, q, q1, x
from services.meeting_access import bump_rev, load_meeting, require_contribute

router = APIRouter(prefix="/api", tags=["meeting-references"])

EntityType = Literal["metric", "project", "task", "tension", "role", "circle", "objective", "risk", "opportunity", "proposal", "election", "document", "finance", "decision"]
REF_NOT_FOUND = "Reference not found."
ENTITY_NOT_FOUND = "The entity does not exist or you are not allowed to see it."


class RefCreate(BaseModel):
    entity_type: EntityType
    entity_id: UUID
    agenda_item_id: UUID | None = None
    mode: Literal["live", "snapshot"] = "live"
    note: str | None = Field(default=None, max_length=500)


@router.get("/meetings/entities/search", summary="Search entities a meeting may reference")
async def search_entities(
    ctx: CtxDep, db: DbDep, q_text: str = Query(alias="q", min_length=1, max_length=100), types: str | None = Query(default=None, max_length=300), circle_id: UUID | None = None
) -> list[dict]:
    wanted = [t.strip() for t in types.split(",")] if types else None
    return await reg.search(db, ctx, q_text, wanted, circle_id)


@router.get("/meetings/entities/{entity_type}/{entity_id}", summary="Live summary of one entity", responses={404: {"description": ENTITY_NOT_FOUND}})
async def entity_card(entity_type: EntityType, entity_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    c = await reg.load(db, ctx, entity_type, entity_id)
    if c is None:
        raise err(404, "ENTITY_NOT_FOUND", ENTITY_NOT_FOUND)
    return c


@router.get("/meetings/queries/{name}", summary="Dynamic query for agenda items (active projects, overdue milestones, ...)", responses={404: {"description": "Unknown query"}})
async def dynamic_query(name: str, ctx: CtxDep, db: DbDep, circle_id: UUID | None = None, project_id: UUID | None = None) -> list[dict]:
    if name not in reg.QUERY_NAMES:
        raise err(404, "QUERY_NOT_FOUND", "Unknown query.")
    return await reg.run_query(db, ctx, name, circle_id, project_id)


async def _resolve(db, ctx, row: dict[str, Any]) -> dict[str, Any]:
    """A stored reference with the card the CURRENT viewer may see (live) and, for snapshots, the frozen one."""
    live = await reg.load(db, ctx, row["entity_type"], row["entity_id"])
    out: dict[str, Any] = {
        "id": row["id"], "meeting_id": row["meeting_id"], "agenda_item_id": row["agenda_item_id"], "entity_type": row["entity_type"],
        "entity_id": row["entity_id"], "mode": row["mode"], "note": row["note"], "snapshot_at": row["snapshot_at"], "live": live, "snapshot": None, "hidden": False,
    }
    if row["mode"] == "snapshot" and row["snapshot"]:
        if await reg.can_view_stored(db, ctx, row["entity_type"], row["entity_id"]):
            out["snapshot"] = reg.redact_card(row["snapshot"]["card"], money=not money_hidden(ctx))
        else:
            out["hidden"] = True
    elif live is None:
        out["hidden"] = True
    return out


@router.get("/meetings/backlinks", summary="Meetings in which an entity was discussed, with their decisions", responses={404: {"description": ENTITY_NOT_FOUND}})
async def backlinks(entity_type: EntityType, entity_id: UUID, ctx: CtxDep, db: DbDep) -> list[dict]:
    if await reg.load(db, ctx, entity_type, entity_id) is None:
        raise err(404, "ENTITY_NOT_FOUND", ENTITY_NOT_FOUND)
    rows = await q(
        db,
        """SELECT m.id AS meeting_id, m.title, m.scheduled_at, m.meeting_type, c.name AS circle_name FROM meetings m JOIN circles c ON c.id = m.circle_id
           WHERE m.organization_id = :o AND m.deleted_at IS NULL AND m.status <> 'cancelled' AND (
                 EXISTS (SELECT 1 FROM meeting_entity_refs r WHERE r.meeting_id = m.id AND r.entity_type = :t AND r.entity_id = :e AND r.deleted_at IS NULL)
              OR EXISTS (SELECT 1 FROM meeting_outcomes mo WHERE mo.meeting_id = m.id AND mo.entity_type = :t AND mo.entity_id = :e)
              OR (CAST(:t AS varchar) = 'project' AND m.project_id = :e)
              OR (CAST(:t AS varchar) = 'circle' AND m.circle_id = :e)
              OR (CAST(:t AS varchar) = 'role' AND EXISTS (SELECT 1 FROM agenda_items a WHERE a.meeting_id = m.id AND a.role_id = :e)))
           ORDER BY m.scheduled_at DESC LIMIT 20""",
        o=ctx.org_id, t=entity_type, e=entity_id,
    )
    for r in rows:
        r["decisions"] = await q(db, "SELECT id, title FROM governance_decisions WHERE meeting_id = :m ORDER BY created_at LIMIT 5", m=r["meeting_id"])
    return rows


@router.get("/meetings/my-overview", summary="What the meetings ask of me: topics to prepare, follow-up actions, requests to my roles, recent decisions")
async def my_overview(ctx: CtxDep, db: DbDep) -> dict:
    to_prepare = await q(
        db,
        """SELECT a.id, a.title, m.id AS meeting_id, m.title AS meeting_title, m.scheduled_at FROM agenda_items a JOIN meetings m ON m.id = a.meeting_id
           WHERE a.proposer_id = :u AND a.organization_id = :o AND m.deleted_at IS NULL AND m.status = 'scheduled' AND m.scheduled_at > NOW() ORDER BY m.scheduled_at LIMIT 8""",
        u=ctx.user_id, o=ctx.org_id,
    )
    actions = await q(
        db,
        """SELECT t.id, t.title, t.status, t.due_date, (t.due_date < CURRENT_DATE) AS overdue, m.id AS meeting_id, m.title AS meeting_title FROM tasks t JOIN meetings m ON m.id = t.meeting_id
           WHERE t.assignee_id = :u AND t.organization_id = :o AND t.deleted_at IS NULL AND t.status <> 'done' ORDER BY t.due_date NULLS LAST LIMIT 8""",
        u=ctx.user_id, o=ctx.org_id,
    )
    requests = await q(
        db,
        """SELECT o.id, o.title, o.entity_id AS task_id, r.name AS role_name, m.id AS meeting_id, m.title AS meeting_title FROM meeting_outcomes o JOIN roles r ON r.id = o.responsible_role_id
           JOIN meetings m ON m.id = o.meeting_id WHERE o.organization_id = :o AND o.outcome_type = 'request' AND o.status = 'open'
             AND o.responsible_role_id IN (SELECT role_id FROM role_assignments WHERE user_id = :u AND deleted_at IS NULL) ORDER BY o.created_at DESC LIMIT 8""",
        u=ctx.user_id, o=ctx.org_id,
    )
    decisions = await q(
        db,
        """SELECT d.id, d.title, d.outcome, d.created_at, d.meeting_id, c.name AS circle_name FROM governance_decisions d LEFT JOIN circles c ON c.id = d.circle_id
           WHERE d.organization_id = :o AND d.meeting_id IS NOT NULL AND d.created_at > NOW() - INTERVAL '21 days'
             AND d.circle_id IN (SELECT r.circle_id FROM role_assignments ra JOIN roles r ON r.id = ra.role_id WHERE ra.user_id = :u AND ra.deleted_at IS NULL) ORDER BY d.created_at DESC LIMIT 6""",
        u=ctx.user_id, o=ctx.org_id,
    )
    return {"to_prepare": to_prepare, "actions": actions, "requests": requests, "decisions": decisions}


@router.get("/meetings/{meeting_id}/refs", summary="Entities referenced by a meeting")
async def list_refs(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> list[dict]:
    await load_meeting(db, ctx, meeting_id)
    rows = await q(db, "SELECT * FROM meeting_entity_refs WHERE meeting_id = :m AND organization_id = :o AND deleted_at IS NULL ORDER BY created_at", m=meeting_id, o=ctx.org_id)
    return [await _resolve(db, ctx, r) for r in rows]


@router.post("/meetings/{meeting_id}/refs", summary="Attach an entity to a meeting or agenda item")
async def add_ref(meeting_id: UUID, body: RefCreate, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    await require_contribute(db, ctx, meeting_id)
    if body.agenda_item_id:
        item = await q1(db, "SELECT 1 AS ok FROM agenda_items WHERE id = :i AND meeting_id = :m", i=body.agenda_item_id, m=meeting_id)
        if item is None:
            raise err(404, "AGENDA_NOT_FOUND", "Agenda item not found.", "agenda_item_id")
    snap = await reg.snapshot(db, ctx, body.entity_type, body.entity_id)
    if snap is None:
        raise err(404, "ENTITY_NOT_FOUND", ENTITY_NOT_FOUND, "entity_id")
    existing = await q1(
        db,
        """SELECT id FROM meeting_entity_refs WHERE meeting_id = :m AND COALESCE(agenda_item_id, '00000000-0000-0000-0000-000000000000'::uuid) = COALESCE(CAST(:a AS uuid), '00000000-0000-0000-0000-000000000000'::uuid)
             AND entity_type = :t AND entity_id = :e AND deleted_at IS NULL""",
        m=meeting_id, a=body.agenda_item_id, t=body.entity_type, e=body.entity_id,
    )
    if existing:
        return {"id": existing["id"], "existing": True}
    frozen = body.mode == "snapshot"
    row = await q1(
        db,
        """INSERT INTO meeting_entity_refs (organization_id, meeting_id, agenda_item_id, entity_type, entity_id, mode, snapshot, snapshot_at, snapshot_by, note, created_by, updated_by)
           VALUES (:o, :m, :a, :t, :e, :mode, CAST(:s AS jsonb), :sa, :sb, :n, :u, :u) RETURNING id""",
        o=ctx.org_id, m=meeting_id, a=body.agenda_item_id, t=body.entity_type, e=body.entity_id, mode=body.mode,
        s=reg.snapshot_json(snap) if frozen else None, sa=snap["taken_at"] if frozen else None, sb=ctx.user_id if frozen else None, n=body.note, u=ctx.user_id,
    )
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"id": row["id"], "existing": False}


async def _ref(db, ctx, ref_id: UUID) -> dict:
    row = await q1(db, "SELECT * FROM meeting_entity_refs WHERE id = :i AND organization_id = :o AND deleted_at IS NULL", i=ref_id, o=ctx.org_id)
    if row is None:
        raise err(404, "REF_NOT_FOUND", REF_NOT_FOUND)
    return row


@router.post("/meetings/refs/{ref_id}/snapshot", summary="Freeze the current state of a referenced entity")
async def take_snapshot(ref_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    ref = await _ref(db, ctx, ref_id)
    await require_contribute(db, ctx, ref["meeting_id"])
    snap = await reg.snapshot(db, ctx, ref["entity_type"], ref["entity_id"])
    if snap is None:
        raise err(404, "ENTITY_NOT_FOUND", ENTITY_NOT_FOUND)
    await x(
        db,
        "UPDATE meeting_entity_refs SET mode = 'snapshot', snapshot = CAST(:s AS jsonb), snapshot_at = :sa, snapshot_by = :u, updated_at = NOW(), updated_by = :u WHERE id = :i",
        s=reg.snapshot_json(snap), sa=snap["taken_at"], u=ctx.user_id, i=ref_id,
    )
    await bump_rev(db, ref["meeting_id"])
    await db.commit()
    return {"ok": True, "snapshot_at": snap["taken_at"]}


@router.delete("/meetings/refs/{ref_id}", summary="Remove a reference (soft)")
async def remove_ref(ref_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    ref = await _ref(db, ctx, ref_id)
    await require_contribute(db, ctx, ref["meeting_id"])
    await x(db, "UPDATE meeting_entity_refs SET deleted_at = NOW(), updated_by = :u WHERE id = :i", i=ref_id, u=ctx.user_id)
    await bump_rev(db, ref["meeting_id"])
    await db.commit()
    return {"ok": True}
