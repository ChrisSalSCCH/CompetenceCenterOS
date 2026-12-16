"""Standard roles of every circle: Circle Lead, Circle Representative, Facilitator, Secretary.

They are ordinary rows of `roles` marked by `role_type`, filled through ordinary `role_assignments`. This module
holds everything that is specific to them: the organization-wide templates, creating the missing roles of a
circle, classifying roles that existed before the feature, placing a holder (appointment or election), the
derived circle membership of representatives, permissions and the follow-up for future meetings.

It imports the governance engine at module level; the governance engine imports this module only inside
functions, so there is no import cycle.
"""

from __future__ import annotations

import calendar
import json
import logging
import re
import time
from datetime import date, timedelta
from typing import Any
from uuid import UUID

from database import async_session
from services.ctx import Ctx
from services.dbx import err, jb, q, q1, x
from services.events import audit, notify
from services.governance import _replace_items, record_change, role_snapshot

logger = logging.getLogger(__name__)

LEAD = "CIRCLE_LEAD"
REPRESENTATIVE = "CIRCLE_REPRESENTATIVE"
FACILITATOR = "FACILITATOR"
SECRETARY = "SECRETARY"
CUSTOM = "CUSTOM"
STANDARD_TYPES = (LEAD, REPRESENTATIVE, FACILITATOR, SECRETARY)
RESOLVED_NOTE = "RESOLVED"
RECONCILE_LOCK_KEY = 727_002
STANDARD_ROLE_PROTECTED = "STANDARD_ROLE_PROTECTED"

DEFAULT_TEMPLATES: dict[str, dict[str, Any]] = {
    LEAD: {
        "display_name": "Circle Lead",
        "purpose": "The circle's purpose is pursued coherently and its governance stays healthy.",
        "accountabilities": [
            "Setting priorities and allocating the circle's resources among its roles and subcircles",
            "Assigning people to the circle's roles",
            "Resolving tensions that the circle's roles cannot resolve themselves",
        ],
        "appointment_method": "appointment",
        "term_months": None,
        "can_govern": True,
    },
    REPRESENTATIVE: {
        "display_name": "Circle Representative",
        "purpose": "The circle's tensions and perspective are heard in the next larger circle.",
        "accountabilities": [
            "Bringing the circle's tensions that it cannot resolve itself to the parent circle",
            "Representing the circle in the governance and tactical meetings of the parent circle",
            "Reporting relevant decisions of the parent circle back to the circle",
        ],
        "appointment_method": "election",
        "term_months": 12,
        "can_govern": False,
    },
    FACILITATOR: {
        "display_name": "Facilitator",
        "purpose": "Meetings of the circle are effective, inclusive and follow the agreed process.",
        "accountabilities": [
            "Facilitating the circle's governance and tactical meetings",
            "Coaching members on the meeting process",
            "Moderating elections for the circle's roles",
        ],
        "appointment_method": "election",
        "term_months": 12,
        "can_govern": False,
    },
    SECRETARY: {
        "display_name": "Secretary",
        "purpose": "The circle's records are complete, accessible and trustworthy.",
        "accountabilities": [
            "Scheduling the circle's meetings and inviting the members",
            "Capturing and publishing meeting outcomes and decisions",
            "Maintaining the circle's governance records",
        ],
        "appointment_method": "election",
        "term_months": 12,
        "can_govern": False,
    },
}

LEGACY_NAMES: dict[str, set[str]] = {
    LEAD: {"circle lead", "lead link", "lead"},
    REPRESENTATIVE: {"circle representative", "representative", "rep link", "circle rep"},
    FACILITATOR: {"facilitator", "circle facilitator"},
    SECRETARY: {"secretary", "circle secretary"},
}


# ------------------------------------------------------------------ pure rules


