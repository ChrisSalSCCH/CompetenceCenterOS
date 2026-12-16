"""Unit tests (no database): classification of older roles, required roles, terms and derived membership."""

from __future__ import annotations

from datetime import date

import pytest
from services.standard_roles import (
    CUSTOM,
    RESOLVED_NOTE,
    blocked_types,
    classify_role,
    merge_members,
    plan_circle_reconciliation,
    required_types,
    term_end,
)


def _role(rid: str, name: str, *, can_govern: bool = False, holders: int = 1, role_type: str = CUSTOM, note: str | None = None) -> dict:
    return {"id": rid, "name": name, "can_govern": can_govern, "holders": holders, "role_type": role_type, "review_note": note}


@pytest.mark.parametrize(
    ("name", "can_govern", "expected"),
    [
        ("Facilitator", False, "FACILITATOR"),
        ("  secretary ", False, "SECRETARY"),
        ("Circle Lead Services & Solutions", True, "CIRCLE_LEAD"),
        ("Customer Solutions Lead", True, "CIRCLE_LEAD"),
        ("People Lead", False, None),
        ("Rep Link", False, "CIRCLE_REPRESENTATIVE"),
        ("Bid Manager", False, None),
    ],
)
def test_older_roles_are_recognised_by_name(name, can_govern, expected):
    assert classify_role(name, can_govern) == expected


def test_a_single_unambiguous_candidate_is_assigned():
    assign, review = plan_circle_reconciliation([_role("a", "Facilitator"), _role("b", "Bid Manager")], set())
    assert assign == {"FACILITATOR": "a"}
    assert review == {}


def test_several_candidates_are_flagged_and_nothing_is_assigned():
    assign, review = plan_circle_reconciliation([_role("a", "Secretary"), _role("b", "Circle Secretary")], set())
    assert assign == {}
    assert set(review) == {"a", "b"}
    assert all(note.startswith("SECRETARY:") for _t, note in review.values())


def test_a_candidate_with_several_holders_is_flagged():
    assign, review = plan_circle_reconciliation([_role("a", "Facilitator", holders=2)], set())
    assert assign == {}
    assert "a" in review


def test_existing_standard_role_or_earlier_decision_prevents_reclassification():
    assert plan_circle_reconciliation([_role("a", "Facilitator")], {"FACILITATOR"}) == ({}, {})
    assert plan_circle_reconciliation([_role("a", "Facilitator", note=RESOLVED_NOTE)], set()) == ({}, {})


def test_flagged_types_block_automatic_creation():
    assert blocked_types(["SECRETARY: several roles could be this standard role", None, "free text"]) == {"SECRETARY"}


def test_top_level_circles_have_no_representative():
    assert "CIRCLE_REPRESENTATIVE" not in required_types(False)
    assert len(required_types(True)) == 4


@pytest.mark.parametrize(
    ("start", "months", "expected"),
    [
        (date(2025, 1, 15), 12, date(2026, 1, 14)),
        (date(2025, 1, 31), 1, date(2025, 2, 27)),
        (date(2024, 3, 1), 24, date(2026, 2, 28)),
        (date(2025, 5, 5), None, None),
    ],
)
def test_term_end_is_the_last_day_of_the_term(start, months, expected):
    assert term_end(start, months) == expected


def test_representative_becomes_a_member_of_the_parent_without_gaining_roles():
    direct = [{"user_id": 1, "name": "Ann", "avatar_color": "#000", "access_level": "member", "role_id": "r1", "role_name": "Lead", "role_type": "CIRCLE_LEAD"}]
    derived = [
        {"user_id": 2, "name": "Ben", "avatar_color": "#111", "access_level": "member", "circle_id": "c2", "circle_name": "Sub", "role_id": "r2"},
        {"user_id": 1, "name": "Ann", "avatar_color": "#000", "access_level": "member", "circle_id": "c3", "circle_name": "Other", "role_id": "r3"},
    ]
    members = {m["user_id"]: m for m in merge_members(direct, derived)}
    assert len(members) == 2
    assert members[2]["roles"] == []
    assert members[2]["derived"][0]["circle_name"] == "Sub"
    assert len(members[1]["roles"]) == 1
    assert len(members[1]["derived"]) == 1
