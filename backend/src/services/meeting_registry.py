"""Central entity registry for meetings.

Every entity type a meeting may reference (KPI, project, task, ...) is described here once: how to search it,
how to summarise it, whether the caller may see it, and how to freeze it as a snapshot. Meetings never copy
business data; they reference it and, when asked, store a time-stamped snapshot of what the caller could see.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from uuid import UUID

from services.commercial_db import money_hidden
from services.ctx import Ctx
from services.dbx import jb, q, q1

ENTITY_TYPES = (
    "metric", "project", "task", "tension", "role", "circle", "objective", "risk",
    "opportunity", "proposal", "election", "document", "finance", "decision",
)
SEARCH_LIMIT = 8

Card = dict[str, Any]


def like_pattern(text: str) -> str:
    """ILIKE pattern for a user's search text; wildcards typed by the user are taken literally."""
    escaped = text.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def ratio(direction: str, target: Any, current: Any) -> float:
    """Progress of a KPI between 0 and 1 (same rule as the goals page)."""
    t, c = float(target or 0), float(current or 0)
    if direction == "down":
        if c <= 0:
            return 1.0
        return max(0.0, min(1.0, t / c)) if t > 0 else 0.0
    return max(0.0, min(1.0, c / t)) if t > 0 else 0.0


def card(entity_type: str, entity_id: Any, title: str, *, subtitle: str = "", status: str = "", url: str = "", summary: dict[str, Any] | None = None, actions: list[str] | None = None) -> Card:
    return {
        "entity_type": entity_type, "entity_id": str(entity_id), "title": title, "subtitle": subtitle, "status": status,
        "url": url, "summary": summary or {}, "actions": actions or [],
    }


def redact_card(c: Card, *, money: bool) -> Card:
    """What a viewer may see of a stored card: monetary values vanish for viewers without money access."""
    if money:
        return c
    out = {**c, "summary": {**c.get("summary", {})}}
    for key in ("value_amount", "weighted_value", "budget_total", "costs_to_date", "revenue_expected"):
        if key in out["summary"]:
            out["summary"][key] = None
    return out


# ------------------------------------------------------------------ visibility


async def can_view_finance(db, ctx: Ctx, project_id: UUID) -> bool:
    if ctx.level == "org_admin":
        return True
    row = await q1(
        db,
        """SELECT 1 AS ok FROM projects p WHERE p.id = :p AND p.organization_id = :o AND p.deleted_at IS NULL
             AND (p.manager_id = :u OR EXISTS (SELECT 1 FROM project_finance_viewers v WHERE v.project_id = p.id AND v.user_id = :u))""",
        p=project_id, o=ctx.org_id, u=ctx.user_id,
    )
    return row is not None


def document_visible(ctx: Ctx, doc: dict[str, Any], listed: bool) -> bool:
    """Internal documents: everyone; restricted and confidential: administrators, the author and listed people."""
    if ctx.level == "org_admin" or doc.get("created_by") == ctx.user_id or listed:
        return True
    return doc.get("confidentiality") == "internal"


# --------------------------------------------------------------------- search

