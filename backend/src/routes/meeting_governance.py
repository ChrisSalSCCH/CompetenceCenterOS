"""Governance meeting: process proposals phase by phase, test objections, decide and implement."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field
from routes.governance import DecisionBody, ProposalUpdate, decide_core, proposal_detail
from routes.meetings import AgendaCreate, add_agenda
from services.ctx import CtxDep, require_write
from services.dbx import DbDep, err, jb, q, q1, set_clause, x
from services.events import audit, notify
from services.governance import FINAL_STATUSES
from services.meeting_access import bump_rev, can_run_meeting, load_meeting, require_contribute, require_run
from services.meeting_governance import build_comparison, target_status

router = APIRouter(prefix="/api", tags=["meeting-governance"])

PROPOSAL_MISSING = "Proposal not found in this meeting."


class LinkBody(BaseModel):
    proposal_id: UUID


class PhaseBody(BaseModel):
    phase_key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,38}$")


class ObjectionTest(BaseModel):
    valid: bool
    note: str = Field(default="", max_length=2000)


class ObjectionResolve(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


async def _linked(db, ctx, meeting_id: UUID, proposal_id: UUID) -> tuple[dict, dict, dict]:
    """(meeting, proposal, agenda item) of a proposal that is part of this meeting."""
    m = await load_meeting(db, ctx, meeting_id)
    p = await q1(db, "SELECT * FROM governance_proposals WHERE id = :p AND organization_id = :o AND deleted_at IS NULL", p=proposal_id, o=ctx.org_id)
    item = await q1(db, "SELECT * FROM agenda_items WHERE meeting_id = :m AND proposal_id = :p", m=meeting_id, p=proposal_id)
    if p is None or item is None:
        raise err(404, "PROPOSAL_NOT_IN_MEETING", PROPOSAL_MISSING)
    return m, p, item


@router.post("/meetings/{meeting_id}/proposals", summary="Put a proposal of the circle on the agenda of this governance meeting")
async def link_proposal(meeting_id: UUID, body: LinkBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_contribute(db, ctx, meeting_id)
    p = await q1(db, "SELECT * FROM governance_proposals WHERE id = :p AND organization_id = :o AND deleted_at IS NULL", p=body.proposal_id, o=ctx.org_id)
    if p is None:
        raise err(404, "PROPOSAL_NOT_FOUND", "Proposal not found.", "proposal_id")
    if p["circle_id"] != m["circle_id"]:
        raise err(422, "WRONG_CIRCLE", "This proposal belongs to another circle; it is processed in that circle's governance meeting.", "proposal_id")
    if p["status"] in FINAL_STATUSES:
        raise err(409, "PROPOSAL_CLOSED", "The proposal is already closed.")
    existing = await q1(db, "SELECT id FROM agenda_items WHERE meeting_id = :m AND proposal_id = :p", m=meeting_id, p=body.proposal_id)
    if existing:
        return {"id": existing["id"], "existing": True}
    await x(db, "UPDATE governance_proposals SET meeting_id = :m, updated_at = NOW() WHERE id = :p", m=meeting_id, p=body.proposal_id)
    res = await add_agenda(meeting_id, AgendaCreate(title=p["title"][:200], kind="proposal", proposal_id=body.proposal_id, phase_key="presentation"), ctx, db)
    return {"id": res["id"], "existing": False}


@router.get("/meetings/{meeting_id}/proposals/{proposal_id}/process", summary="Everything the screen needs for one proposal: text, before/after, comments, state")
async def process(meeting_id: UUID, proposal_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    m, p, item = await _linked(db, ctx, meeting_id, proposal_id)
    detail = await proposal_detail(proposal_id, ctx, db)
    comments = await _comments(db, proposal_id)
    run = await can_run_meeting(db, ctx, m)
    final = p["status"] in FINAL_STATUSES
    return {
        "proposal": detail, "comments": comments, "comparison": await build_comparison(db, ctx, p["changes"]), "phase_key": item["phase_key"], "item_id": item["id"],
        "can_run": run, "can_amend": (p["initiator_id"] == ctx.user_id or run) and not final and ctx.level != "observer", "final": final,
    }


async def _comments(db, proposal_id: UUID) -> list[dict]:
    return await q(
        db,
        """SELECT pc.id, pc.kind, pc.body, pc.status, pc.resolution_note, pc.valid, pc.created_at, pc.author_id, u.display_name AS author_name
           FROM proposal_comments pc JOIN users u ON u.id = pc.author_id WHERE pc.proposal_id = :p ORDER BY pc.created_at""",
        p=proposal_id,
    )


@router.post("/meetings/{meeting_id}/proposals/{proposal_id}/phase", summary="Move a proposal to the next phase of the governance process")
async def proposal_phase(meeting_id: UUID, proposal_id: UUID, body: PhaseBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m = await require_run(db, ctx, meeting_id)
    _, p, item = await _linked(db, ctx, meeting_id, proposal_id)
    meta = next((ph for ph in (m["phases_snapshot"] or []) if ph["key"] == body.phase_key and ph.get("scope") == "item"), None)
    if meta is None:
        raise err(422, "UNKNOWN_PHASE", "This is not a process phase of the meeting's template.", "phase_key")
    if body.phase_key == "implementation" and p["status"] not in FINAL_STATUSES:
        raise err(409, "DECIDE_FIRST", "Decide on the proposal before implementation.")
    if body.phase_key != "implementation" and p["status"] in FINAL_STATUSES:
        raise err(409, "PROPOSAL_CLOSED", "The proposal is already decided.")
    status = target_status(p["workflow"], body.phase_key)
    if p["status"] == "draft" and body.phase_key != "presentation":
        raise err(409, "NOT_SUBMITTED", "Start with the presentation: it submits the proposal.")
    if p["status"] == "draft":
        if not p["changes"]:
            raise err(422, "CHANGES_REQUIRED", "The proposal has no modifications yet. Amend it first.")
        status = status or "submitted"
    if status and p["status"] not in FINAL_STATUSES and status != p["status"]:
        await x(db, "UPDATE governance_proposals SET status = :s, updated_at = NOW(), updated_by = :u WHERE id = :id", s=status, u=ctx.user_id, id=proposal_id)
        await audit(db, ctx, "proposal.advanced", "proposal", proposal_id, f"{p['title']} -> {status}")
        await notify(db, ctx.org_id, [p["initiator_id"]], "governance", f"“{p['title']}” moved to {status}", "", f"/meetings/{meeting_id}", exclude=ctx.user_id)
    await x(db, "UPDATE agenda_items SET phase_key = :k, updated_at = NOW() WHERE id = :i", k=body.phase_key, i=item["id"])
    await x(db, "UPDATE meetings SET phase_key = :k, phase_started_at = NOW(), paused = FALSE, paused_at = NULL, paused_seconds = 0 WHERE id = :id", k=body.phase_key, id=meeting_id)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True, "status": status or p["status"]}


@router.post("/meetings/{meeting_id}/proposals/{proposal_id}/amend", summary="The proposer (or the moderation) amends the proposal during the meeting")
async def amend(meeting_id: UUID, proposal_id: UUID, body: ProposalUpdate, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    m, p, _ = await _linked(db, ctx, meeting_id, proposal_id)
    if p["status"] in FINAL_STATUSES:
        raise err(409, "PROPOSAL_CLOSED", "The proposal is already closed.")
    if p["initiator_id"] != ctx.user_id and not await can_run_meeting(db, ctx, m):
        raise err(403, "AMEND_FORBIDDEN", "Only the proposer or the moderation can amend the proposal.")
    data = body.model_dump(exclude_unset=True, mode="json")
    changed = [k for k in data if data[k] != p.get(k)]
    if "changes" in data:
        data["changes"] = jb(data["changes"])
    sets, params = set_clause(data, {"title", "description", "reason", "expected_impact", "proposal_type", "changes"})
    if sets:
        sets = sets.replace("changes = :changes", "changes = CAST(:changes AS jsonb)")
        await x(db, f"UPDATE governance_proposals SET {sets}, updated_at = NOW(), updated_by = :u WHERE id = :id", id=proposal_id, u=ctx.user_id, **params)  # noqa: S608 - fixed column names
        await x(db, "INSERT INTO proposal_comments (organization_id, proposal_id, author_id, kind, body) VALUES (:o, :p, :u, 'comment', :b)", o=ctx.org_id, p=proposal_id, u=ctx.user_id, b=f"Amended in the meeting: {', '.join(changed) or 'no change'}")
        await audit(db, ctx, "proposal.amended", "proposal", proposal_id, p["title"])
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True, "changed": changed}


async def _objection(db, ctx, meeting_id: UUID, comment_id: UUID) -> dict[str, Any]:
    row = await q1(
        db,
        """SELECT pc.*, gp.status AS pstatus FROM proposal_comments pc JOIN governance_proposals gp ON gp.id = pc.proposal_id
           WHERE pc.id = :c AND pc.organization_id = :o AND pc.kind = 'objection' AND gp.meeting_id = :m""",
        c=comment_id, o=ctx.org_id, m=meeting_id,
    )
    if row is None:
        raise err(404, "OBJECTION_NOT_FOUND", "Objection not found in this meeting.")
    if row["pstatus"] in FINAL_STATUSES:
        raise err(409, "PROPOSAL_CLOSED", "The proposal is already closed.")
    return row


@router.post("/meetings/{meeting_id}/objections/{comment_id}/test", summary="The facilitator tests whether an objection is valid (invalid ones are closed with the reason)")
async def test_objection(meeting_id: UUID, comment_id: UUID, body: ObjectionTest, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    await require_run(db, ctx, meeting_id)
    c = await _objection(db, ctx, meeting_id, comment_id)
    if c["status"] != "open":
        raise err(409, "OBJECTION_CLOSED", "This objection is already closed.")
    if not body.valid and not body.note.strip():
        raise err(422, "NOTE_REQUIRED", "Say why the objection is not valid.", "note")
    if body.valid:
        await x(db, "UPDATE proposal_comments SET valid = TRUE, tested_by = :u, updated_at = NOW() WHERE id = :c", u=ctx.user_id, c=comment_id)
    else:
        await x(db, "UPDATE proposal_comments SET valid = FALSE, tested_by = :u, status = 'resolved', resolution_note = :n, updated_at = NOW() WHERE id = :c", u=ctx.user_id, n=f"Not valid: {body.note.strip()}", c=comment_id)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


@router.post("/meetings/{meeting_id}/objections/{comment_id}/integrate", summary="Close a valid objection because it was integrated into the proposal")
async def integrate_objection(meeting_id: UUID, comment_id: UUID, body: ObjectionResolve, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    await require_run(db, ctx, meeting_id)
    c = await _objection(db, ctx, meeting_id, comment_id)
    if c["status"] != "open":
        raise err(409, "OBJECTION_CLOSED", "This objection is already closed.")
    await x(db, "UPDATE proposal_comments SET status = 'resolved', resolution_note = :n, updated_at = NOW() WHERE id = :c", n=f"Integrated: {body.note.strip()}", c=comment_id)
    await bump_rev(db, meeting_id)
    await db.commit()
    return {"ok": True}


@router.post("/meetings/{meeting_id}/proposals/{proposal_id}/decide", summary="Close the proposal: accept (structure changes now) or reject; open objections block acceptance")
async def decide_in_meeting(meeting_id: UUID, proposal_id: UUID, body: DecisionBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    await require_run(db, ctx, meeting_id)
    _, p, item = await _linked(db, ctx, meeting_id, proposal_id)
    if p["workflow"] == "approval" and body.outcome == "accepted" and p["initiator_id"] == ctx.user_id and ctx.level != "org_admin":
        raise err(403, "SELF_APPROVAL", "Approval workflows require a second person to approve your proposal.")
    open_obj = await q1(db, "SELECT COUNT(*) AS n FROM proposal_comments WHERE proposal_id = :p AND kind = 'objection' AND status = 'open'", p=proposal_id)
    if body.outcome == "accepted" and open_obj and open_obj["n"]:
        raise err(409, "ACCEPTANCE_BLOCKED", f"{open_obj['n']} objection(s) are still open: test and integrate them first.")
    result = await decide_core(db, ctx, p, body)
    await x(db, "UPDATE agenda_items SET phase_key = 'decision', status = 'done', outcome = :o, updated_at = NOW() WHERE id = :i", o=f"{body.outcome}: {p['title']}"[:2000], i=item["id"])
    await x(
        db,
        """INSERT INTO meeting_outcomes (organization_id, meeting_id, agenda_item_id, outcome_type, entity_type, entity_id, title, detail, triggered_by)
           VALUES (:o, :m, :a, 'proposal', 'proposal', :p, :t, :d, :u)""",
        o=ctx.org_id, m=meeting_id, a=item["id"], p=proposal_id, t=f"{body.outcome.capitalize()}: {p['title']}"[:300], d=body.rationale, u=ctx.user_id,
    )
    await bump_rev(db, meeting_id)
    await db.commit()
    return result
