"""Integration tests (need TEST_DATABASE_URL; skipped otherwise): top-level circles and moving circles.

Each test builds its own small organization, so nothing else in the test database is touched.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from uuid import UUID

import pytest
from services.auth import issue_access_token
from services.dbx import q1


@dataclass
class World:
    org: UUID
    admin: dict[str, str]
    member: dict[str, str]
    alpha: UUID
    beta: UUID
    alpha_child: UUID


async def _user(db, label: str) -> UUID:
    row = await q1(
        db,
        "INSERT INTO users (email, password_hash, display_name) VALUES (:e, 'unused', :n) RETURNING id",
        e=f"{label}-{uuid.uuid4().hex[:10]}@test.example", n=label,
    )
    return row["id"]  # type: ignore[index]


async def _circle(db, org: UUID, name: str, parent: UUID | None = None) -> UUID:
    row = await q1(db, "INSERT INTO circles (organization_id, parent_id, name) VALUES (:o, :p, :n) RETURNING id", o=org, p=parent, n=name)
    return row["id"]  # type: ignore[index]


def _headers(user: UUID) -> dict[str, str]:
    return {"Authorization": f"Bearer {issue_access_token(str(user))}"}


@pytest.fixture()
async def world(db_session) -> World:
    org_row = await q1(
        db_session,
        "INSERT INTO organizations (name, slug, default_governance_mode) VALUES ('Hierarchy test', :s, 'direct') RETURNING id",
        s=f"hierarchy-{uuid.uuid4().hex[:12]}",
    )
    org: UUID = org_row["id"]  # type: ignore[index]
    admin = await _user(db_session, "admin")
    member = await _user(db_session, "member")
    for user, level in ((admin, "org_admin"), (member, "member")):
        await q1(db_session, "INSERT INTO memberships (organization_id, user_id, access_level) VALUES (:o, :u, :l) RETURNING id", o=org, u=user, l=level)
    alpha = await _circle(db_session, org, "Alpha")
    beta = await _circle(db_session, org, "Beta")
    child = await _circle(db_session, org, "Alpha child", alpha)
    return World(org=org, admin=_headers(admin), member=_headers(member), alpha=alpha, beta=beta, alpha_child=child)


async def _parents(client, headers) -> dict[str, str | None]:
    res = await client.get("/api/structure", headers=headers)
    assert res.status_code == 200
    return {c["name"]: c["parent_id"] for c in res.json()["circles"]}


async def test_administrator_creates_a_top_level_circle_directly(async_client, world):
    res = await async_client.post("/api/circles", headers=world.admin, json={"name": "Gamma"})
    assert res.status_code == 200
    assert res.json()["applied"] is True
    parents = await _parents(async_client, world.admin)
    assert parents["Gamma"] is None
    assert sum(1 for p in parents.values() if p is None) == 3


async def test_member_cannot_create_a_top_level_circle(async_client, world):
    res = await async_client.post("/api/circles", headers=world.member, json={"name": "Sneaky"})
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "ADMIN_REQUIRED"
    assert "Sneaky" not in await _parents(async_client, world.admin)


async def test_circle_is_moved_below_another_circle(async_client, world):
    res = await async_client.patch(f"/api/circles/{world.beta}", headers=world.admin, json={"parent_id": str(world.alpha_child)})
    assert res.status_code == 200
    assert res.json()["applied"] is True
    assert (await _parents(async_client, world.admin))["Beta"] == str(world.alpha_child)


async def test_move_is_recorded_in_the_history(async_client, db_session, world):
    res = await async_client.patch(f"/api/circles/{world.beta}", headers=world.admin, json={"parent_id": str(world.alpha)})
    assert res.status_code == 200
    row = await q1(
        db_session,
        "SELECT summary FROM governance_changes WHERE entity_id = :e AND op = 'update' ORDER BY created_at DESC LIMIT 1",
        e=world.beta,
    )
    assert row is not None
    assert row["summary"] == "Moved circle “Beta” below “Alpha”"


async def test_top_level_circle_with_subcircles_can_be_moved_with_its_subtree(async_client, world):
    res = await async_client.patch(f"/api/circles/{world.alpha}", headers=world.admin, json={"parent_id": str(world.beta)})
    assert res.status_code == 200
    parents = await _parents(async_client, world.admin)
    assert parents["Alpha"] == str(world.beta)
    assert parents["Alpha child"] == str(world.alpha)


async def test_subcircle_becomes_a_top_level_circle(async_client, world):
    res = await async_client.patch(f"/api/circles/{world.alpha_child}", headers=world.admin, json={"parent_id": None})
    assert res.status_code == 200
    assert (await _parents(async_client, world.admin))["Alpha child"] is None


async def test_member_cannot_turn_a_circle_into_a_top_level_circle(async_client, world):
    res = await async_client.patch(f"/api/circles/{world.alpha_child}", headers=world.member, json={"parent_id": None})
    assert res.status_code == 403
    assert res.json()["error"]["code"] == "TOP_LEVEL_ADMIN_ONLY"
    assert (await _parents(async_client, world.admin))["Alpha child"] == str(world.alpha)


@pytest.mark.parametrize("target", ["self", "descendant"])
async def test_a_circle_cannot_be_moved_below_itself_or_its_subcircles(async_client, world, target):
    new_parent = world.alpha if target == "self" else world.alpha_child
    res = await async_client.patch(f"/api/circles/{world.alpha}", headers=world.admin, json={"parent_id": str(new_parent)})
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "CIRCLE_CYCLE"
    assert (await _parents(async_client, world.admin))["Alpha"] is None


async def test_moving_below_an_unknown_circle_is_refused(async_client, world):
    res = await async_client.patch(f"/api/circles/{world.beta}", headers=world.admin, json={"parent_id": str(uuid.uuid4())})
    assert res.status_code == 404


async def test_empty_top_level_circle_can_be_removed_but_not_the_last_circle(async_client, world):
    assert (await async_client.delete(f"/api/circles/{world.beta}", headers=world.admin)).status_code == 200
    # Alpha still has a subcircle, so it cannot be removed yet.
    blocked = await async_client.delete(f"/api/circles/{world.alpha}", headers=world.admin)
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "CIRCLE_NOT_EMPTY"
    assert (await async_client.delete(f"/api/circles/{world.alpha_child}", headers=world.admin)).status_code == 200
    last = await async_client.delete(f"/api/circles/{world.alpha}", headers=world.admin)
    assert last.status_code == 409
    assert last.json()["error"]["code"] == "LAST_CIRCLE_FIXED"