# type -> (SQL returning id, title, subtitle, status for the pattern :p; circle column or None)
_SEARCH: dict[str, tuple[str, str | None]] = {
    "metric": ("SELECT m.id, m.name AS title, c.name AS subtitle, m.period AS status FROM metrics m JOIN circles c ON c.id = m.circle_id WHERE m.organization_id = :o AND m.deleted_at IS NULL AND m.name ILIKE :p ESCAPE '\\'", "m.circle_id"),
    "project": ("SELECT p.id, p.name AS title, COALESCE(p.project_no, '') AS subtitle, p.status FROM projects p WHERE p.organization_id = :o AND p.deleted_at IS NULL AND p.name ILIKE :p ESCAPE '\\'", "p.circle_id"),
    "task": ("SELECT t.id, t.title, COALESCE(u.display_name, '') AS subtitle, t.status FROM tasks t LEFT JOIN users u ON u.id = t.assignee_id WHERE t.organization_id = :o AND t.deleted_at IS NULL AND t.title ILIKE :p ESCAPE '\\'", "t.circle_id"),
    "tension": ("SELECT t.id, t.title, COALESCE(c.name, '') AS subtitle, t.status FROM tensions t LEFT JOIN circles c ON c.id = t.circle_id WHERE t.organization_id = :o AND t.deleted_at IS NULL AND t.title ILIKE :p ESCAPE '\\'", "t.circle_id"),
    "role": ("SELECT r.id, r.name AS title, c.name AS subtitle, r.role_type AS status FROM roles r JOIN circles c ON c.id = r.circle_id WHERE r.organization_id = :o AND r.deleted_at IS NULL AND r.name ILIKE :p ESCAPE '\\'", "r.circle_id"),
    "circle": ("SELECT c.id, c.name AS title, COALESCE(c.purpose, '') AS subtitle, '' AS status FROM circles c WHERE c.organization_id = :o AND c.deleted_at IS NULL AND c.name ILIKE :p ESCAPE '\\'", "c.id"),
    "objective": ("SELECT o.id, o.title, c.name AS subtitle, o.period AS status FROM objectives o JOIN circles c ON c.id = o.circle_id WHERE o.organization_id = :o AND o.deleted_at IS NULL AND o.title ILIKE :p ESCAPE '\\'", "o.circle_id"),
    "risk": ("SELECT r.id, r.title, COALESCE(c.name, '') AS subtitle, r.status FROM risks r LEFT JOIN circles c ON c.id = r.circle_id WHERE r.organization_id = :o AND r.deleted_at IS NULL AND r.title ILIKE :p ESCAPE '\\'", "r.circle_id"),
    "opportunity": ("SELECT o.id, o.title, o.number AS subtitle, o.stage AS status FROM opportunities o WHERE o.organization_id = :o AND o.deleted_at IS NULL AND (o.title ILIKE :p ESCAPE '\\' OR o.number ILIKE :p ESCAPE '\\')", "o.circle_id"),
    "proposal": ("SELECT g.id, g.title, c.name AS subtitle, g.status FROM governance_proposals g JOIN circles c ON c.id = g.circle_id WHERE g.organization_id = :o AND g.deleted_at IS NULL AND g.title ILIKE :p ESCAPE '\\'", "g.circle_id"),
    "election": ("SELECT e.id, r.name AS title, c.name AS subtitle, e.status FROM role_elections e JOIN roles r ON r.id = e.role_id JOIN circles c ON c.id = e.circle_id WHERE e.organization_id = :o AND r.name ILIKE :p ESCAPE '\\'", "e.circle_id"),
    "decision": ("SELECT d.id, d.title, COALESCE(c.name, '') AS subtitle, d.outcome AS status FROM governance_decisions d LEFT JOIN circles c ON c.id = d.circle_id WHERE d.organization_id = :o AND d.title ILIKE :p ESCAPE '\\'", "d.circle_id"),
}


async def _search_documents(db, ctx: Ctx, pattern: str) -> list[dict[str, Any]]:
    return await q(
        db,
        """SELECT d.id, d.name AS title, d.entity_type AS subtitle, d.confidentiality AS status FROM documents d
           WHERE d.organization_id = :o AND d.deleted_at IS NULL AND d.name ILIKE :p ESCAPE '\\'
             AND (d.confidentiality = 'internal' OR CAST(:adm AS boolean) OR d.created_by = :u
                  OR EXISTS (SELECT 1 FROM document_access a WHERE a.document_id = d.id AND a.user_id = :u))
           ORDER BY d.name LIMIT :lim""",
        o=ctx.org_id, p=pattern, adm=ctx.level == "org_admin", u=ctx.user_id, lim=SEARCH_LIMIT,
    )


async def _search_finance(db, ctx: Ctx, pattern: str) -> list[dict[str, Any]]:
    return await q(
        db,
        """SELECT p.id, p.name AS title, 'finance' AS subtitle, p.status FROM projects p
           WHERE p.organization_id = :o AND p.deleted_at IS NULL AND p.name ILIKE :p ESCAPE '\\'
             AND (CAST(:adm AS boolean) OR p.manager_id = :u OR EXISTS (SELECT 1 FROM project_finance_viewers v WHERE v.project_id = p.id AND v.user_id = :u))
           ORDER BY p.name LIMIT :lim""",
        o=ctx.org_id, p=pattern, adm=ctx.level == "org_admin", u=ctx.user_id, lim=SEARCH_LIMIT,
    )


