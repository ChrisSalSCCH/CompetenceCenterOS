"""Suggestions of the optional meeting assistants. Nothing happens until a person accepts a suggestion."""

from __future__ import annotations

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field
from routes.meetings import AgendaCreate, add_agenda
from routes.work import TaskCreate, create_task
from services import meeting_agents as ag
from services.ctx import CtxDep, require_write
from services.dbx import DbDep, err, jb, q, q1, x
from services.events import audit
from services.meeting_access import bump_rev, load_meeting, require_contribute

router = APIRouter(prefix="/api", tags=["meeting-assistants"])

SUGGESTION_NOT_FOUND = "Suggestion not found."


class GenerateBody(BaseModel):
    agent: Literal["preparation", "assistant", "followup"]
    use_llm: bool = False


class AcceptBody(BaseModel):
    assignee_id: UUID | None = None
    due_date: date | None = None


@router.get("/meetings/{meeting_id}/suggestions", summary="Suggestions of the assistants for this meeting")
async def list_suggestions(meeting_id: UUID, ctx: CtxDep, db: DbDep, status: Literal["proposed", "accepted", "dismissed", "all"] = "proposed") -> list[dict]:
    await load_meeting(db, ctx, meeting_id)
    return await q(
        db,
        """SELECT id, agent, kind, title, detail, payload, source, status, created_at FROM meeting_suggestions
           WHERE meeting_id = :m AND organization_id = :o AND (CAST(:s AS varchar) = 'all' OR status = CAST(:s AS varchar)) ORDER BY created_at DESC LIMIT 100""",
        m=meeting_id, o=ctx.org_id, s=status,
    )


@router.post("/meetings/{meeting_id}/suggestions/generate", summary="Let an assistant look at the meeting (rules always; AI provider only if asked and configured)")
async def generate(meeting_id: UUID, body: GenerateBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_contribute(db, ctx, meeting_id)
    agenda = await q(db, "SELECT title, tension_id FROM agenda_items WHERE meeting_id = :m", m=meeting_id)
    titles = {a["title"].strip().lower() for a in agenda}
    on_agenda = {a["tension_id"] for a in agenda if a["tension_id"]}
    if body.agent == "preparation":
        candidates = await ag.preparation_rules(db, ctx, m, on_agenda)
    elif body.agent == "assistant":
        candidates = await ag.assistant_rules(db, m)
    else:
        candidates = await ag.followup_rules(db, ctx, m)
    problem = None
    if body.use_llm:
        extra, problem = await ag.llm_suggestions(db, ctx, m, body.agent)
        candidates += extra
    known = {r["payload"].get("key", "") for r in await q(db, "SELECT payload FROM meeting_suggestions WHERE meeting_id = :m", m=meeting_id)}
    fresh = ag.new_only(candidates, known, titles)
    for s in fresh:
        await x(
            db,
            "INSERT INTO meeting_suggestions (organization_id, meeting_id, agent, kind, title, detail, payload, source) VALUES (:o, :m, :a, :k, :t, :d, CAST(:p AS jsonb), :s)",
            o=ctx.org_id, m=meeting_id, a=s["agent"], k=s["kind"], t=s["title"], d=s["detail"], p=jb(s["payload"]), s=s["source"],
        )
    await db.commit()
    return {"created": len(fresh), "llm_problem": problem}


async def _open(db, ctx, meeting_id: UUID, suggestion_id: UUID) -> dict:
    row = await q1(db, "SELECT * FROM meeting_suggestions WHERE id = :i AND meeting_id = :m AND organization_id = :o", i=suggestion_id, m=meeting_id, o=ctx.org_id)
    if row is None:
        raise err(404, "SUGGESTION_NOT_FOUND", SUGGESTION_NOT_FOUND)
    if row["status"] != "proposed":
        raise err(409, "SUGGESTION_DECIDED", "This suggestion was already decided.")
    return row


@router.post("/meetings/{meeting_id}/suggestions/{suggestion_id}/accept", summary="Accept a suggestion: this creates the agenda item, task or note with the accepting person's rights")
async def accept(meeting_id: UUID, suggestion_id: UUID, body: AcceptBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_contribute(db, ctx, meeting_id)
    s = await _open(db, ctx, meeting_id, suggestion_id)
    created: dict = {}
    payload = s["payload"] or {}
    if s["kind"] == "agenda_item":
        tension = payload.get("tension_id")
        res = await add_agenda(meeting_id, AgendaCreate(title=s["title"][:200], kind=payload.get("agenda_kind", "custom") if not tension else "tension", tension_id=UUID(tension) if tension else None, description=s["detail"][:4000]), ctx, db)
        created = {"agenda_item_id": res["id"]}
    elif s["kind"] == "task":
        res = await create_task(
            TaskCreate(title=s["title"][:200], description=f"Suggested by the meeting assistant, accepted by {ctx.name}.\n\n{s['detail']}".strip()[:10000], assignee_id=body.assignee_id, circle_id=m["circle_id"], meeting_id=meeting_id, due_date=body.due_date),
            ctx, db,
        )
        created = {"task_id": res["id"]}
    elif s["kind"] == "note":
        text = f"{s['title']}" + (f": {s['detail']}" if s["detail"] else "")
        await x(db, "UPDATE meetings SET notes = LEFT(CASE WHEN notes = '' THEN :t ELSE notes || E'\n' || :t END, 20000) WHERE id = :id", t=text, id=meeting_id)
    await x(db, "UPDATE meeting_suggestions SET status = 'accepted', decided_by = :u, decided_at = NOW() WHERE id = :i", u=ctx.user_id, i=suggestion_id)
    await audit(db, ctx, "meeting.suggestion.accepted", "meeting", meeting_id, s["title"])
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True, **created}


@router.post("/meetings/{meeting_id}/suggestions/{suggestion_id}/dismiss", summary="Discard a suggestion")
async def dismiss(meeting_id: UUID, suggestion_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    await require_contribute(db, ctx, meeting_id)
    await _open(db, ctx, meeting_id, suggestion_id)
    await x(db, "UPDATE meeting_suggestions SET status = 'dismissed', decided_by = :u, decided_at = NOW() WHERE id = :i", u=ctx.user_id, i=suggestion_id)
    await db.commit()
    return {"ok": True}
