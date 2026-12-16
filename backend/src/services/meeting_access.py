"""Meeting access rules and the live revision counter.

Reading follows the rest of the application (every member reads the organization); what a meeting adds are
write rules and the revision number that connected clients poll to see changes made by others.
"""

from __future__ import annotations

from uuid import UUID

from services.ctx import Ctx, can_govern
from services.dbx import err, q1, x

MEETING_NOT_FOUND = "Meeting not found."


async def load_meeting(db, ctx: Ctx, meeting_id: UUID) -> dict:
    m = await q1(db, "SELECT * FROM meetings WHERE id = :id AND organization_id = :o AND deleted_at IS NULL", id=meeting_id, o=ctx.org_id)
    if m is None:
        raise err(404, "MEETING_NOT_FOUND", MEETING_NOT_FOUND)
    return m


async def is_participant(db, ctx: Ctx, meeting_id: UUID) -> bool:
    row = await q1(db, "SELECT 1 AS ok FROM meeting_participants WHERE meeting_id = :m AND user_id = :u", m=meeting_id, u=ctx.user_id)
    return row is not None


async def can_run_meeting(db, ctx: Ctx, m: dict) -> bool:
    """Moderation: the facilitator, administrators and holders of governance roles of the circle."""
    if ctx.level == "observer":
        return False
    return m["facilitator_id"] == ctx.user_id or ctx.level == "org_admin" or await can_govern(db, ctx, m["circle_id"])


async def can_contribute(db, ctx: Ctx, m: dict) -> bool:
    """Content: moderation, the secretary and every participant. Observers never write."""
    if ctx.level == "observer":
        return False
    if m.get("secretary_id") == ctx.user_id or await can_run_meeting(db, ctx, m):
        return True
    return await is_participant(db, ctx, m["id"])


async def require_contribute(db, ctx: Ctx, meeting_id: UUID) -> dict:
    m = await load_meeting(db, ctx, meeting_id)
    if not await can_contribute(db, ctx, m):
        raise err(403, "MEETING_FORBIDDEN", "Only participants, the facilitator or the secretary can change this meeting.")
    return m


async def require_run(db, ctx: Ctx, meeting_id: UUID) -> dict:
    m = await load_meeting(db, ctx, meeting_id)
    if not await can_run_meeting(db, ctx, m):
        raise err(403, "MEETING_FORBIDDEN", "Only the facilitator or a governance role can run the meeting.")
    return m


async def bump_rev(db, meeting_id: UUID) -> None:
    """Tell connected clients that something in the meeting changed."""
    await x(db, "UPDATE meetings SET live_rev = live_rev + 1, updated_at = NOW() WHERE id = :id", id=meeting_id)