async def search(db, ctx: Ctx, text: str, types: list[str] | None = None, circle_id: UUID | None = None) -> list[dict[str, Any]]:
    """Search across the requested entity types; only entities the caller may see are returned."""
    wanted = [t for t in (types or ENTITY_TYPES) if t in ENTITY_TYPES]
    pattern = like_pattern(text)
    out: list[dict[str, Any]] = []
    for et in wanted:
        if et == "document":
            rows = await _search_documents(db, ctx, pattern)
        elif et == "finance":
            rows = await _search_finance(db, ctx, pattern)
        else:
            base, circle_col = _SEARCH[et]
            sql = base + (f" AND {circle_col} = :c" if circle_id and circle_col else "") + " ORDER BY 2 LIMIT :lim"  # noqa: S608 - constants only
            params: dict[str, Any] = {"o": ctx.org_id, "p": pattern, "lim": SEARCH_LIMIT}
            if circle_id and circle_col:
                params["c"] = circle_id
            rows = await q(db, sql, **params)
        out += [{"entity_type": et, "entity_id": str(r["id"]), "title": r["title"], "subtitle": r["subtitle"] or "", "status": r["status"] or ""} for r in rows]
    return out


# ---------------------------------------------------------------------- cards


async def _metric(db, ctx: Ctx, i: UUID) -> Card | None:
    m = await q1(db, "SELECT m.*, c.name AS circle_name FROM metrics m JOIN circles c ON c.id = m.circle_id WHERE m.id = :i AND m.organization_id = :o AND m.deleted_at IS NULL", i=i, o=ctx.org_id)
    if m is None:
        return None
    readings = await q(db, "SELECT value, recorded_at FROM metric_readings WHERE metric_id = :i ORDER BY recorded_at DESC LIMIT 12", i=i)
    series = [{"value": r["value"], "recorded_at": r["recorded_at"]} for r in reversed(readings)]
    prev = series[-2]["value"] if len(series) > 1 else None
    trend = None if prev is None else float(m["current_value"]) - float(prev)
    summary = {
        "unit": m["unit"], "direction": m["direction"], "period": m["period"], "target_value": m["target_value"], "current_value": m["current_value"],
        "deviation": float(m["current_value"]) - float(m["target_value"]), "trend": trend, "progress": ratio(m["direction"], m["target_value"], m["current_value"]),
        "series": series, "circle": m["circle_name"],
    }
    return card("metric", i, m["name"], subtitle=m["circle_name"], status=m["period"], url=f"/goals?circle={m['circle_id']}", summary=summary, actions=["update_value", "create_task"])


async def _project(db, ctx: Ctx, i: UUID) -> Card | None:
    p = await q1(
        db,
        """SELECT p.*, c.name AS circle_name, u.display_name AS manager_name,
                  (SELECT COUNT(*) FROM project_milestones ms WHERE ms.project_id = p.id AND NOT ms.done) AS open_milestones,
                  (SELECT COUNT(*) FROM project_milestones ms WHERE ms.project_id = p.id AND NOT ms.done AND ms.due_date < CURRENT_DATE) AS overdue_milestones,
                  (SELECT COUNT(*) FROM tasks t WHERE t.project_id = p.id AND t.deleted_at IS NULL AND t.status <> 'done') AS open_tasks,
                  (SELECT COUNT(*) FROM risks r WHERE r.project_id = p.id AND r.deleted_at IS NULL AND r.status IN ('open','mitigating')) AS open_risks
           FROM projects p JOIN circles c ON c.id = p.circle_id LEFT JOIN users u ON u.id = p.manager_id
           WHERE p.id = :i AND p.organization_id = :o AND p.deleted_at IS NULL""",
        i=i, o=ctx.org_id,
    )
    if p is None:
        return None
    milestones = await q(db, "SELECT title, due_date, done FROM project_milestones WHERE project_id = :i ORDER BY due_date NULLS LAST LIMIT 8", i=i)
    summary = {
        "phase": p["phase"], "priority": p["priority"], "due_date": p["due_date"], "manager": p["manager_name"], "circle": p["circle_name"],
        "open_milestones": p["open_milestones"], "overdue_milestones": p["overdue_milestones"], "open_tasks": p["open_tasks"], "open_risks": p["open_risks"],
        "milestones": milestones,
    }
    return card("project", i, p["name"], subtitle=p["circle_name"], status=p["status"], url=f"/projects/{i}", summary=summary, actions=["create_task", "create_risk", "update_status"])