def classify_role(name: str, can_govern: bool) -> str | None:
    """Which standard role type an older, untyped role most likely is (None = an ordinary role)."""
    n = re.sub(r"\s+", " ", name.strip().lower())
    for role_type, names in LEGACY_NAMES.items():
        if n in names:
            return role_type
    if n.startswith("circle lead"):
        return LEAD
    if n.startswith("circle representative"):
        return REPRESENTATIVE
    if can_govern and (n.endswith(" lead") or n.endswith(" leader")):
        return LEAD
    return None


def plan_circle_reconciliation(roles: list[dict[str, Any]], existing_types: set[str]) -> tuple[dict[str, Any], dict[Any, tuple[str, str]]]:
    """Decide for one circle which untyped roles become standard roles and which need a human decision.

    `roles` need id, name, can_govern, role_type, review_note and holders. Returns (assign, review):
    assign maps a role type to the role id that becomes it; review maps role ids to (type, note).
    A single candidate with at most one holder is assigned. Several candidates, or one with several
    holders, are left untouched and flagged. Roles an administrator already decided about are skipped.
    """
    candidates: dict[str, list[dict[str, Any]]] = {}
    for r in roles:
        if r["role_type"] != CUSTOM or r.get("review_note") == RESOLVED_NOTE:
            continue
        found = classify_role(r["name"], bool(r["can_govern"]))
        if found:
            candidates.setdefault(found, []).append(r)
    assign: dict[str, Any] = {}
    review: dict[Any, tuple[str, str]] = {}
    for role_type, found_roles in candidates.items():
        if role_type in existing_types:
            continue
        if len(found_roles) == 1 and found_roles[0]["holders"] <= 1:
            assign[role_type] = found_roles[0]["id"]
            continue
        reason = "several roles could be this standard role" if len(found_roles) > 1 else "the role has several holders"
        for r in found_roles:
            review[r["id"]] = (role_type, f"{role_type}: {reason}")
    return assign, review


def blocked_types(review_notes: list[str | None]) -> set[str]:
    """Types for which the automatic creation waits because an administrator still has to decide."""
    out: set[str] = set()
    for note in review_notes:
        if note and ":" in note:
            prefix = note.split(":", 1)[0]
            if prefix in STANDARD_TYPES:
                out.add(prefix)
    return out


def required_types(has_parent: bool) -> list[str]:
    """A top-level circle has nobody above it to send a representative to."""
    return [t for t in STANDARD_TYPES if t != REPRESENTATIVE or has_parent]


def term_end(start: date, months: int | None) -> date | None:
    """Last day of a term of `months` months starting on `start` (None = no limit)."""
    if not months:
        return None
    carry, month0 = divmod(start.month - 1 + months, 12)
    year, month = start.year + carry, month0 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return date(year, month, day) - timedelta(days=1)


