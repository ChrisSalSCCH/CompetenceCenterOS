"""Meeting formats beyond tactical and governance: retrospective board and free context for sync/custom meetings."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field
from services.ctx import CtxDep, require_write
from services.dbx import DbDep, err, jb, q, q1, x
from services.meeting_access import bump_rev, can_run_meeting, load_meeting, require_contribute, require_run
from services.meeting_templates import RETRO_METHODS

router = APIRouter(prefix="/api", tags=["meeting-formats"])

MAX_VOTES = 3
RetroMethod = Literal["ssc", "well_improve", "mad_sad_glad", "four_ls", "custom"]
ITEM_NOT_FOUND = "Retrospective note not found."


class MethodBody(BaseModel):
    method: RetroMethod


class RetroItemCreate(BaseModel):
    column_key: str = Field(min_length=1, max_length=30)
    body: str = Field(min_length=1, max_length=1000)
    anonymous: bool = True


class GroupBody(BaseModel):
    group_id: UUID | None = None


class ContextBody(BaseModel):
    circle_ids: list[UUID] = Field(default_factory=list, max_length=20)
    project_ids: list[UUID] = Field(default_factory=list, max_length=20)
    opportunity_ids: list[UUID] = Field(default_factory=list, max_length=20)
    crm_org_ids: list[UUID] = Field(default_factory=list, max_length=20)
    person_ids: list[UUID] = Field(default_factory=list, max_length=50)
    product: str = Field(default="", max_length=160)
    initiative: str = Field(default="", max_length=160)


# ----------------------------------------------------------------- retro rules


def notes_revealed(phases: list[dict[str, Any]], phase_key: str | None, status: str) -> bool:
    """Notes stay private until the collect phase is over, so nobody is influenced by others."""
    if status == "completed":
        return True
    keys = [p["key"] for p in phases]
    if "collect" not in keys or phase_key not in keys:
        return False
    return keys.index(phase_key) > keys.index("collect")


def visible_to(item: dict[str, Any], viewer_id: UUID, revealed: bool) -> bool:
    return revealed or item["author_id"] == viewer_id


def columns_of(method: str | None) -> list[list[str]]:
    return RETRO_METHODS.get(method or "ssc", RETRO_METHODS["ssc"])["columns"]


async def _item(db, ctx, meeting_id: UUID, item_id: UUID) -> dict:
    row = await q1(db, "SELECT * FROM retro_items WHERE id = :i AND meeting_id = :m AND organization_id = :o AND deleted_at IS NULL", i=item_id, m=meeting_id, o=ctx.org_id)
    if row is None:
        raise err(404, "RETRO_ITEM_NOT_FOUND", ITEM_NOT_FOUND)
    return row


@router.get("/meetings/{meeting_id}/retro", summary="The retrospective board as the caller may see it")
async def retro_board(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    m = await load_meeting(db, ctx, meeting_id)
    revealed = notes_revealed(m["phases_snapshot"] or [], m["phase_key"], m["status"])
    rows = await q(
        db,
        """SELECT r.id, r.column_key, r.body, r.author_id, r.anonymous, r.group_id, u.display_name AS author_name,
                  (SELECT COUNT(*) FROM retro_votes v WHERE v.item_id = r.id) AS votes,
                  EXISTS (SELECT 1 FROM retro_votes v WHERE v.item_id = r.id AND v.user_id = :u) AS my_vote
           FROM retro_items r JOIN users u ON u.id = r.author_id WHERE r.meeting_id = :m AND r.deleted_at IS NULL ORDER BY r.created_at""",
        m=meeting_id, u=ctx.user_id,
    )
    items, hidden = [], 0
    for r in rows:
        if not visible_to(r, ctx.user_id, revealed):
            hidden += 1
            continue
        items.append({
            "id": r["id"], "column_key": r["column_key"], "body": r["body"], "group_id": r["group_id"], "votes": r["votes"] if revealed else 0, "my_vote": r["my_vote"],
            "mine": r["author_id"] == ctx.user_id, "author_name": None if r["anonymous"] else r["author_name"],
        })
    used = await q1(db, "SELECT COUNT(*) AS n FROM retro_votes v JOIN retro_items r ON r.id = v.item_id WHERE r.meeting_id = :m AND v.user_id = :u", m=meeting_id, u=ctx.user_id)
    return {
        "method": m["retro_method"] or "ssc", "method_name": RETRO_METHODS.get(m["retro_method"] or "ssc", RETRO_METHODS["ssc"])["name"], "columns": columns_of(m["retro_method"]),
        "phase_key": m["phase_key"], "revealed": revealed, "hidden_count": hidden, "items": items, "votes_left": MAX_VOTES - (used["n"] if used else 0), "max_votes": MAX_VOTES,
    }


@router.put("/meetings/{meeting_id}/retro/method", summary="Choose the retrospective method (only while the board is empty)")
async def set_method(meeting_id: UUID, body: MethodBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    await require_run(db, ctx, meeting_id)
    n = await q1(db, "SELECT COUNT(*) AS n FROM retro_items WHERE meeting_id = :m AND deleted_at IS NULL", m=meeting_id)
    if n and n["n"]:
        raise err(409, "BOARD_NOT_EMPTY", "The method cannot change once notes exist.")
    await x(db, "UPDATE meetings SET retro_method = :r WHERE id = :id", r=body.method, id=meeting_id)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


@router.post("/meetings/{meeting_id}/retro/items", summary="Add a note (anonymous by default; only while collecting)")
async def add_note(meeting_id: UUID, body: RetroItemCreate, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_contribute(db, ctx, meeting_id)
    if body.column_key not in {c[0] for c in columns_of(m["retro_method"])}:
        raise err(422, "UNKNOWN_COLUMN", "This column does not exist for the chosen method.", "column_key")
    if m["phase_key"] != "collect" and not await can_run_meeting(db, ctx, m):
        raise err(409, "NOT_COLLECTING", "Notes can only be added while collecting.")
    row = await q1(
        db,
        "INSERT INTO retro_items (organization_id, meeting_id, column_key, body, author_id, anonymous) VALUES (:o, :m, :c, :b, :u, :a) RETURNING id",
        o=ctx.org_id, m=meeting_id, c=body.column_key, b=body.body.strip(), u=ctx.user_id, a=body.anonymous,
    )
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"id": row["id"]}


@router.delete("/meetings/{meeting_id}/retro/items/{item_id}", summary="Remove a note (its author or the moderation)")
async def delete_note(meeting_id: UUID, item_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_contribute(db, ctx, meeting_id)
    item = await _item(db, ctx, meeting_id, item_id)
    if item["author_id"] != ctx.user_id and not await can_run_meeting(db, ctx, m):
        raise err(403, "RETRO_FORBIDDEN", "Only the author or the moderation can remove a note.")
    await x(db, "UPDATE retro_items SET deleted_at = NOW(), updated_at = NOW() WHERE id = :i OR group_id = :i", i=item_id)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


@router.put("/meetings/{meeting_id}/retro/items/{item_id}/group", summary="Cluster a note under another one (or release it)")
async def group_note(meeting_id: UUID, item_id: UUID, body: GroupBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_contribute(db, ctx, meeting_id)
    if m["phase_key"] != "group" and not await can_run_meeting(db, ctx, m):
        raise err(409, "NOT_GROUPING", "Notes are clustered in the group phase.")
    await _item(db, ctx, meeting_id, item_id)
    if body.group_id:
        head = await _item(db, ctx, meeting_id, body.group_id)
        if head["id"] == item_id or head["group_id"] is not None:
            raise err(422, "INVALID_GROUP", "Choose a note that is not itself part of a cluster.", "group_id")
        await x(db, "UPDATE retro_items SET group_id = :g, updated_at = NOW() WHERE id = :i OR group_id = :i", g=body.group_id, i=item_id)
    else:
        await x(db, "UPDATE retro_items SET group_id = NULL, updated_at = NOW() WHERE id = :i", i=item_id)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


@router.post("/meetings/{meeting_id}/retro/items/{item_id}/vote", summary="Put one of your dots on a note or cluster")
async def vote(meeting_id: UUID, item_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_contribute(db, ctx, meeting_id)
    if m["phase_key"] != "vote":
        raise err(409, "NOT_VOTING", "Dots can only be placed in the vote phase.")
    item = await _item(db, ctx, meeting_id, item_id)
    target = item["group_id"] or item["id"]  # a dot always counts for the whole cluster
    used = await q1(db, "SELECT COUNT(*) AS n FROM retro_votes v JOIN retro_items r ON r.id = v.item_id WHERE r.meeting_id = :m AND v.user_id = :u", m=meeting_id, u=ctx.user_id)
    if used and used["n"] >= MAX_VOTES:
        raise err(409, "NO_VOTES_LEFT", f"You have used all {MAX_VOTES} dots.")
    await x(db, "INSERT INTO retro_votes (organization_id, item_id, user_id) VALUES (:o, :i, :u)", o=ctx.org_id, i=target, u=ctx.user_id)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


@router.delete("/meetings/{meeting_id}/retro/items/{item_id}/vote", summary="Take one of your dots back")
async def unvote(meeting_id: UUID, item_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_contribute(db, ctx, meeting_id)
    if m["phase_key"] != "vote":
        raise err(409, "NOT_VOTING", "Dots can only be changed in the vote phase.")
    item = await _item(db, ctx, meeting_id, item_id)
    target = item["group_id"] or item["id"]
    await x(db, "DELETE FROM retro_votes WHERE id = (SELECT id FROM retro_votes WHERE item_id = :i AND user_id = :u LIMIT 1)", i=target, u=ctx.user_id)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


@router.get("/meetings/{meeting_id}/retro/previous-actions", summary="Actions agreed in earlier retrospectives of this circle and their state")
async def previous_actions(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> list[dict]:
    m = await load_meeting(db, ctx, meeting_id)
    return await q(
        db,
        """SELECT t.id, t.title, t.status, t.due_date, u.display_name AS assignee_name, mt.title AS meeting_title, mt.scheduled_at
           FROM tasks t JOIN meetings mt ON mt.id = t.meeting_id LEFT JOIN users u ON u.id = t.assignee_id
           WHERE t.organization_id = :o AND t.deleted_at IS NULL AND mt.deleted_at IS NULL AND mt.meeting_type = 'retrospective' AND mt.circle_id = :c
             AND mt.id <> :m AND mt.scheduled_at < :s ORDER BY (t.status = 'done'), mt.scheduled_at DESC LIMIT 40""",
        o=ctx.org_id, c=m["circle_id"], m=meeting_id, s=m["scheduled_at"],
    )


# ----------------------------------------------------------------- free context


async def _check_ids(db, ctx, table: str, ids: list[UUID], field: str, soft_delete: bool = True) -> None:
    for i in set(ids):
        extra = " AND deleted_at IS NULL" if soft_delete else ""
        row = await q1(db, f"SELECT 1 AS ok FROM {table} WHERE id = :i AND organization_id = :o{extra}", i=i, o=ctx.org_id)  # noqa: S608 - fixed table names
        if row is None:
            raise err(404, "CONTEXT_NOT_FOUND", "A referenced entry does not exist.", field)


@router.put("/meetings/{meeting_id}/context", summary="What a sync or custom meeting is about: circles, projects, customers, opportunities, people, topics")
async def set_context(meeting_id: UUID, body: ContextBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    await require_run(db, ctx, meeting_id)
    await _check_ids(db, ctx, "circles", body.circle_ids, "circle_ids")
    await _check_ids(db, ctx, "projects", body.project_ids, "project_ids")
    await _check_ids(db, ctx, "opportunities", body.opportunity_ids, "opportunity_ids")
    await _check_ids(db, ctx, "crm_organizations", body.crm_org_ids, "crm_org_ids")
    for pid in set(body.person_ids):
        if await q1(db, "SELECT 1 AS ok FROM memberships WHERE user_id = :u AND organization_id = :o AND active", u=pid, o=ctx.org_id) is None:
            raise err(404, "PERSON_NOT_FOUND", "A person is not a member of this organization.", "person_ids")
    await x(db, "UPDATE meetings SET context = CAST(:c AS jsonb) WHERE id = :id", c=jb(body.model_dump(mode="json")), id=meeting_id)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


@router.get("/meetings/{meeting_id}/context", summary="The context of a meeting with readable names")
async def get_context(meeting_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    m = await load_meeting(db, ctx, meeting_id)
    data = m["context"] or {}

    async def names(sql: str, key: str) -> list[dict]:
        ids = [UUID(str(i)) for i in data.get(key, [])]
        return await q(db, sql, ids=ids, o=ctx.org_id) if ids else []

    return {
        "circles": await names("SELECT id, name FROM circles WHERE id = ANY(:ids) AND organization_id = :o AND deleted_at IS NULL", "circle_ids"),
        "projects": await names("SELECT id, name FROM projects WHERE id = ANY(:ids) AND organization_id = :o AND deleted_at IS NULL", "project_ids"),
        "opportunities": await names("SELECT id, title AS name FROM opportunities WHERE id = ANY(:ids) AND organization_id = :o AND deleted_at IS NULL", "opportunity_ids"),
        "customers": await names("SELECT id, name FROM crm_organizations WHERE id = ANY(:ids) AND organization_id = :o AND deleted_at IS NULL", "crm_org_ids"),
        "people": await names("SELECT id, display_name AS name FROM users WHERE id = ANY(:ids)", "person_ids"),
        "product": data.get("product", ""), "initiative": data.get("initiative", ""),
    }