async def _task(db, ctx: Ctx, i: UUID) -> Card | None:
    t = await q1(
        db,
        """SELECT t.*, u.display_name AS assignee_name, p.name AS project_name FROM tasks t LEFT JOIN users u ON u.id = t.assignee_id
           LEFT JOIN projects p ON p.id = t.project_id WHERE t.id = :i AND t.organization_id = :o AND t.deleted_at IS NULL""",
        i=i, o=ctx.org_id,
    )
    if t is None:
        return None
    summary = {"assignee": t["assignee_name"], "due_date": t["due_date"], "priority": t["priority"], "project": t["project_name"], "description": t["description"]}
    return card("task", i, t["title"], subtitle=t["assignee_name"] or "", status=t["status"], url="/work", summary=summary, actions=["mark_done"])


async def _tension(db, ctx: Ctx, i: UUID) -> Card | None:
    t = await q1(
        db,
        """SELECT t.*, u.display_name AS creator_name, c.name AS circle_name FROM tensions t JOIN users u ON u.id = t.creator_id
           LEFT JOIN circles c ON c.id = t.circle_id WHERE t.id = :i AND t.organization_id = :o AND t.deleted_at IS NULL""",
        i=i, o=ctx.org_id,
    )
    if t is None:
        return None
    summary = {"description": t["description"], "priority": t["priority"], "creator": t["creator_name"], "circle": t["circle_name"], "resolution_note": t["resolution_note"]}
    return card("tension", i, t["title"], subtitle=t["circle_name"] or "", status=t["status"], url="/work", summary=summary, actions=["convert"])


async def _role(db, ctx: Ctx, i: UUID) -> Card | None:
    r = await q1(db, "SELECT r.*, c.name AS circle_name FROM roles r JOIN circles c ON c.id = r.circle_id WHERE r.id = :i AND r.organization_id = :o AND r.deleted_at IS NULL", i=i, o=ctx.org_id)
    if r is None:
        return None
    holders = await q(db, "SELECT u.display_name AS name FROM role_assignments ra JOIN users u ON u.id = ra.user_id WHERE ra.role_id = :i AND ra.deleted_at IS NULL ORDER BY u.display_name", i=i)
    summary = {"purpose": r["purpose"], "role_type": r["role_type"], "circle": r["circle_name"], "holders": [h["name"] for h in holders]}
    return card("role", i, r["name"], subtitle=r["circle_name"], status=r["role_type"], url=f"/organization/roles/{i}", summary=summary)


async def _circle(db, ctx: Ctx, i: UUID) -> Card | None:
    c = await q1(
        db,
        """SELECT c.*, p.name AS parent_name,
                  (SELECT COUNT(*) FROM roles r WHERE r.circle_id = c.id AND r.deleted_at IS NULL) AS role_count,
                  (SELECT COUNT(*) FROM tensions t WHERE t.circle_id = c.id AND t.deleted_at IS NULL AND t.status IN ('open','processing')) AS open_tensions
           FROM circles c LEFT JOIN circles p ON p.id = c.parent_id WHERE c.id = :i AND c.organization_id = :o AND c.deleted_at IS NULL""",
        i=i, o=ctx.org_id,
    )
    if c is None:
        return None
    summary = {"purpose": c["purpose"], "parent": c["parent_name"], "role_count": c["role_count"], "open_tensions": c["open_tensions"]}
    return card("circle", i, c["name"], subtitle=c["parent_name"] or "", url=f"/organization/circles/{i}", summary=summary)


async def _objective(db, ctx: Ctx, i: UUID) -> Card | None:
    o = await q1(db, "SELECT o.*, c.name AS circle_name FROM objectives o JOIN circles c ON c.id = o.circle_id WHERE o.id = :i AND o.organization_id = :o AND o.deleted_at IS NULL", i=i, o=ctx.org_id)
    if o is None:
        return None
    krs = await q(db, "SELECT title, unit, start_value, target_value, current_value FROM key_results WHERE objective_id = :i AND deleted_at IS NULL ORDER BY created_at", i=i)
    results = []
    for k in krs:
        span = float(k["target_value"] - k["start_value"])
        done = 1.0 if span == 0 and k["current_value"] >= k["target_value"] else (0.0 if span == 0 else max(0.0, min(1.0, float(k["current_value"] - k["start_value"]) / span)))
        results.append({**k, "progress": done})
    progress = sum(k["progress"] for k in results) / len(results) if results else 0.0
    summary = {"period": o["period"], "circle": o["circle_name"], "description": o["description"], "key_results": results, "progress": progress}
    return card("objective", i, o["title"], subtitle=o["circle_name"], status=o["period"], url=f"/goals?circle={o['circle_id']}", summary=summary)


