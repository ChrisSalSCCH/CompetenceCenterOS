"""Integration tests (need TEST_DATABASE_URL; skipped otherwise): standard roles, appointment, elections."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

import pytest
from services.auth import issue_access_token
from services.ctx import Ctx
from services.dbx import q, q1, x
from services.standard_roles import expire_assignments, reconcile_organization


@dataclass
class World:
    org: UUID
    admin_id: UUID
    member_id: UUID
    other_id: UUID
    observer_id: UUID
    admin: dict[str, str]
    member: dict[str, str]
    other: dict[str, str]
    parent: UUID
    child: UUID


def _headers(user: UUID) -> dict[str, str]:
    return {"Authorization": f"Bearer {issue_access_token(str(user))}"}


async def _user(db, org: UUID, label: str, level: str) -> UUID:
    row = await q1(db, "INSERT INTO users (email, password_hash, display_name) VALUES (:e, 'unused', :n) RETURNING id", e=f"{label}-{uuid.uuid4().hex[:10]}@test.example", n=label)
    uid: UUID = row["id"]  # type: ignore[index]
    await x(db, "INSERT INTO memberships (organization_id, user_id, access_level) VALUES (:o, :u, :l)", o=org, u=uid, l=level)
    return uid


@pytest.fixture()
async def world(db_session, async_client) -> World:
    org_row = await q1(db_session, "INSERT INTO organizations (name, slug, default_governance_mode) VALUES ('Standard roles test', :s, 'direct') RETURNING id", s=f"std-{uuid.uuid4().hex[:12]}")
    org: UUID = org_row["id"]  # type: ignore[index]
    admin = await _user(db_session, org, "admin", "org_admin")
    member = await _user(db_session, org, "member", "member")
    other = await _user(db_session, org, "other", "member")
    observer = await _user(db_session, org, "observer", "observer")
    parent = (await async_client.post("/api/circles", headers=_headers(admin), json={"name": "Parent"})).json()["entity_id"]
    child = (await async_client.post("/api/circles", headers=_headers(admin), json={"name": "Child", "parent_id": parent})).json()["entity_id"]
    return World(org, admin, member, other, observer, _headers(admin), _headers(member), _headers(other), UUID(parent), UUID(child))


async def _cards(client, headers, circle) -> dict[str, dict]:
    res = await client.get(f"/api/circles/{circle}/standard-roles", headers=headers)
    assert res.status_code == 200
    return {r["role_type"]: r for r in res.json()["roles"]}


async def _appoint(client, headers, role_id, user, note="Decided in the circle"):
    return await client.post(f"/api/roles/{role_id}/appoint", headers=headers, json={"user_id": str(user), "note": note})


async def test_circles_get_their_standard_roles(async_client, world):
    parent = await _cards(async_client, world.admin, world.parent)
    child = await _cards(async_client, world.admin, world.child)
    assert set(parent) == {"CIRCLE_LEAD", "FACILITATOR", "SECRETARY"}  # nobody above to send a representative to
    assert set(child) == {"CIRCLE_LEAD", "CIRCLE_REPRESENTATIVE", "FACILITATOR", "SECRETARY"}
    assert child["CIRCLE_LEAD"]["can_govern"] is True
    assert child["FACILITATOR"]["holder"] is None


async def test_standard_roles_cannot_be_removed_or_moved(async_client, world):
    role = (await _cards(async_client, world.admin, world.child))["FACILITATOR"]
    res = await async_client.delete(f"/api/roles/{role['id']}", headers=world.admin)
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "STANDARD_ROLE_PROTECTED"
    res = await async_client.patch(f"/api/roles/{role['id']}", headers=world.admin, json={"circle_id": str(world.parent)})
    assert res.status_code == 409
    res = await async_client.patch(f"/api/roles/{role['id']}", headers=world.admin, json={"allow_multiple": True})
    assert res.status_code == 409


async def test_plain_assignment_is_refused_for_standard_roles(async_client, world):
    role = (await _cards(async_client, world.admin, world.child))["SECRETARY"]
    res = await async_client.post(f"/api/roles/{role['id']}/assignments", headers=world.admin, json={"user_id": str(world.member_id)})
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "STANDARD_ROLE_USE_APPOINTMENT"


async def test_lead_is_appointed_by_administrator_and_keeps_history(async_client, world):
    lead = (await _cards(async_client, world.admin, world.child))["CIRCLE_LEAD"]
    denied = await _appoint(async_client, world.member, lead["id"], world.member_id)
    assert denied.status_code == 403
    assert (await _appoint(async_client, world.admin, lead["id"], world.member_id)).status_code == 200
    assert (await _appoint(async_client, world.admin, lead["id"], world.other_id, "Rotation")).status_code == 200
    card = (await _cards(async_client, world.admin, world.child))["CIRCLE_LEAD"]
    assert card["holder"]["user_id"] == str(world.other_id)
    assert card["holder"]["assignment_type"] == "appointment"
    assert [h["ended_reason"] for h in card["history"]] == ["replaced"]


async def test_lead_of_the_parent_circle_may_appoint_the_child_lead(async_client, world):
    parent_lead = (await _cards(async_client, world.admin, world.parent))["CIRCLE_LEAD"]
    await _appoint(async_client, world.admin, parent_lead["id"], world.member_id)
    child_lead = (await _cards(async_client, world.admin, world.child))["CIRCLE_LEAD"]
    assert (await _appoint(async_client, world.member, child_lead["id"], world.other_id)).status_code == 200


async def test_observers_cannot_hold_standard_roles(async_client, world):
    lead = (await _cards(async_client, world.admin, world.child))["CIRCLE_LEAD"]
    res = await _appoint(async_client, world.admin, lead["id"], world.observer_id)
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "OBSERVER_CANNOT_HOLD_ROLE"


async def test_election_runs_through_nomination_objection_and_confirmation(async_client, world):
    child = await _cards(async_client, world.admin, world.child)
    await _appoint(async_client, world.admin, child["CIRCLE_LEAD"]["id"], world.member_id)  # makes the member an eligible voter
    secretary = child["SECRETARY"]
    started = await async_client.post(f"/api/roles/{secretary['id']}/elections", headers=world.admin, json={})
    assert started.status_code == 200
    eid = started.json()["id"]
    again = await async_client.post(f"/api/roles/{secretary['id']}/elections", headers=world.admin, json={})
    assert again.status_code == 409

    assert (await async_client.put(f"/api/elections/{eid}/nomination", headers=world.member, json={"nominee_id": str(world.member_id), "reason": "I can do it"})).status_code == 200
    assert (await async_client.put(f"/api/elections/{eid}/nomination", headers=world.other, json={"nominee_id": str(world.member_id)})).status_code == 403  # not a member of the circle
    assert (await async_client.post(f"/api/elections/{eid}/propose", headers=world.admin, json={"user_id": str(world.other_id), "rationale": "Best fit"})).status_code == 422
    assert (await async_client.post(f"/api/elections/{eid}/propose", headers=world.admin, json={"user_id": str(world.member_id), "rationale": "Best fit"})).status_code == 200

    objection = await async_client.post(f"/api/elections/{eid}/objections", headers=world.member, json={"body": "Too busy right now"})
    assert objection.status_code == 200
    blocked = await async_client.post(f"/api/elections/{eid}/confirm", headers=world.admin, json={})
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "OBJECTIONS_OPEN"

    resolved = await async_client.patch(f"/api/elections/{eid}/objections/{objection.json()['id']}", headers=world.admin, json={"status": "resolved", "resolution_note": "Workload reduced"})
    assert resolved.status_code == 200
    assert (await async_client.post(f"/api/elections/{eid}/confirm", headers=world.admin, json={})).status_code == 200

    card = (await _cards(async_client, world.admin, world.child))["SECRETARY"]
    assert card["holder"]["user_id"] == str(world.member_id)
    assert card["holder"]["assignment_type"] == "election"
    assert card["holder"]["valid_to"] is not None


async def test_only_moderation_may_start_an_election(async_client, world):
    secretary = (await _cards(async_client, world.admin, world.child))["SECRETARY"]
    res = await async_client.post(f"/api/roles/{secretary['id']}/elections", headers=world.member, json={})
    assert res.status_code == 403


async def test_representative_is_a_derived_member_of_the_parent_circle(async_client, world):
    rep = (await _cards(async_client, world.admin, world.child))["CIRCLE_REPRESENTATIVE"]
    await _appoint(async_client, world.admin, rep["id"], world.member_id)
    res = await async_client.get(f"/api/circles/{world.parent}/standard-roles", headers=world.admin)
    member = next(m for m in res.json()["members"] if m["user_id"] == str(world.member_id))
    assert member["roles"] == []
    assert member["derived"][0]["circle_id"] == str(world.child)
    person = await async_client.get(f"/api/people/{world.member_id}", headers=world.admin)
    assert person.json()["derived_memberships"][0]["circle_id"] == str(world.parent)


async def test_moving_a_circle_to_the_top_level_removes_its_representative_role(async_client, db_session, world):
    rep = (await _cards(async_client, world.admin, world.child))["CIRCLE_REPRESENTATIVE"]
    await _appoint(async_client, world.admin, rep["id"], world.member_id)
    assert (await async_client.patch(f"/api/circles/{world.child}", headers=world.admin, json={"parent_id": None})).status_code == 200
    assert "CIRCLE_REPRESENTATIVE" not in await _cards(async_client, world.admin, world.child)
    ended = await q1(db_session, "SELECT ended_reason, deleted_at FROM role_assignments WHERE role_id = :r", r=UUID(rep["id"]))
    assert ended["ended_reason"] == "role_removed"  # type: ignore[index]
    # And back below another circle: the role is created again.
    assert (await async_client.patch(f"/api/circles/{world.child}", headers=world.admin, json={"parent_id": str(world.parent)})).status_code == 200
    assert "CIRCLE_REPRESENTATIVE" in await _cards(async_client, world.admin, world.child)


async def test_ended_terms_are_closed_and_kept_as_history(async_client, db_session, world):
    role = (await _cards(async_client, world.admin, world.child))["FACILITATOR"]
    await _appoint(async_client, world.admin, role["id"], world.member_id)
    await x(db_session, "UPDATE role_assignments SET valid_to = :d WHERE role_id = :r AND deleted_at IS NULL", d=date.today() - timedelta(days=1), r=UUID(role["id"]))
    assert await expire_assignments(db_session) >= 1
    card = (await _cards(async_client, world.admin, world.child))["FACILITATOR"]
    assert card["holder"] is None
    assert card["history"][0]["ended_reason"] == "term_ended"


async def test_future_meetings_follow_the_facilitator_unless_a_substitute_was_chosen(async_client, world):
    child = await _cards(async_client, world.admin, world.child)
    when = (datetime.now(timezone.utc) + timedelta(days=5)).isoformat()
    body = {"circle_id": str(world.child), "title": "Weekly tactical", "scheduled_at": when}
    await _appoint(async_client, world.admin, child["FACILITATOR"]["id"], world.member_id)
    following = (await async_client.post("/api/meetings", headers=world.admin, json=body)).json()["id"]
    substitute = (await async_client.post("/api/meetings", headers=world.admin, json={**body, "title": "Substitute meeting", "facilitator_id": str(world.other_id)})).json()["id"]
    first = (await async_client.get(f"/api/meetings/{following}", headers=world.admin)).json()
    assert first["facilitator_id"] == str(world.member_id)
    assert first["facilitator_is_substitute"] is False
    assert (await async_client.get(f"/api/meetings/{substitute}", headers=world.admin)).json()["facilitator_is_substitute"] is True
    # A new facilitator takes over the meetings that were not given to a substitute.
    await _appoint(async_client, world.admin, child["FACILITATOR"]["id"], world.admin_id, "New term")
    assert (await async_client.get(f"/api/meetings/{following}", headers=world.admin)).json()["facilitator_id"] == str(world.admin_id)
    assert (await async_client.get(f"/api/meetings/{substitute}", headers=world.admin)).json()["facilitator_id"] == str(world.other_id)


async def test_older_roles_are_classified_and_ambiguous_ones_are_flagged(db_session, world):
    ctx = Ctx(user_id=world.admin_id, org_id=world.org, level="org_admin", name="admin", email="admin@test.example")
    legacy = (await q1(db_session, "INSERT INTO circles (organization_id, name) VALUES (:o, 'Legacy') RETURNING id", o=world.org))["id"]  # type: ignore[index]
    for name in ("Facilitator", "Secretary", "Circle Secretary"):
        await x(db_session, "INSERT INTO roles (organization_id, circle_id, name) VALUES (:o, :c, :n)", o=world.org, c=legacy, n=name)
    await reconcile_organization(db_session, ctx)
    await reconcile_organization(db_session, ctx)  # idempotent
    rows = await q(db_session, "SELECT name, role_type, needs_review FROM roles WHERE circle_id = :c AND deleted_at IS NULL ORDER BY name", c=legacy)
    by_name = {r["name"]: r for r in rows}
    assert by_name["Facilitator"]["role_type"] == "FACILITATOR"
    assert by_name["Secretary"]["role_type"] == "CUSTOM"
    assert by_name["Secretary"]["needs_review"] is True
    assert sum(1 for r in rows if r["role_type"] == "SECRETARY") == 0  # waits for the administrator's decision
    assert sum(1 for r in rows if r["role_type"] == "CIRCLE_LEAD") == 1
    assert sum(1 for r in rows if r["role_type"] == "FACILITATOR") == 1


async def test_template_changes_are_versioned_and_applied_only_on_request(async_client, world):
    denied = await async_client.put("/api/standard-roles/config/FACILITATOR", headers=world.member, json={"display_name": "Moderator", "appointment_method": "election"})
    assert denied.status_code == 403
    ok = await async_client.put("/api/standard-roles/config/FACILITATOR", headers=world.admin, json={"display_name": "Moderator", "purpose": "Meetings flow.", "accountabilities": ["Moderating meetings"], "appointment_method": "election", "term_months": 6})
    assert ok.json()["version"] == 2
    assert (await _cards(async_client, world.admin, world.child))["FACILITATOR"]["name"] == "Facilitator"
    assert (await async_client.post("/api/standard-roles/config/FACILITATOR/apply", headers=world.admin)).json()["changed"] >= 2
    assert (await _cards(async_client, world.admin, world.child))["FACILITATOR"]["name"] == "Moderator"