def merge_members(direct: list[dict[str, Any]], derived: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Combine role holders of a circle with the representatives of its subcircles (one entry per person)."""
    out: dict[Any, dict[str, Any]] = {}
    for h in direct:
        m = out.setdefault(h["user_id"], {"user_id": h["user_id"], "name": h["name"], "avatar_color": h["avatar_color"], "access_level": h["access_level"], "roles": [], "derived": []})
        m["roles"].append({"id": h["role_id"], "name": h["role_name"], "role_type": h["role_type"]})
    for d in derived:
        m = out.setdefault(d["user_id"], {"user_id": d["user_id"], "name": d["name"], "avatar_color": d["avatar_color"], "access_level": d["access_level"], "roles": [], "derived": []})
        m["derived"].append({"via": "circle_representative", "circle_id": d["circle_id"], "circle_name": d["circle_name"], "role_id": d["role_id"]})
    return sorted(out.values(), key=lambda m: str(m["name"]).lower())


# ------------------------------------------------------------------ templates


def _items(value: Any) -> list[str]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return [str(v) for v in (value or [])]


async def ensure_templates(db, ctx: Ctx) -> None:
    """Create the organization's templates (with a first history entry) where they are missing."""
    for role_type in STANDARD_TYPES:
        d = DEFAULT_TEMPLATES[role_type]
        row = await q1(
            db,
            """INSERT INTO standard_role_templates (organization_id, role_type, display_name, purpose, accountabilities,
                                                     appointment_method, term_months, created_by, updated_by)
               VALUES (:o, :t, :n, :p, CAST(:a AS jsonb), :m, :tm, :u, :u)
               ON CONFLICT (organization_id, role_type) DO NOTHING RETURNING id""",
            o=ctx.org_id, t=role_type, n=d["display_name"], p=d["purpose"], a=jb(d["accountabilities"]),
            m=d["appointment_method"], tm=d["term_months"], u=ctx.user_id,
        )
        if row:
            await x(
                db,
                """INSERT INTO standard_role_template_history (organization_id, template_id, role_type, version, snapshot, changed_by)
                   VALUES (:o, :id, :t, 1, CAST(:s AS jsonb), :u)""",
                o=ctx.org_id, id=row["id"], t=role_type, u=ctx.user_id,
                s=jb({k: d[k] for k in ("display_name", "purpose", "accountabilities", "appointment_method", "term_months")}),
            )


async def load_templates(db, ctx: Ctx) -> dict[str, dict[str, Any]]:
    await ensure_templates(db, ctx)
    rows = await q(
        db,
        """SELECT id, role_type, display_name, purpose, accountabilities, appointment_method, term_months, version, updated_at
           FROM standard_role_templates WHERE organization_id = :o""",
        o=ctx.org_id,
    )
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        r["accountabilities"] = _items(r["accountabilities"])
        r["can_govern"] = DEFAULT_TEMPLATES[r["role_type"]]["can_govern"]
        out[r["role_type"]] = r
    return out


# ------------------------------------------------------------- creating roles


async def _create_standard_role(db, ctx: Ctx, circle_id: UUID, role_type: str, tpl: dict[str, Any], *, proposal_id: UUID | None, source: str) -> UUID:
    row = await q1(
        db,
        """INSERT INTO roles (organization_id, circle_id, name, purpose, allow_multiple, can_govern, role_type, template_key, created_by, updated_by)
           VALUES (:o, :c, :n, :p, FALSE, :g, :t, :k, :a, :a) RETURNING id""",
        o=ctx.org_id, c=circle_id, n=tpl["display_name"], p=tpl["purpose"], g=bool(tpl["can_govern"]), t=role_type, k=role_type.lower(), a=ctx.user_id,
    )
    rid: UUID = row["id"]  # type: ignore[index]
    await _replace_items(db, ctx, "accountabilities", tpl["accountabilities"], role_id=rid)
    snap = await role_snapshot(db, ctx.org_id, rid)
    await record_change(
        db, ctx, proposal_id=proposal_id, circle_id=circle_id, entity_type="role", entity_id=rid, op="create",
        before=None, after=snap, source=source, summary=f"Created standard role “{tpl['display_name']}”",
    )
    return rid


async def retire_role(db, ctx: Ctx, role_id: UUID, *, source: str, proposal_id: UUID | None = None, reason: str = "role_removed") -> None:
    """Remove a role together with its holders; used when a circle disappears or loses its representative."""
    before = await role_snapshot(db, ctx.org_id, role_id)
    if before is None:
        return
    await x(
        db,
        """UPDATE role_assignments SET deleted_at = NOW(), valid_to = CURRENT_DATE, ended_reason = :r, updated_at = NOW(), updated_by = :u
           WHERE role_id = :id AND deleted_at IS NULL""",
        id=role_id, r=reason, u=ctx.user_id,
    )
    await x(db, "UPDATE roles SET deleted_at = NOW(), updated_at = NOW(), updated_by = :u, lead_user_id = NULL WHERE id = :id", id=role_id, u=ctx.user_id)
    await record_change(
        db, ctx, proposal_id=proposal_id, circle_id=UUID(before["circle_id"]), entity_type="role", entity_id=role_id, op="delete",
        before=before, after=None, source=source, summary=f"Removed standard role “{before['name']}”",
    )


async def ensure_standard_roles(db, ctx: Ctx, circle_id: UUID, *, source: str = "direct", proposal_id: UUID | None = None) -> list[UUID]:
    """Make sure the circle has exactly the standard roles it needs. Returns the ids of created roles."""
    circle = await q1(db, "SELECT id, parent_id FROM circles WHERE id = :c AND organization_id = :o AND deleted_at IS NULL", c=circle_id, o=ctx.org_id)
    if circle is None:
        return []
    templates = await load_templates(db, ctx)
    rows = await q(
        db,
        "SELECT id, role_type, needs_review, review_note FROM roles WHERE circle_id = :c AND organization_id = :o AND deleted_at IS NULL",
        c=circle_id, o=ctx.org_id,
    )
    have = {r["role_type"]: r["id"] for r in rows if r["role_type"] != CUSTOM}
    waiting = blocked_types([r["review_note"] for r in rows if r["needs_review"]])
    created: list[UUID] = []
    for role_type in required_types(circle["parent_id"] is not None):
        if role_type in have or role_type in waiting:
            continue
        created.append(await _create_standard_role(db, ctx, circle_id, role_type, templates[role_type], proposal_id=proposal_id, source=source))
    if circle["parent_id"] is None and REPRESENTATIVE in have:
        await retire_role(db, ctx, have[REPRESENTATIVE], source=source, proposal_id=proposal_id)
    return created


# ----------------------------------------------------- existing organizations


async def reconcile_organization(db, ctx: Ctx) -> dict[str, int]:
    """Bring every circle of an organization in line: classify older roles, create what is missing. Idempotent."""
    stats = {"assigned": 0, "flagged": 0, "created": 0}
    await ensure_templates(db, ctx)
    circles = await q(db, "SELECT id FROM circles WHERE organization_id = :o AND deleted_at IS NULL ORDER BY created_at", o=ctx.org_id)
    for c in circles:
        roles = await q(
            db,
            """SELECT r.id, r.name, r.can_govern, r.role_type, r.needs_review, r.review_note,
                      (SELECT COUNT(*) FROM role_assignments ra WHERE ra.role_id = r.id AND ra.deleted_at IS NULL) AS holders
               FROM roles r WHERE r.circle_id = :c AND r.organization_id = :o AND r.deleted_at IS NULL""",
            c=c["id"], o=ctx.org_id,
        )
        typed = {r["role_type"] for r in roles if r["role_type"] != CUSTOM}
        assign, review = plan_circle_reconciliation(roles, typed)
        for role_type, role_id in assign.items():
            before = await role_snapshot(db, ctx.org_id, role_id)
            await x(
                db,
                """UPDATE roles SET role_type = :t, allow_multiple = FALSE, needs_review = FALSE, review_note = NULL,
                          template_key = COALESCE(template_key, :k), updated_at = NOW() WHERE id = :id""",
                t=role_type, k=role_type.lower(), id=role_id,
            )
            after = await role_snapshot(db, ctx.org_id, role_id)
            await record_change(
                db, ctx, proposal_id=None, circle_id=c["id"], entity_type="role", entity_id=role_id, op="update", before=before, after=after,
                source="seed", summary=f"Marked role “{after['name']}” as standard role ({role_type})",  # type: ignore[index]
            )
            stats["assigned"] += 1
        for role_id, (_role_type, note) in review.items():
            await x(db, "UPDATE roles SET needs_review = TRUE, review_note = :n WHERE id = :id", n=note[:400], id=role_id)
            stats["flagged"] += 1
        stats["created"] += len(await ensure_standard_roles(db, ctx, c["id"], source="seed"))
    return stats


async def reconcile_all() -> None:
    """Startup step after the migrations and the first-run data; safe to run on every start."""
    async with async_session() as db:
        await q1(db, "SELECT pg_advisory_xact_lock(:k)", k=RECONCILE_LOCK_KEY)
        orgs = await q(db, "SELECT id FROM organizations WHERE deleted_at IS NULL")
        for org in orgs:
            actor = await q1(
                db,
                """SELECT m.user_id, m.access_level, u.display_name, u.email FROM memberships m JOIN users u ON u.id = m.user_id
                   WHERE m.organization_id = :o AND m.active ORDER BY (m.access_level = 'org_admin') DESC, m.created_at LIMIT 1""",
                o=org["id"],
            )
            if actor is None:
                continue
            ctx = Ctx(user_id=actor["user_id"], org_id=org["id"], level="org_admin", name=actor["display_name"] or actor["email"], email=actor["email"])
            stats = await reconcile_organization(db, ctx)
            if any(stats.values()):
                logger.info("Standard roles reconciled for %s: %s", org["id"], stats)
        await expire_assignments(db)
        await db.commit()


# ------------------------------------------------------------------- holders


async def role_holder_ids(db, org_id: UUID, circle_id: UUID, role_type: str) -> list[UUID]:
    rows = await q(
        db,
        """SELECT ra.user_id FROM role_assignments ra JOIN roles r ON r.id = ra.role_id AND r.deleted_at IS NULL
           WHERE r.circle_id = :c AND r.role_type = :t AND ra.organization_id = :o AND ra.deleted_at IS NULL ORDER BY ra.created_at""",
        c=circle_id, t=role_type, o=org_id,
    )
    return [r["user_id"] for r in rows]


async def circle_members(db, org_id: UUID, circle_id: UUID) -> list[dict[str, Any]]:
    """Members of a circle: its role holders plus the representatives of its subcircles (derived, never stored)."""
    direct = await q(
        db,
        """SELECT ra.user_id, u.display_name AS name, m.avatar_color, m.access_level, r.id AS role_id, r.name AS role_name, r.role_type
           FROM role_assignments ra JOIN roles r ON r.id = ra.role_id AND r.deleted_at IS NULL
           JOIN users u ON u.id = ra.user_id JOIN memberships m ON m.user_id = ra.user_id AND m.organization_id = ra.organization_id AND m.active
           WHERE r.circle_id = :c AND ra.organization_id = :o AND ra.deleted_at IS NULL""",
        c=circle_id, o=org_id,
    )
    derived = await q(
        db,
        """SELECT ra.user_id, u.display_name AS name, m.avatar_color, m.access_level, r.id AS role_id, sc.id AS circle_id, sc.name AS circle_name
           FROM circles sc JOIN roles r ON r.circle_id = sc.id AND r.role_type = 'CIRCLE_REPRESENTATIVE' AND r.deleted_at IS NULL
           JOIN role_assignments ra ON ra.role_id = r.id AND ra.deleted_at IS NULL
           JOIN users u ON u.id = ra.user_id JOIN memberships m ON m.user_id = ra.user_id AND m.organization_id = ra.organization_id AND m.active
           WHERE sc.parent_id = :c AND sc.organization_id = :o AND sc.deleted_at IS NULL""",
        c=circle_id, o=org_id,
    )
    return merge_members(direct, derived)


async def voting_member_ids(db, org_id: UUID, circle_id: UUID) -> list[UUID]:
    """Everyone who takes part in the circle's decisions; observers have read access only."""
    return [m["user_id"] for m in await circle_members(db, org_id, circle_id) if m["access_level"] != "observer"]


async def derived_memberships(db, org_id: UUID, user_id: UUID) -> list[dict[str, Any]]:
    """Circles a person belongs to only because they represent a subcircle there."""
    return await q(
        db,
        """SELECT pc.id AS circle_id, pc.name AS circle_name, sc.id AS via_circle_id, sc.name AS via_circle_name, r.id AS role_id
           FROM role_assignments ra JOIN roles r ON r.id = ra.role_id AND r.deleted_at IS NULL AND r.role_type = 'CIRCLE_REPRESENTATIVE'
           JOIN circles sc ON sc.id = r.circle_id AND sc.deleted_at IS NULL JOIN circles pc ON pc.id = sc.parent_id AND pc.deleted_at IS NULL
           WHERE ra.user_id = :u AND ra.organization_id = :o AND ra.deleted_at IS NULL ORDER BY pc.name""",
        u=user_id, o=org_id,
    )


# --------------------------------------------------------------- permissions


async def _parent_of(db, org_id: UUID, circle_id: UUID) -> UUID | None:
    row = await q1(db, "SELECT parent_id FROM circles WHERE id = :c AND organization_id = :o", c=circle_id, o=org_id)
    return row["parent_id"] if row else None


async def can_appoint(db, ctx: Ctx, role: dict[str, Any]) -> bool:
    """Who may place a holder directly: administrators; the lead of the parent circle for a Circle Lead;
    the circle's own lead (or the parent's lead while the circle has none) for the other standard roles."""
    if ctx.level == "org_admin":
        return True
    if ctx.level == "observer":
        return False
    parent = await _parent_of(db, ctx.org_id, role["circle_id"])
    scope: list[UUID] = []
    if role["role_type"] == LEAD:
        if parent:
            scope.append(parent)
    else:
        scope.append(role["circle_id"])
        if parent and not await role_holder_ids(db, ctx.org_id, role["circle_id"], LEAD):
            scope.append(parent)
    for circle_id in scope:
        if ctx.user_id in await role_holder_ids(db, ctx.org_id, circle_id, LEAD):
            return True
    return False


async def can_moderate(db, ctx: Ctx, role: dict[str, Any]) -> bool:
    """Who runs an election: the circle's facilitator (for the facilitator's own election the circle lead),
    the lead while the circle has no facilitator, and administrators."""
    if ctx.level == "org_admin":
        return True
    if ctx.level == "observer":
        return False
    holders: list[UUID] = []
    if role["role_type"] != FACILITATOR:
        holders = await role_holder_ids(db, ctx.org_id, role["circle_id"], FACILITATOR)
    if not holders:
        holders = await role_holder_ids(db, ctx.org_id, role["circle_id"], LEAD)
    return ctx.user_id in holders


async def can_document(db, ctx: Ctx, role: dict[str, Any]) -> bool:
    """The moderation or the circle's secretary records an election result."""
    if await can_moderate(db, ctx, role):
        return True
    return ctx.level != "observer" and ctx.user_id in await role_holder_ids(db, ctx.org_id, role["circle_id"], SECRETARY)


async def is_voter(db, ctx: Ctx, circle_id: UUID) -> bool:
    return ctx.user_id in await voting_member_ids(db, ctx.org_id, circle_id)


def ensure_not_standard(role_type: str, message: str) -> None:
    if role_type != CUSTOM:
        raise err(409, STANDARD_ROLE_PROTECTED, message)


# ----------------------------------------------------------- placing holders


async def end_assignment(db, ctx: Ctx, assignment: dict[str, Any], reason: str) -> None:
    await x(
        db,
        """UPDATE role_assignments SET deleted_at = NOW(), valid_to = CURRENT_DATE, ended_reason = :r, updated_at = NOW(), updated_by = :u
           WHERE id = :id""",
        id=assignment["id"], r=reason, u=ctx.user_id,
    )
    await x(db, "UPDATE roles SET lead_user_id = NULL, updated_at = NOW() WHERE id = :r AND lead_user_id = :u", r=assignment["role_id"], u=assignment["user_id"])


async def place_holder(
    db, ctx: Ctx, role: dict[str, Any], user_id: UUID, *, assignment_type: str, decision_note: str,
    election_id: UUID | None = None, term_months: int | None = None, meeting_id: UUID | None = None,
) -> UUID:
    """Make `user_id` the single holder of a standard role. The previous holder's assignment is kept as history."""
    member = await q1(db, "SELECT access_level FROM memberships WHERE organization_id = :o AND user_id = :u AND active", o=ctx.org_id, u=user_id)
    if member is None:
        raise err(404, "PERSON_NOT_FOUND", "This person is not a member of the organization.", "user_id")
    if member["access_level"] == "observer":
        raise err(422, "OBSERVER_CANNOT_HOLD_ROLE", "Observers have read-only access and cannot hold a standard role.", "user_id")
    current = await q(db, "SELECT id, user_id, role_id FROM role_assignments WHERE role_id = :r AND deleted_at IS NULL", r=role["id"])
    if any(c["user_id"] == user_id for c in current):
        raise err(409, "ALREADY_ASSIGNED", "This person already holds the role.")
    for c in current:
        await end_assignment(db, ctx, c, "replaced")
    today = date.today()
    row = await q1(
        db,
        """INSERT INTO role_assignments (organization_id, role_id, user_id, valid_from, valid_to, assignment_type, election_id, decision_note,
                                         decided_by, created_by, updated_by)
           VALUES (:o, :r, :u, :vf, :vt, :at, :e, :n, :d, :d, :d) RETURNING id""",
        o=ctx.org_id, r=role["id"], u=user_id, vf=today, vt=term_end(today, term_months), at=assignment_type,
        e=election_id, n=decision_note[:2000] or None, d=ctx.user_id,
    )
    verb = "Elected" if assignment_type == "election" else "Appointed"
    await x(
        db,
        """INSERT INTO governance_decisions (organization_id, circle_id, meeting_id, title, outcome, rationale, decided_by)
           VALUES (:o, :c, :m, :t, 'recorded', :r, :u)""",
        o=ctx.org_id, c=role["circle_id"], m=meeting_id, t=f"{verb} holder of “{role['name']}”"[:200], r=decision_note[:4000], u=ctx.user_id,
    )
    await audit(db, ctx, f"role.{assignment_type}", "role", role["id"], f"{verb} {user_id} as {role['name']}", {"election_id": str(election_id) if election_id else None})
    await notify(db, ctx.org_id, [user_id], "governance", f"You now hold the role {role['name']}", decision_note[:300], f"/organization/roles/{role['id']}", exclude=ctx.user_id)
    await notify(db, ctx.org_id, [c["user_id"] for c in current], "governance", f"Your assignment to {role['name']} has ended", "", f"/organization/roles/{role['id']}", exclude=ctx.user_id)
    await after_holder_change(db, ctx, role)
    return row["id"]  # type: ignore[index]


async def after_holder_change(db, ctx: Ctx, role: dict[str, Any]) -> None:
    if role["role_type"] in (FACILITATOR, SECRETARY):
        await refresh_future_meetings(db, ctx.org_id, role["circle_id"])


async def expire_assignments(db) -> int:
    """End assignments whose term is over (the last day is inclusive). History is kept."""
    rows = await q(
        db,
        """UPDATE role_assignments SET deleted_at = NOW(), ended_reason = 'term_ended', updated_at = NOW()
           WHERE deleted_at IS NULL AND valid_to IS NOT NULL AND valid_to < CURRENT_DATE
           RETURNING id, organization_id, role_id, user_id""",
    )
    for r in rows:
        await x(db, "UPDATE roles SET lead_user_id = NULL WHERE id = :r AND lead_user_id = :u", r=r["role_id"], u=r["user_id"])
        role = await q1(db, "SELECT id, name, circle_id, role_type FROM roles WHERE id = :r", r=r["role_id"])
        if role is None:
            continue
        await notify(db, r["organization_id"], [r["user_id"]], "governance", f"Your term as {role['name']} has ended", "", f"/organization/roles/{role['id']}")
        if role["role_type"] in (FACILITATOR, SECRETARY):
            await refresh_future_meetings(db, r["organization_id"], role["circle_id"])
    return len(rows)


_last_expiry = 0.0
EXPIRY_INTERVAL_SECONDS = 300.0


async def expire_assignments_throttled(db) -> None:
    """Run the term check at most every few minutes per process (called while handling requests)."""
    global _last_expiry  # noqa: PLW0603 - process-wide throttle
    now = time.monotonic()
    if now - _last_expiry < EXPIRY_INTERVAL_SECONDS:
        return
    _last_expiry = now
    if await expire_assignments(db):
        await db.commit()


# ------------------------------------------------------------------ meetings


async def function_holders(db, org_id: UUID, circle_id: UUID) -> dict[str, UUID | None]:
    out: dict[str, UUID | None] = {}
    for role_type in (FACILITATOR, SECRETARY):
        ids = await role_holder_ids(db, org_id, circle_id, role_type)
        out[role_type] = ids[0] if ids else None
    return out


async def queue_calendar_event(db, org_id: UUID, meeting_id: UUID, event_type: str, payload: dict[str, Any]) -> None:
    await x(
        db,
        "INSERT INTO meeting_calendar_outbox (organization_id, meeting_id, event_type, payload) VALUES (:o, :m, :e, CAST(:p AS jsonb))",
        o=org_id, m=meeting_id, e=event_type, p=jb(payload),
    )


async def refresh_future_meetings(db, org_id: UUID, circle_id: UUID) -> int:
    """Future meetings follow a changed facilitator or secretary unless someone was set in as a substitute."""
    holders = await function_holders(db, org_id, circle_id)
    meetings = await q(
        db,
        """SELECT id, title, facilitator_id, secretary_id, facilitator_is_substitute, secretary_is_substitute FROM meetings
           WHERE circle_id = :c AND organization_id = :o AND deleted_at IS NULL AND status = 'scheduled' AND scheduled_at > NOW()""",
        c=circle_id, o=org_id,
    )
    changed = 0
    for m in meetings:
        updates: dict[str, Any] = {}
        if holders[FACILITATOR] and not m["facilitator_is_substitute"] and m["facilitator_id"] != holders[FACILITATOR]:
            updates["facilitator_id"] = holders[FACILITATOR]
        if holders[SECRETARY] and not m["secretary_is_substitute"] and m["secretary_id"] != holders[SECRETARY]:
            updates["secretary_id"] = holders[SECRETARY]
        if not updates:
            continue
        cols = ", ".join(f"{k} = :{k}" for k in updates)
        await x(db, f"UPDATE meetings SET {cols}, updated_at = NOW() WHERE id = :id", id=m["id"], **updates)  # noqa: S608 - fixed column names
        for uid in updates.values():
            await x(db, "INSERT INTO meeting_participants (organization_id, meeting_id, user_id) VALUES (:o, :m, :u) ON CONFLICT DO NOTHING", o=org_id, m=m["id"], u=uid)
        await queue_calendar_event(db, org_id, m["id"], "organizer_changed", {k: str(v) for k, v in updates.items()})
        await notify(db, org_id, list(updates.values()), "meeting", f"You are now responsible for: {m['title']}", "", f"/meetings/{m['id']}")
        changed += 1
    return changed


# ---------------------------------------------------------------- templates


async def apply_template_to_roles(db, ctx: Ctx, role_type: str) -> int:
    """Copy the template to roles of that type that were not customised; holders are never touched."""
    tpl = (await load_templates(db, ctx))[role_type]
    roles = await q(
        db,
        "SELECT id, circle_id FROM roles WHERE organization_id = :o AND role_type = :t AND NOT template_customized AND deleted_at IS NULL",
        o=ctx.org_id, t=role_type,
    )
    changed = 0
    for r in roles:
        before = await role_snapshot(db, ctx.org_id, r["id"])
        await x(db, "UPDATE roles SET name = :n, purpose = :p, updated_at = NOW(), updated_by = :u WHERE id = :id", n=tpl["display_name"], p=tpl["purpose"], u=ctx.user_id, id=r["id"])
        await _replace_items(db, ctx, "accountabilities", tpl["accountabilities"], role_id=r["id"])
        after = await role_snapshot(db, ctx.org_id, r["id"])
        if before == after:
            continue
        await record_change(
            db, ctx, proposal_id=None, circle_id=r["circle_id"], entity_type="role", entity_id=r["id"], op="update", before=before, after=after,
            source="direct", summary=f"Applied the standard role template to “{tpl['display_name']}”",
        )
        changed += 1
    return changed