async def _risk(db, ctx: Ctx, i: UUID) -> Card | None:
    r = await q1(
        db,
        """SELECT r.*, u.display_name AS owner_name, p.name AS project_name FROM risks r LEFT JOIN users u ON u.id = r.owner_id
           LEFT JOIN projects p ON p.id = r.project_id WHERE r.id = :i AND r.organization_id = :o AND r.deleted_at IS NULL""",
        i=i, o=ctx.org_id,
    )
    if r is None:
        return None
    summary = {"probability": r["probability"], "impact": r["impact"], "owner": r["owner_name"], "project": r["project_name"], "description": r["description"]}
    return card("risk", i, r["title"], subtitle=r["project_name"] or "", status=r["status"], summary=summary, actions=["update_status"])


async def _opportunity(db, ctx: Ctx, i: UUID) -> Card | None:
    o = await q1(
        db,
        """SELECT o.*, c.name AS customer_name, u.display_name AS owner_name FROM opportunities o JOIN crm_organizations c ON c.id = o.crm_org_id
           LEFT JOIN users u ON u.id = o.owner_user_id WHERE o.id = :i AND o.organization_id = :o AND o.deleted_at IS NULL""",
        i=i, o=ctx.org_id,
    )
    if o is None:
        return None
    hidden = money_hidden(ctx)
    amount = None if hidden else o["value_amount"]
    prob = o["probability"]
    weighted = None if hidden or amount is None or prob is None else float(amount) * prob / 100
    summary = {
        "customer": o["customer_name"], "owner": o["owner_name"], "expected_close": o["expected_close"], "probability": prob, "risk": o["risk"],
        "value_amount": amount, "weighted_value": weighted, "currency": o["currency"], "next_action": o["next_action"], "next_action_due": o["next_action_due"],
    }
    return card("opportunity", i, o["title"], subtitle=o["number"], status=o["stage"], url=f"/sales/opportunities/{i}", summary=summary)


async def _proposal(db, ctx: Ctx, i: UUID) -> Card | None:
    g = await q1(
        db,
        """SELECT g.*, c.name AS circle_name, u.display_name AS initiator_name FROM governance_proposals g JOIN circles c ON c.id = g.circle_id
           JOIN users u ON u.id = g.initiator_id WHERE g.id = :i AND g.organization_id = :o AND g.deleted_at IS NULL""",
        i=i, o=ctx.org_id,
    )
    if g is None:
        return None
    summary = {"proposal_type": g["proposal_type"], "workflow": g["workflow"], "initiator": g["initiator_name"], "circle": g["circle_name"], "reason": g["reason"], "description": g["description"]}
    return card("proposal", i, g["title"], subtitle=g["circle_name"], status=g["status"], url=f"/governance/proposals/{i}", summary=summary)


async def _election(db, ctx: Ctx, i: UUID) -> Card | None:
    e = await q1(
        db,
        """SELECT e.*, r.name AS role_name, c.name AS circle_name, u.display_name AS proposed_name FROM role_elections e JOIN roles r ON r.id = e.role_id
           JOIN circles c ON c.id = e.circle_id LEFT JOIN users u ON u.id = e.proposed_user_id WHERE e.id = :i AND e.organization_id = :o""",
        i=i, o=ctx.org_id,
    )
    if e is None:
        return None
    summary = {"role": e["role_name"], "circle": e["circle_name"], "proposed": e["proposed_name"], "term_months": e["term_months"]}
    return card("election", i, e["role_name"], subtitle=e["circle_name"], status=e["status"], url=f"/organization/elections/{i}", summary=summary)


