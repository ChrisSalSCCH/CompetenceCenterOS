"""Pure rules of the meeting workspace: governance flow, retrospective privacy, minutes, assistants, visibility."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from routes.meeting_formats import columns_of, notes_revealed, visible_to
from routes.meeting_live import elapsed_seconds, first_step_of_phase
from routes.meeting_tactical import is_due
from services import meeting_agents as ag
from services import meeting_minutes as mm
from services.ctx import Ctx
from services.meeting_governance import CIRCLE_FIELDS, diff_fields, merged_after, target_status
from services.meeting_registry import card, document_visible, like_pattern, ratio, redact_card

NOW = datetime(2026, 5, 4, 10, 0, tzinfo=timezone.utc)


def ctx(level="member", user=None):
    return Ctx(user_id=user or uuid4(), org_id=uuid4(), level=level, name="Test", email="t@example.org")


# ----------------------------------------------------------------- governance


def test_meeting_phases_map_to_the_stages_of_the_workflow():
    assert target_status("holacracy", "presentation") == "submitted"
    assert target_status("holacracy", "clarifying") == "clarifying"
    assert target_status("holacracy", "amendment") == "reactions"
    assert target_status("holacracy", "integration") == "integration"
    # fewer stages: the nearest earlier stage applies
    assert target_status("consent", "clarifying") == "submitted"
    assert target_status("consent", "integration") == "objections"
    assert target_status("approval", "objections") == "submitted"
    # no stages or no matching phase: nothing moves
    assert target_status("direct", "clarifying") is None
    assert target_status("holacracy", "decision") is None


def test_comparison_shows_changed_fields_and_list_entries():
    before = {"name": "Ops", "purpose": "Run it", "accountabilities": ["Keep servers", "Answer tickets"]}
    after = merged_after("update_circle", before, {"purpose": "Run it well", "accountabilities": ["Keep servers", {"text": "Plan capacity"}]})
    diff = {d["key"]: d for d in diff_fields(before, after, CIRCLE_FIELDS)}
    assert diff["name"]["changed"] is False
    assert diff["purpose"]["changed"] and diff["purpose"]["after"] == "Run it well"
    assert diff["accountabilities"]["added"] == ["Plan capacity"]
    assert diff["accountabilities"]["removed"] == ["Answer tickets"]


def test_created_and_deleted_entities_compare_against_nothing():
    assert merged_after("delete_role", {"name": "x"}, {}) is None
    assert merged_after("create_role", None, {"name": "New"}) == {"name": "New"}
    fields = diff_fields(None, {"name": "New"}, CIRCLE_FIELDS)
    assert next(f for f in fields if f["key"] == "name")["changed"] is True


# ---------------------------------------------------------------- live state


def test_elapsed_time_excludes_pauses_and_stops_while_paused():
    started = NOW - timedelta(minutes=10)
    assert elapsed_seconds(None, 0, None, NOW) == 0
    assert elapsed_seconds(started, 120, None, NOW) == 480
    paused_at = NOW - timedelta(minutes=4)
    assert elapsed_seconds(started, 0, paused_at, NOW) == 360  # the clock stopped when paused


def test_first_step_of_a_phase():
    agenda = [{"phase_key": "checkin"}, {"phase_key": "triage"}, {"phase_key": "triage"}]
    assert first_step_of_phase(agenda, "triage") == 1
    assert first_step_of_phase(agenda, "closing") is None


def test_recurring_checklist_items_are_due_on_their_interval():
    assert is_due("weekly", None, NOW) is True
    assert is_due("weekly", NOW - timedelta(days=3), NOW) is False
    assert is_due("weekly", NOW - timedelta(days=6), NOW) is True
    assert is_due("monthly", NOW - timedelta(days=20), NOW) is False


# --------------------------------------------------------------- retrospective


PHASES = [{"key": "checkin"}, {"key": "collect"}, {"key": "group"}]


def test_notes_stay_private_until_collecting_is_over():
    me, other = uuid4(), uuid4()
    note = {"author_id": other}
    assert notes_revealed(PHASES, "collect", "in_progress") is False
    assert notes_revealed(PHASES, "group", "in_progress") is True
    assert notes_revealed(PHASES, "collect", "completed") is True
    assert notes_revealed([{"key": "checkin"}], "checkin", "in_progress") is False
    assert visible_to(note, me, revealed=False) is False
    assert visible_to({"author_id": me}, me, revealed=False) is True
    assert visible_to(note, me, revealed=True) is True


def test_unknown_retro_method_uses_the_default_columns():
    assert [c[0] for c in columns_of("mad_sad_glad")] == ["mad", "sad", "glad"]
    assert [c[0] for c in columns_of(None)] == ["start", "stop", "continue"]
    assert [c[0] for c in columns_of("nope")] == ["start", "stop", "continue"]


# --------------------------------------------------------------------- minutes


def _parts():
    meeting = {"id": uuid4(), "title": "Weekly", "meeting_type": "tactical", "template_key": "tactical", "scheduled_at": NOW, "started_at": NOW, "ended_at": NOW + timedelta(minutes=42), "duration_min": 60, "paused_seconds": 120}
    agenda = [
        {"id": uuid4(), "position": 0, "title": "Check-in", "kind": "checkin", "status": "done", "notes": "private mood", "outcome": ""},
        {"id": uuid4(), "position": 1, "title": "Pricing", "kind": "custom", "status": "done", "notes": "Discussed", "outcome": "Raise 3%"},
        {"id": uuid4(), "position": 2, "title": "Hiring", "kind": "custom", "status": "pending", "notes": "", "outcome": ""},
        {"id": uuid4(), "position": 3, "title": "Closing", "kind": "closing", "status": "pending", "notes": "", "outcome": ""},
    ]
    return {
        "meeting": meeting, "circle_name": "Ops", "facilitator_name": "Ann", "secretary_name": "Bob", "participants": [{"name": "Ann", "attended": True, "participation": "participant"}, {"name": "Bob", "attended": False, "participation": "participant"}],
        "guests": [], "agenda": agenda, "decisions": [], "governance_changes": [], "tasks": [{"id": uuid4(), "title": "Send offer", "due_date": None, "assignee_name": "Ann"}],
        "open_tensions": [], "kpis": [], "projects": [], "outcomes": [{"id": uuid4(), "outcome_type": "task", "title": "x", "status": "open"}, {"id": uuid4(), "outcome_type": "risk", "title": "Capacity", "status": "open"}],
    }


def test_check_in_and_closing_are_never_minuted():
    content = mm.build_content(_parts())
    by_title = {a["title"]: a for a in content["agenda"]}
    assert by_title["Check-in"]["notes"] == ""
    assert by_title["Pricing"]["outcome"] == "Raise 3%"
    assert [d["title"] for d in content["deferred"]] == ["Hiring"]  # the closing round is not a deferred topic
    assert content["meeting"]["actual_min"] == 40  # 42 minutes minus two paused


def test_tasks_are_references_and_other_outcomes_are_listed_once():
    content = mm.build_content(_parts())
    assert content["tasks"][0]["title"] == "Send offer" and set(content["tasks"][0]) >= {"id", "title"}
    assert [o["title"] for o in content["outcomes"]] == ["Capacity"]


def test_only_summary_and_notes_can_be_corrected_and_never_the_quiet_rounds():
    content = mm.build_content(_parts())
    ids = {a["title"]: a["id"] for a in content["agenda"]}
    fixed = mm.apply_edits(content, "Short summary", {ids["Pricing"]: {"notes": "Corrected"}, ids["Check-in"]: {"notes": "leak"}})
    assert fixed["summary"] == "Short summary"
    assert next(a for a in fixed["agenda"] if a["title"] == "Pricing")["notes"] == "Corrected"
    assert next(a for a in fixed["agenda"] if a["title"] == "Check-in")["notes"] == ""
    assert content["summary"] == ""  # the original is untouched


def test_minutes_render_as_text_and_pdf_in_both_languages():
    content = mm.build_content(_parts())
    assert "Folgemaßnahmen" in mm.render_text(content, "de")
    assert "Follow-up actions" in mm.render_text(content, "en")
    pdf = mm.render_pdf(content, "de")
    assert pdf.startswith(b"%PDF") and len(pdf) > 500


# ------------------------------------------------------------------ assistants


def test_actions_are_found_in_notes():
    text = "Intro\n- [ ] Send the offer\nTODO: call Eva\nAction - update plan\nplain line"
    assert ag.actions_from_notes(text) == ["Send the offer", "call Eva", "update plan"]


def test_ai_answers_are_filtered_to_harmless_kinds_and_capped():
    reply = {"suggestions": [
        {"kind": "task", "title": "Follow up with customer"},
        {"kind": "governance_change", "title": "Remove the Secretary role"},
        {"kind": "assign_role", "title": "Give Anna the lead role"},
        {"kind": "note", "title": "ok"},
        "not a dict",
    ] + [{"kind": "question", "title": f"Question number {i}"} for i in range(30)]}
    result = ag.sanitize_llm(reply, "followup")
    assert len(result) <= ag.MAX_SUGGESTIONS
    assert {s["kind"] for s in result} <= set(ag.ALLOWED_KINDS)
    assert all(s["source"] == "llm" for s in result)
    assert not any("role" in s["title"].lower() for s in result)
    assert ag.sanitize_llm(None, "followup") == []


def test_known_suggestions_and_existing_agenda_items_are_not_suggested_again():
    a = ag.suggestion("preparation", "agenda_item", "Review pricing", key="k1")
    b = ag.suggestion("preparation", "agenda_item", "Hiring plan", key="k2")
    c = ag.suggestion("preparation", "agenda_item", "New topic", key="k3")
    out = ag.new_only([a, b, c, ag.suggestion("preparation", "agenda_item", "New topic again", key="k3")], {"k1"}, {"hiring plan"})
    assert [s["title"] for s in out] == ["New topic"]


# -------------------------------------------------------------- visibility etc.


def test_monetary_values_vanish_for_viewers_without_access():
    c = card("opportunity", uuid4(), "Deal", summary={"value_amount": 5000, "weighted_value": 2500, "customer": "ACME"})
    hidden = redact_card(c, money=False)
    assert hidden["summary"]["value_amount"] is None and hidden["summary"]["weighted_value"] is None
    assert hidden["summary"]["customer"] == "ACME"
    assert c["summary"]["value_amount"] == 5000  # the stored card is not changed
    assert redact_card(c, money=True) is c


def test_documents_follow_their_confidentiality():
    me = ctx()
    internal = {"confidentiality": "internal", "created_by": uuid4()}
    secret = {"confidentiality": "confidential", "created_by": uuid4()}
    assert document_visible(me, internal, listed=False) is True
    assert document_visible(me, secret, listed=False) is False
    assert document_visible(me, secret, listed=True) is True
    assert document_visible(me, {**secret, "created_by": me.user_id}, listed=False) is True
    assert document_visible(ctx("org_admin"), secret, listed=False) is True


def test_search_text_is_taken_literally_and_progress_is_bounded():
    assert like_pattern(" 50%_off ") == "%50\\%\\_off%"
    assert ratio("up", 200, 120) == 0.6
    assert ratio("up", 0, 5) == 0.0
    assert ratio("down", 10, 5) == 1.0
    assert ratio("down", 10, 0) == 1.0
