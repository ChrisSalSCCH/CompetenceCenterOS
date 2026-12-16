"""Rules of the governance meeting: how meeting phases map to proposal stages and how a change is compared before/after."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from services.ctx import Ctx
from services.governance import WORKFLOW_STAGES, circle_snapshot, role_snapshot

# Order of the structured process; a meeting phase moves the proposal to the matching stage of ITS workflow.
STAGE_ORDER = ["submitted", "clarifying", "reactions", "objections", "integration"]
PHASE_STAGE = {"presentation": "submitted", "clarifying": "clarifying", "reactions": "reactions", "amendment": "reactions", "objections": "objections", "integration": "integration"}

CIRCLE_FIELDS = ("name", "purpose", "description", "governance_mode", "accountabilities", "domains", "policies")
ROLE_FIELDS = ("name", "purpose", "description", "accountabilities", "domains", "policies", "authorities")
LIST_FIELDS = ("accountabilities", "domains", "policies", "authorities")


def target_status(workflow: str, phase_key: str) -> str | None:
    """The proposal stage a meeting phase corresponds to in this workflow (nearest earlier stage when the workflow has fewer stages)."""
    stage = PHASE_STAGE.get(phase_key)
    stages = WORKFLOW_STAGES.get(workflow, [])
    if stage is None or not stages:
        return None
    if stage in stages:
        return stage
    index = STAGE_ORDER.index(stage)
    earlier = [s for s in stages if STAGE_ORDER.index(s) <= index]
    return earlier[-1] if earlier else stages[0]


def item_text(item: Any) -> str:
    """Display text of an accountability, domain, policy or authority entry."""
    if isinstance(item, str):
        return item.strip()
    text = str(item.get("text", "")).strip()
    level = item.get("level")
    return f"{text} ({level})" if level and text else text


def diff_fields(before: dict[str, Any] | None, after: dict[str, Any] | None, fields: tuple[str, ...]) -> list[dict[str, Any]]:
    """Per field: before, after, whether it changed and, for lists, which entries were added or removed."""
    out: list[dict[str, Any]] = []
    for key in fields:
        b = (before or {}).get(key)
        a = (after or {}).get(key)
        if key in LIST_FIELDS:
            bl = [item_text(i) for i in (b or []) if item_text(i)]
            al = [item_text(i) for i in (a or []) if item_text(i)]
            out.append({"key": key, "before": bl, "after": al, "changed": bl != al, "added": [i for i in al if i not in bl], "removed": [i for i in bl if i not in al]})
        else:
            out.append({"key": key, "before": b, "after": a, "changed": (b or None) != (a or None), "added": [], "removed": []})
    return out


def merged_after(op: str, before: dict[str, Any] | None, data: dict[str, Any]) -> dict[str, Any] | None:
    """The entity after an operation: deleted -> None, created -> the data, updated -> before overlaid with the data."""
    if op.startswith("delete"):
        return None
    if op.startswith("create") or before is None:
        return dict(data)
    return {**before, **data}


async def build_comparison(db, ctx: Ctx, changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Before/after view of every operation of a proposal, for the meeting screen."""
    out: list[dict[str, Any]] = []
    for ch in changes:
        op = str(ch.get("op", ""))
        data = ch.get("data") or {}
        entity = "circle" if "circle" in op else "role"
        target = ch.get("id")
        before = None
        if target:
            tid = UUID(str(target))
            before = await (circle_snapshot(db, ctx.org_id, tid) if entity == "circle" else role_snapshot(db, ctx.org_id, tid))
        after = merged_after(op, before, data)
        out.append({
            "op": op, "entity_type": entity, "id": str(target) if target else None, "name": (after or before or {}).get("name") or data.get("name") or "",
            "fields": diff_fields(before, after, CIRCLE_FIELDS if entity == "circle" else ROLE_FIELDS),
        })
    return out