async def _decision(db, ctx: Ctx, i: UUID) -> Card | None:
    d = await q1(db, "SELECT d.*, c.name AS circle_name FROM governance_decisions d LEFT JOIN circles c ON c.id = d.circle_id WHERE d.id = :i AND d.organization_id = :o", i=i, o=ctx.org_id)
    if d is None:
        return None
    summary = {"rationale": d["rationale"], "circle": d["circle_name"], "decided_at": d["created_at"]}
    return card("decision", i, d["title"], subtitle=d["circle_name"] or "", status=d["outcome"], summary=summary)


async def _document(db, ctx: Ctx, i: UUID) -> Card | None:
    d = await q1(db, "SELECT * FROM documents WHERE id = :i AND organization_id = :o AND deleted_at IS NULL", i=i, o=ctx.org_id)
    if d is None:
        return None
    listed = await q1(db, "SELECT 1 AS ok FROM document_access WHERE document_id = :d AND user_id = :u", d=i, u=ctx.user_id)
    if not document_visible(ctx, d, listed is not None):
        return None
    summary = {"category": d["category"], "confidentiality": d["confidentiality"], "belongs_to": d["entity_type"], "description": d["description"], "link": d["url"] if d["storage_kind"] != "file" else None}
    return card("document", i, d["name"], subtitle=d["category"], status=d["confidentiality"], summary=summary)


async def _finance(db, ctx: Ctx, i: UUID) -> Card | None:
    """Project finances (the id is the project id); visible only to administrators, the project manager and listed viewers."""
    if not await can_view_finance(db, ctx, i):
        return None
    f = await q1(
        db,
        """SELECT p.name, f.budget_total, f.costs_to_date, f.revenue_expected, f.currency, f.next_report_due
           FROM projects p LEFT JOIN project_finance f ON f.project_id = p.id WHERE p.id = :i AND p.organization_id = :o""",
        i=i, o=ctx.org_id,
    )
    if f is None:
        return None
    summary = {k: f[k] for k in ("budget_total", "costs_to_date", "revenue_expected", "currency", "next_report_due")}
    return card("finance", i, f["name"], subtitle="finance", url=f"/projects/{i}", summary=summary)


LOADERS: dict[str, Callable[[Any, Ctx, UUID], Awaitable[Card | None]]] = {
    "metric": _metric, "project": _project, "task": _task, "tension": _tension, "role": _role, "circle": _circle, "objective": _objective,
    "risk": _risk, "opportunity": _opportunity, "proposal": _proposal, "election": _election, "document": _document, "finance": _finance, "decision": _decision,
}


async def load(db, ctx: Ctx, entity_type: str, entity_id: UUID) -> Card | None:
    """The live card of an entity, or None when it does not exist or the caller may not see it."""
    loader = LOADERS.get(entity_type)
    return await loader(db, ctx, entity_id) if loader else None


async def snapshot(db, ctx: Ctx, entity_type: str, entity_id: UUID) -> dict[str, Any] | None:
    """A JSON-ready, time-stamped copy of what the caller sees right now."""
    c = await load(db, ctx, entity_type, entity_id)
    if c is None:
        return None
    return {"card": c, "taken_at": datetime.now(timezone.utc).isoformat(), "taken_by": str(ctx.user_id)}


def snapshot_json(snap: dict[str, Any]) -> str:
    return jb(snap)


async def can_view_stored(db, ctx: Ctx, entity_type: str, entity_id: UUID) -> bool:
    """A stored snapshot of a protected type is only shown to people who could see the live entity."""
    if entity_type not in ("finance", "document"):
        return True
    return await load(db, ctx, entity_type, entity_id) is not None


# ----------------------------------------------------------- dynamic queries

QUERY_NAMES = ("active_projects", "critical_projects", "overdue_milestones", "open_actions", "open_tensions", "critical_metrics", "open_risks", "upcoming_opportunities")


