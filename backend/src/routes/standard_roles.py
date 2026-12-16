"""Standard roles: overview per circle, appointment, moderated elections, organization-wide templates."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field
from services.ctx import CtxDep, require_admin, require_circle, require_role, require_write
from services.dbx import DbDep, err, jb, q, q1, x
from services.events import audit, notify
from services.governance import record_change, role_snapshot
from services.orgdata import load_structure
from services.standard_roles import (
    CUSTOM,
    STANDARD_TYPES,
    apply_template_to_roles,
    can_appoint,
    can_document,
    can_moderate,
    circle_members,
    ensure_standard_roles,
    load_templates,
    place_holder,
    voting_member_ids,
)

router = APIRouter(prefix="/api", tags=["standard-roles"])

RoleType = Literal["CIRCLE_LEAD", "CIRCLE_REPRESENTATIVE", "FACILITATOR", "SECRETARY"]
ELECTION_NOT_FOUND = "Election not found."
STANDARD_ROLE_ONLY = "This function exists for standard roles only."
MODERATOR_ONLY = "Only the moderation of the election may do this."
NOT_STANDARD_ROLE = "NOT_A_STANDARD_ROLE"


class AppointBody(BaseModel):
    user_id: UUID
    note: str = Field(min_length=3, max_length=2000)


class ElectionStart(BaseModel):
    term_months: int | None = Field(default=None, ge=1, le=120)
    meeting_id: UUID | None = None


class NominationBody(BaseModel):
    nominee_id: UUID
    reason: str = Field(default="", max_length=1000)


class ProposeBody(BaseModel):
    user_id: UUID
    rationale: str = Field(min_length=3, max_length=2000)


class ObjectionBody(BaseModel):
    body: str = Field(min_length=3, max_length=2000)


class ObjectionUpdate(BaseModel):
    status: Literal["resolved", "withdrawn"]
    resolution_note: str | None = Field(default=None, max_length=2000)


class ConfirmBody(BaseModel):
    note: str = Field(default="", max_length=2000)


class CancelBody(BaseModel):
    note: str = Field(default="", max_length=2000)


class ResolveBody(BaseModel):
    action: Literal["assign", "keep_custom"]
    role_type: RoleType | None = None


class TemplateUpdate(BaseModel):
    display_name: str = Field(min_length=1, max_length=120)
    purpose: str = Field(default="", max_length=2000)
    accountabilities: list[Annotated[str, Field(min_length=1, max_length=600)]] = Field(default_factory=list, max_length=30)
    appointment_method: Literal["appointment", "election"]
    term_months: int | None = Field(default=None, ge=1, le=120)


# ------------------------------------------------------------------ helpers


async def _standard_role(db, ctx, role_id: UUID) -> dict[str, Any]:
    role = await require_role(db, ctx, role_id)
    if role["role_type"] == CUSTOM:
        raise err(409, NOT_STANDARD_ROLE, STANDARD_ROLE_ONLY)
    return role


async def _election(db, ctx, election_id: UUID) -> dict[str, Any]:
    row = await q1(
        db,
        """SELECT e.*, r.name AS role_name, r.role_type, c.name AS circle_name FROM role_elections e
           JOIN roles r ON r.id = e.role_id JOIN circles c ON c.id = e.circle_id
           WHERE e.id = :id AND e.organization_id = :o""",
        id=election_id, o=ctx.org_id,
    )
    if row is None:
        raise err(404, "ELECTION_NOT_FOUND", ELECTION_NOT_FOUND)
    return row


def _role_ref(e: dict[str, Any]) -> dict[str, Any]:
    return {"id": e["role_id"], "name": e["role_name"], "role_type": e["role_type"], "circle_id": e["circle_id"]}


async def _require_moderator(db, ctx, e: dict[str, Any]) -> None:
    require_write(ctx)
    if not await can_moderate(db, ctx, _role_ref(e)):
        raise err(403, "ELECTION_MODERATOR_ONLY", MODERATOR_ONLY)


async def _require_open(e: dict[str, Any], *statuses: str) -> None:
    if e["status"] not in statuses:
        raise err(409, "ELECTION_STATE", f"This step is not possible while the election is {e['status']}.")


async def _require_member(db, ctx, user_id: UUID, field: str) -> None:
    m = await q1(db, "SELECT access_level FROM memberships WHERE organization_id = :o AND user_id = :u AND active", o=ctx.org_id, u=user_id)
    if m is None:
        raise err(404, "PERSON_NOT_FOUND", "This person is not a member of the organization.", field)
    if m["access_level"] == "observer":
        raise err(422, "OBSERVER_CANNOT_HOLD_ROLE", "Observers have read-only access and cannot hold a standard role.", field)


async def _notify_voters(db, ctx, e: dict[str, Any], title: str) -> None:
    voters = await voting_member_ids(db, ctx.org_id, e["circle_id"])
    await notify(db, ctx.org_id, voters, "governance", title, e["role_name"], f"/organization/elections/{e['id']}", exclude=ctx.user_id)


# ------------------------------------------------------------------ overview


@router.get("/circles/{circle_id}/standard-roles", summary="Standard roles of a circle with holders, history, running election and permissions")
async def circle_standard_roles(circle_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    circle = await require_circle(db, ctx, circle_id)
    templates = await load_templates(db, ctx)
    structure = await load_structure(db, ctx.org_id)
    roles = [r for r in structure["roles"] if r["circle_id"] == circle_id]
    history = await q(
        db,
        """SELECT ra.id, ra.role_id, ra.user_id, u.display_name AS name, ra.assignment_type, ra.valid_from, ra.valid_to, ra.ended_reason,
                  ra.decision_note, ra.election_id
           FROM role_assignments ra JOIN roles r ON r.id = ra.role_id JOIN users u ON u.id = ra.user_id
           WHERE r.circle_id = :c AND ra.organization_id = :o AND ra.deleted_at IS NOT NULL AND r.role_type <> 'CUSTOM'
           ORDER BY ra.valid_from DESC, ra.created_at DESC LIMIT 60""",
        c=circle_id, o=ctx.org_id,
    )
    running = await q(
        db,
        """SELECT e.id, e.role_id, e.status, e.proposed_user_id, u.display_name AS proposed_name
           FROM role_elections e LEFT JOIN users u ON u.id = e.proposed_user_id
           WHERE e.circle_id = :c AND e.organization_id = :o AND e.status IN ('nominating','proposed')""",
        c=circle_id, o=ctx.org_id,
    )
    running_by_role = {e["role_id"]: e for e in running}
    out: list[dict[str, Any]] = []
    for r in sorted((r for r in roles if r["role_type"] != CUSTOM), key=lambda r: STANDARD_TYPES.index(r["role_type"])):
        tpl = templates[r["role_type"]]
        ref = {"circle_id": circle_id, "role_type": r["role_type"]}
        holder = r["holders"][0] if r["holders"] else None
        out.append({
            **{k: r[k] for k in ("id", "name", "purpose", "role_type", "accountabilities", "domains", "authorities", "can_govern", "template_customized")},
            "holder": holder,
            "history": [h for h in history if h["role_id"] == r["id"]],
            "election": running_by_role.get(r["id"]),
            "appointment_method": tpl["appointment_method"],
            "term_months": tpl["term_months"],
            "can_appoint": await can_appoint(db, ctx, ref),
            "can_moderate": await can_moderate(db, ctx, ref),
        })
    review = [
        {"id": r["id"], "name": r["name"], "review_note": r["review_note"], "holders": [h["name"] for h in r["holders"]]}
        for r in roles if r["needs_review"]
    ]
    return {
        "circle_id": circle_id,
        "has_parent": circle["parent_id"] is not None,
        "roles": out,
        "needs_review": review,
        "members": await circle_members(db, ctx.org_id, circle_id),
    }


@router.get("/standard-roles/overview", summary="All standard roles of the organization (unfilled, expiring, to review)")
async def standard_roles_overview(ctx: CtxDep, db: DbDep) -> dict:
    rows = await q(
        db,
        """SELECT r.id, r.name, r.role_type, c.id AS circle_id, c.name AS circle_name, ra.user_id, u.display_name AS holder_name,
                  ra.assignment_type, ra.valid_to,
                  (SELECT e.id FROM role_elections e WHERE e.role_id = r.id AND e.status IN ('nominating','proposed') LIMIT 1) AS election_id
           FROM roles r JOIN circles c ON c.id = r.circle_id AND c.deleted_at IS NULL
           LEFT JOIN role_assignments ra ON ra.role_id = r.id AND ra.deleted_at IS NULL LEFT JOIN users u ON u.id = ra.user_id
           WHERE r.organization_id = :o AND r.role_type <> 'CUSTOM' AND r.deleted_at IS NULL ORDER BY c.name, r.role_type""",
        o=ctx.org_id,
    )
    review = await q(
        db,
        """SELECT r.id, r.name, r.review_note, c.id AS circle_id, c.name AS circle_name FROM roles r JOIN circles c ON c.id = r.circle_id
           WHERE r.organization_id = :o AND r.needs_review AND r.deleted_at IS NULL ORDER BY c.name, r.name""",
        o=ctx.org_id,
    )
    return {"roles": rows, "needs_review": review}


# ------------------------------------------------------------- appointment


@router.post(
    "/roles/{role_id}/appoint", summary="Appoint the holder of a standard role (documented decision)",
    responses={403: {"description": "Not allowed to appoint"}, 409: {"description": "Election required or role already held by this person"}},
)
async def appoint(role_id: UUID, body: AppointBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    role = await _standard_role(db, ctx, role_id)
    if not await can_appoint(db, ctx, role):
        raise err(403, "APPOINT_FORBIDDEN", "You are not allowed to appoint the holder of this role.")
    tpl = (await load_templates(db, ctx))[role["role_type"]]
    if tpl["appointment_method"] == "election" and ctx.level != "org_admin":
        raise err(409, "ELECTION_REQUIRED", "This role is filled by election. Start an election instead.")
    running = await q1(db, "SELECT id FROM role_elections WHERE role_id = :r AND status IN ('nominating','proposed')", r=role_id)
    if running:
        raise err(409, "ELECTION_RUNNING", "An election for this role is running. Finish or cancel it first.")
    aid = await place_holder(db, ctx, role, body.user_id, assignment_type="appointment", decision_note=body.note, term_months=tpl["term_months"])
    await db.commit()
    return {"id": aid}


@router.post("/roles/{role_id}/resolve-standard", summary="Decide about an older role that may be a standard role")
async def resolve_standard(role_id: UUID, body: ResolveBody, ctx: CtxDep, db: DbDep) -> dict:
    require_admin(ctx)
    role = await require_role(db, ctx, role_id)
    if role["role_type"] != CUSTOM:
        raise err(409, "ALREADY_STANDARD_ROLE", "This role is already a standard role.")
    before = await role_snapshot(db, ctx.org_id, role_id)
    if body.action == "keep_custom":
        await x(db, "UPDATE roles SET needs_review = FALSE, review_note = 'RESOLVED', updated_at = NOW() WHERE id = :id", id=role_id)
        await ensure_standard_roles(db, ctx, role["circle_id"], source="direct")
    else:
        if body.role_type is None:
            raise err(422, "ROLE_TYPE_REQUIRED", "Choose the standard role this role becomes.", "role_type")
        existing = await q1(db, "SELECT id FROM roles WHERE circle_id = :c AND role_type = :t AND deleted_at IS NULL", c=role["circle_id"], t=body.role_type)
        if existing:
            raise err(409, "STANDARD_ROLE_EXISTS", "This circle already has that standard role.", "role_type")
        holders = await q1(db, "SELECT COUNT(*) AS n FROM role_assignments WHERE role_id = :r AND deleted_at IS NULL", r=role_id)
        if holders["n"] > 1:  # type: ignore[index]
            raise err(409, "ROLE_HAS_MULTIPLE_HOLDERS", "A standard role has exactly one holder. Release the extra holders first.")
        await x(
            db,
            """UPDATE roles SET role_type = :t, allow_multiple = FALSE, can_govern = CASE WHEN :t = 'CIRCLE_LEAD' THEN TRUE ELSE can_govern END,
                      needs_review = FALSE, review_note = NULL, template_key = :k, updated_at = NOW(), updated_by = :u WHERE id = :id""",
            t=body.role_type, k=body.role_type.lower(), u=ctx.user_id, id=role_id,
        )
        # The other candidates of this type were only flagged because of the ambiguity; they stay ordinary roles.
        await x(
            db,
            """UPDATE roles SET needs_review = FALSE, review_note = 'RESOLVED' WHERE circle_id = :c AND needs_review AND deleted_at IS NULL
               AND review_note LIKE :p""",
            c=role["circle_id"], p=f"{body.role_type}:%",
        )
        await ensure_standard_roles(db, ctx, role["circle_id"], source="direct")
    after = await role_snapshot(db, ctx.org_id, role_id)
    await record_change(
        db, ctx, proposal_id=None, circle_id=role["circle_id"], entity_type="role", entity_id=role_id, op="update", before=before, after=after,
        source="direct", summary=f"Reviewed role “{role['name']}”: {body.action}",
    )
    await audit(db, ctx, "standard_role.reviewed", "role", role_id, f"{role['name']}: {body.action} {body.role_type or ''}".strip())
    await db.commit()
    return {"ok": True}


# --------------------------------------------------------------- elections


@router.post(
    "/roles/{role_id}/elections", summary="Start the election of a standard role holder",
    responses={403: {"description": "Only the moderation may start it"}, 409: {"description": "Not an election role, or one is already running"}},
)
async def start_election(role_id: UUID, body: ElectionStart, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    role = await _standard_role(db, ctx, role_id)
    if not await can_moderate(db, ctx, role):
        raise err(403, "ELECTION_MODERATOR_ONLY", "Only the facilitator of the circle (or an administrator) may start an election.")
    tpl = (await load_templates(db, ctx))[role["role_type"]]
    if tpl["appointment_method"] != "election":
        raise err(409, "ELECTION_NOT_ALLOWED", "This role is filled by appointment, not by election.")
    if await q1(db, "SELECT id FROM role_elections WHERE role_id = :r AND status IN ('nominating','proposed')", r=role_id):
        raise err(409, "ELECTION_RUNNING", "An election for this role is already running.")
    if body.meeting_id is not None and await q1(db, "SELECT id FROM meetings WHERE id = :m AND organization_id = :o AND deleted_at IS NULL", m=body.meeting_id, o=ctx.org_id) is None:
        raise err(404, "MEETING_NOT_FOUND", "Meeting not found.", "meeting_id")
    row = await q1(
        db,
        """INSERT INTO role_elections (organization_id, circle_id, role_id, moderator_id, meeting_id, term_months, created_by, updated_by)
           VALUES (:o, :c, :r, :u, :m, :t, :u, :u) RETURNING id""",
        o=ctx.org_id, c=role["circle_id"], r=role_id, u=ctx.user_id, m=body.meeting_id, t=body.term_months or tpl["term_months"],
    )
    eid: UUID = row["id"]  # type: ignore[index]
    await audit(db, ctx, "election.started", "role", role_id, f"Election started for {role['name']}", {"election_id": str(eid)})
    e = await _election(db, ctx, eid)
    await _notify_voters(db, ctx, e, f"Election started: {role['name']}")
    await db.commit()
    return {"id": eid}


@router.get("/elections/{election_id}", summary="Election with nominations, objections and what the caller may do")
async def election_detail(election_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    e = await _election(db, ctx, election_id)
    nominations = await q(
        db,
        """SELECT n.id, n.nominee_id, nu.display_name AS nominee_name, n.nominated_by, bu.display_name AS nominated_by_name, n.reason, n.created_at
           FROM election_nominations n JOIN users nu ON nu.id = n.nominee_id JOIN users bu ON bu.id = n.nominated_by
           WHERE n.election_id = :e ORDER BY n.created_at""",
        e=election_id,
    )
    objections = await q(
        db,
        """SELECT o.id, o.author_id, u.display_name AS author_name, o.body, o.status, o.resolution_note, o.created_at
           FROM election_objections o JOIN users u ON u.id = o.author_id WHERE o.election_id = :e ORDER BY o.created_at""",
        e=election_id,
    )
    names = await q1(
        db,
        """SELECT (SELECT display_name FROM users WHERE id = :m) AS moderator_name, (SELECT display_name FROM users WHERE id = :p) AS proposed_name,
                  (SELECT display_name FROM users WHERE id = :c) AS confirmed_by_name""",
        m=e["moderator_id"], p=e["proposed_user_id"], c=e["confirmed_by"],
    )
    tpl = (await load_templates(db, ctx))[e["role_type"]]
    voters = await voting_member_ids(db, ctx.org_id, e["circle_id"])
    ref = _role_ref(e)
    moderate = await can_moderate(db, ctx, ref)
    current = await q(
        db,
        "SELECT ra.user_id, u.display_name AS name FROM role_assignments ra JOIN users u ON u.id = ra.user_id WHERE ra.role_id = :r AND ra.deleted_at IS NULL",
        r=e["role_id"],
    )
    open_status = e["status"] in ("nominating", "proposed")
    return {
        **e,
        **(names or {}),
        "role": ref,
        "term_months_default": tpl["term_months"],
        "current_holders": current,
        "nominations": nominations,
        "objections": objections,
        "voter_count": len(voters),
        "can_moderate": moderate,
        "can_document": await can_document(db, ctx, ref),
        "can_nominate": open_status and ctx.level != "observer" and (ctx.user_id in voters or moderate),
        "can_object": e["status"] == "proposed" and ctx.user_id in voters,
    }


@router.put("/elections/{election_id}/nomination", summary="Nominate a person (one nomination per voter, can be changed)")
async def nominate(election_id: UUID, body: NominationBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    e = await _election(db, ctx, election_id)
    await _require_open(e, "nominating")
    if ctx.user_id not in await voting_member_ids(db, ctx.org_id, e["circle_id"]) and not await can_moderate(db, ctx, _role_ref(e)):
        raise err(403, "NOT_A_VOTER", "Only members of the circle may nominate.")
    await _require_member(db, ctx, body.nominee_id, "nominee_id")
    await x(
        db,
        """INSERT INTO election_nominations (organization_id, election_id, nominee_id, nominated_by, reason)
           VALUES (:o, :e, :n, :u, :r)
           ON CONFLICT (election_id, nominated_by) DO UPDATE SET nominee_id = EXCLUDED.nominee_id, reason = EXCLUDED.reason, updated_at = NOW()""",
        o=ctx.org_id, e=election_id, n=body.nominee_id, u=ctx.user_id, r=body.reason,
    )
    await db.commit()
    return {"ok": True}


@router.delete("/elections/{election_id}/nomination", summary="Withdraw the caller's nomination")
async def withdraw_nomination(election_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    e = await _election(db, ctx, election_id)
    await _require_open(e, "nominating")
    await x(db, "DELETE FROM election_nominations WHERE election_id = :e AND nominated_by = :u", e=election_id, u=ctx.user_id)
    await db.commit()
    return {"ok": True}


@router.post("/elections/{election_id}/propose", summary="Moderation proposes one of the nominated persons")
async def propose(election_id: UUID, body: ProposeBody, ctx: CtxDep, db: DbDep) -> dict:
    e = await _election(db, ctx, election_id)
    await _require_moderator(db, ctx, e)
    await _require_open(e, "nominating")
    if await q1(db, "SELECT id FROM election_nominations WHERE election_id = :e AND nominee_id = :n", e=election_id, n=body.user_id) is None:
        raise err(422, "NOT_NOMINATED", "Only a nominated person can be proposed.", "user_id")
    await x(
        db,
        "UPDATE role_elections SET status = 'proposed', proposed_user_id = :p, proposal_rationale = :r, updated_at = NOW(), updated_by = :u WHERE id = :id",
        p=body.user_id, r=body.rationale, u=ctx.user_id, id=election_id,
    )
    await _notify_voters(db, ctx, e, f"Proposal for {e['role_name']}: objections welcome")
    await db.commit()
    return {"ok": True}


@router.post("/elections/{election_id}/reopen", summary="Withdraw the proposal and return to nominations")
async def reopen(election_id: UUID, ctx: CtxDep, db: DbDep) -> dict:
    e = await _election(db, ctx, election_id)
    await _require_moderator(db, ctx, e)
    await _require_open(e, "proposed")
    await x(db, "UPDATE election_objections SET status = 'resolved', resolution_note = 'Proposal withdrawn', updated_at = NOW() WHERE election_id = :e AND status = 'open'", e=election_id)
    await x(db, "UPDATE role_elections SET status = 'nominating', proposed_user_id = NULL, proposal_rationale = NULL, updated_at = NOW(), updated_by = :u WHERE id = :id", u=ctx.user_id, id=election_id)
    await db.commit()
    return {"ok": True}


@router.post("/elections/{election_id}/objections", summary="Raise a reasoned objection against the proposal")
async def add_objection(election_id: UUID, body: ObjectionBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    e = await _election(db, ctx, election_id)
    await _require_open(e, "proposed")
    if ctx.user_id not in await voting_member_ids(db, ctx.org_id, e["circle_id"]):
        raise err(403, "NOT_A_VOTER", "Only members of the circle may object.")
    row = await q1(db, "INSERT INTO election_objections (organization_id, election_id, author_id, body) VALUES (:o, :e, :u, :b) RETURNING id", o=ctx.org_id, e=election_id, u=ctx.user_id, b=body.body)
    if e["moderator_id"]:
        await notify(db, ctx.org_id, [e["moderator_id"]], "governance", f"Objection in the election for {e['role_name']}", body.body[:200], f"/organization/elections/{election_id}", exclude=ctx.user_id)
    await db.commit()
    return {"id": row["id"]}  # type: ignore[index]


@router.patch("/elections/{election_id}/objections/{objection_id}", summary="Resolve an objection or withdraw it")
async def update_objection(election_id: UUID, objection_id: UUID, body: ObjectionUpdate, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    e = await _election(db, ctx, election_id)
    obj = await q1(db, "SELECT id, author_id, status FROM election_objections WHERE id = :i AND election_id = :e", i=objection_id, e=election_id)
    if obj is None:
        raise err(404, "OBJECTION_NOT_FOUND", "Objection not found.")
    if body.status == "withdrawn" and obj["author_id"] != ctx.user_id:
        raise err(403, "OBJECTION_AUTHOR_ONLY", "Only the author can withdraw an objection.")
    if body.status == "resolved":
        await _require_moderator(db, ctx, e)
    await x(db, "UPDATE election_objections SET status = :s, resolution_note = :n, updated_at = NOW() WHERE id = :id", s=body.status, n=body.resolution_note, id=objection_id)
    await db.commit()
    return {"ok": True}


@router.post(
    "/elections/{election_id}/confirm", summary="Confirm the result: the proposed person becomes the holder",
    responses={409: {"description": "Objections are still open or the election is not at the proposal stage"}},
)
async def confirm(election_id: UUID, body: ConfirmBody, ctx: CtxDep, db: DbDep) -> dict:
    require_write(ctx)
    e = await _election(db, ctx, election_id)
    if not await can_document(db, ctx, _role_ref(e)):
        raise err(403, "ELECTION_DOCUMENT_FORBIDDEN", "Only the moderation or the secretary of the circle may record the result.")
    await _require_open(e, "proposed")
    open_objections = await q1(db, "SELECT COUNT(*) AS n FROM election_objections WHERE election_id = :e AND status = 'open'", e=election_id)
    if open_objections["n"]:  # type: ignore[index]
        raise err(409, "OBJECTIONS_OPEN", f"{open_objections['n']} objection(s) are still open and must be resolved or withdrawn.")  # type: ignore[index]
    role = await require_role(db, ctx, e["role_id"])
    voters = await voting_member_ids(db, ctx.org_id, e["circle_id"])
    note = body.note.strip() or f"Elected after a moderated election with {len(voters)} eligible member(s); no open objections."
    await place_holder(
        db, ctx, role, e["proposed_user_id"], assignment_type="election", decision_note=note,
        election_id=election_id, term_months=e["term_months"], meeting_id=e["meeting_id"],
    )
    await x(
        db,
        """UPDATE role_elections SET status = 'confirmed', result_note = :n, confirmed_at = NOW(), confirmed_by = :u, updated_at = NOW(), updated_by = :u
           WHERE id = :id""",
        n=note, u=ctx.user_id, id=election_id,
    )
    await db.commit()
    return {"ok": True}


@router.post("/elections/{election_id}/cancel", summary="Cancel a running election")
async def cancel(election_id: UUID, body: CancelBody, ctx: CtxDep, db: DbDep) -> dict:
    e = await _election(db, ctx, election_id)
    await _require_moderator(db, ctx, e)
    await _require_open(e, "nominating", "proposed")
    await x(db, "UPDATE role_elections SET status = 'cancelled', result_note = :n, updated_at = NOW(), updated_by = :u WHERE id = :id", n=body.note or None, u=ctx.user_id, id=election_id)
    await audit(db, ctx, "election.cancelled", "role", e["role_id"], f"Election cancelled for {e['role_name']}")
    await db.commit()
    return {"ok": True}


# --------------------------------------------------------------- templates


@router.get("/standard-roles/config", summary="Organization-wide templates of the standard roles")
async def get_config(ctx: CtxDep, db: DbDep) -> list[dict]:
    templates = await load_templates(db, ctx)
    counts = await q(
        db,
        """SELECT role_type, COUNT(*) AS roles, COUNT(*) FILTER (WHERE template_customized) AS customized
           FROM roles WHERE organization_id = :o AND role_type <> 'CUSTOM' AND deleted_at IS NULL GROUP BY role_type""",
        o=ctx.org_id,
    )
    by_type = {c["role_type"]: c for c in counts}
    return [
        {**templates[t], "roles": by_type.get(t, {}).get("roles", 0), "customized": by_type.get(t, {}).get("customized", 0)}
        for t in STANDARD_TYPES
    ]


@router.get("/standard-roles/config/history", summary="Version history of the templates")
async def config_history(ctx: CtxDep, db: DbDep) -> list[dict]:
    return await q(
        db,
        """SELECT h.id, h.role_type, h.version, h.snapshot, h.created_at, u.display_name AS changed_by_name
           FROM standard_role_template_history h LEFT JOIN users u ON u.id = h.changed_by
           WHERE h.organization_id = :o ORDER BY h.created_at DESC, h.version DESC LIMIT 100""",
        o=ctx.org_id,
    )


@router.put("/standard-roles/config/{role_type}", summary="Change a template (new version; existing roles stay as they are until applied)")
async def update_config(role_type: RoleType, body: TemplateUpdate, ctx: CtxDep, db: DbDep) -> dict:
    require_admin(ctx)
    templates = await load_templates(db, ctx)
    current = templates[role_type]
    version = current["version"] + 1
    await x(
        db,
        """UPDATE standard_role_templates SET display_name = :n, purpose = :p, accountabilities = CAST(:a AS jsonb), appointment_method = :m,
                  term_months = :t, version = :v, updated_at = NOW(), updated_by = :u WHERE id = :id""",
        n=body.display_name.strip(), p=body.purpose, a=jb(body.accountabilities), m=body.appointment_method, t=body.term_months, v=version, u=ctx.user_id, id=current["id"],
    )
    await x(
        db,
        """INSERT INTO standard_role_template_history (organization_id, template_id, role_type, version, snapshot, changed_by)
           VALUES (:o, :id, :t, :v, CAST(:s AS jsonb), :u)""",
        o=ctx.org_id, id=current["id"], t=role_type, v=version, u=ctx.user_id,
        s=jb({"display_name": body.display_name.strip(), "purpose": body.purpose, "accountabilities": body.accountabilities, "appointment_method": body.appointment_method, "term_months": body.term_months}),
    )
    await audit(db, ctx, "standard_role.template_changed", "organization", ctx.org_id, f"Template {role_type} changed to version {version}")
    await db.commit()
    return {"version": version}


@router.post("/standard-roles/config/{role_type}/apply", summary="Copy a template to the roles that were not customised")
async def apply_config(role_type: RoleType, ctx: CtxDep, db: DbDep) -> dict:
    require_admin(ctx)
    changed = await apply_template_to_roles(db, ctx, role_type)
    await audit(db, ctx, "standard_role.template_applied", "organization", ctx.org_id, f"Template {role_type} applied to {changed} role(s)")
    await db.commit()
    return {"changed": changed}