async def run_query(db, ctx: Ctx, name: str, circle_id: UUID | None = None, project_id: UUID | None = None) -> list[dict[str, Any]]:
    """Named queries that fill agenda items ("all active projects of this circle", "overdue milestones", ...)."""
    c = circle_id
    params: dict[str, Any] = {"o": ctx.org_id, "c": c, "pr": project_id}
    if name == "active_projects":
        rows = await q(db, "SELECT id, name AS title, status, due_date::text AS subtitle FROM projects WHERE organization_id = :o AND deleted_at IS NULL AND status IN ('planned','active','on_hold') AND (CAST(:c AS uuid) IS NULL OR circle_id = :c) ORDER BY name LIMIT 50", **params)
        et = "project"
    elif name == "critical_projects":
        rows = await q(
            db,
            """SELECT p.id, p.name AS title, p.status, COALESCE(p.due_date::text, '') AS subtitle FROM projects p
               WHERE p.organization_id = :o AND p.deleted_at IS NULL AND p.status IN ('planned','active','on_hold') AND (CAST(:c AS uuid) IS NULL OR p.circle_id = :c)
                 AND (p.status = 'on_hold' OR p.due_date < CURRENT_DATE
                      OR EXISTS (SELECT 1 FROM project_milestones m WHERE m.project_id = p.id AND NOT m.done AND m.due_date < CURRENT_DATE)
                      OR EXISTS (SELECT 1 FROM risks r WHERE r.project_id = p.id AND r.deleted_at IS NULL AND r.status IN ('open','mitigating') AND r.impact = 'high'))
               ORDER BY p.name LIMIT 50""",
            **params,
        )
        et = "project"
    elif name == "overdue_milestones":
        rows = await q(
            db,
            """SELECT p.id, p.name AS title, 'overdue' AS status, m.title || ' (' || m.due_date::text || ')' AS subtitle FROM project_milestones m JOIN projects p ON p.id = m.project_id
               WHERE p.organization_id = :o AND p.deleted_at IS NULL AND NOT m.done AND m.due_date < CURRENT_DATE AND (CAST(:c AS uuid) IS NULL OR p.circle_id = :c)
               ORDER BY m.due_date LIMIT 50""",
            **params,
        )
        et = "project"
    elif name == "open_actions":
        rows = await q(
            db,
            """SELECT t.id, t.title, t.status, COALESCE(u.display_name, '') AS subtitle FROM tasks t LEFT JOIN users u ON u.id = t.assignee_id LEFT JOIN projects p ON p.id = t.project_id
               WHERE t.organization_id = :o AND t.deleted_at IS NULL AND t.status <> 'done' AND t.meeting_id IS NOT NULL
                 AND (CAST(:c AS uuid) IS NULL OR COALESCE(t.circle_id, p.circle_id) = :c) ORDER BY t.due_date NULLS LAST LIMIT 50""",
            **params,
        )
        et = "task"
    elif name == "open_tensions":
        rows = await q(db, "SELECT id, title, status, priority AS subtitle FROM tensions WHERE organization_id = :o AND deleted_at IS NULL AND status IN ('open','processing') AND (CAST(:c AS uuid) IS NULL OR circle_id = :c) ORDER BY created_at LIMIT 50", **params)
        et = "tension"
    elif name == "critical_metrics":
        rows = await q(
            db,
            """SELECT id, name AS title, period AS status, current_value::text || ' / ' || target_value::text AS subtitle FROM metrics
               WHERE organization_id = :o AND deleted_at IS NULL AND target_value > 0 AND (CAST(:c AS uuid) IS NULL OR circle_id = :c)
                 AND ((direction = 'up' AND current_value < target_value * 0.7) OR (direction = 'down' AND current_value > target_value * 1.3)) ORDER BY name LIMIT 50""",
            **params,
        )
        et = "metric"
    elif name == "open_risks":
        rows = await q(db, "SELECT id, title, status, impact AS subtitle FROM risks WHERE organization_id = :o AND deleted_at IS NULL AND status IN ('open','mitigating') AND (CAST(:c AS uuid) IS NULL OR circle_id = :c) AND (CAST(:pr AS uuid) IS NULL OR project_id = :pr) ORDER BY created_at LIMIT 50", **params)
        et = "risk"
    elif name == "upcoming_opportunities":
        rows = await q(
            db,
            """SELECT id, title, stage AS status, COALESCE(expected_close::text, '') AS subtitle FROM opportunities
               WHERE organization_id = :o AND deleted_at IS NULL AND stage NOT IN ('won','lost') AND expected_close BETWEEN CURRENT_DATE AND CURRENT_DATE + 120
                 AND (CAST(:c AS uuid) IS NULL OR circle_id = :c) ORDER BY expected_close LIMIT 50""",
            **params,
        )
        et = "opportunity"
    else:
        return []
    return [{"entity_type": et, "entity_id": str(r["id"]), "title": r["title"], "subtitle": r["subtitle"] or "", "status": r["status"] or ""} for r in rows]
