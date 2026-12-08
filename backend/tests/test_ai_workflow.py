"""End-to-end natural-language optimization through the real routes (Trello #28).

The LLM is mocked. Lineup (UTC, 10-minute walk between Grove and Canopy):

    Grove   Nova 17:00-18:00            Lumen 19:00-20:00   Kite 20:00-21:00
    Canopy               Echo 18:00-19:00  Vale 19:00-20:00
"""
import json

import pytest

from backend import ai
from backend.database import transaction
from backend.dependencies import current_user
from backend.main import app
from backend.scheduling_engine import build_context, load_scheduling_data, parse_time, validate_items
from backend.seed import seed, uid
from backend.tests.test_ai import FakeLLM

GROUP = uid(50)
ALEX, SAM = uid(1), uid(2)
GROVE, CANOPY = uid(20), uid(21)
NOVA, ECHO, LUMEN, VALE, KITE = uid(30), uid(31), uid(32), uid(33), uid(34)
SETS = {NOVA: (uid(40), GROVE, "17:00", "18:00"), ECHO: (uid(41), CANOPY, "18:00", "19:00"),
        LUMEN: (uid(42), GROVE, "19:00", "20:00"), VALE: (uid(43), CANOPY, "19:00", "20:00"),
        KITE: (uid(44), GROVE, "20:00", "21:00")}
BASE = f"/api/v1/groups/{GROUP}"


def at(clock):
    return f"2026-11-12T{clock}:00+00:00"


@pytest.fixture
def env(client, db_path, monkeypatch):
    seed(db_path)
    with transaction(db_path) as db:
        db.execute("UPDATE festivals SET timezone='UTC' WHERE id=?", (uid(10),))
        db.execute("DELETE FROM group_members WHERE group_id=? AND user_id NOT IN (?,?)", (GROUP, ALEX, SAM))
        db.execute("DELETE FROM artist_preferences WHERE group_id=?", (GROUP,))
        db.execute("DELETE FROM performances WHERE festival_id=?", (uid(10),))
        for artist, (pid, stage, start, end) in SETS.items():
            db.execute("INSERT INTO performances(id,festival_id,artist_id,stage_id,start_time,end_time) VALUES (?,?,?,?,?,?)",
                       (pid, uid(10), artist, stage, at(start), at(end)))
        ratings = {NOVA: "must_see", ECHO: "interested", LUMEN: "interested", VALE: "skip", KITE: "interested"}
        for index, (artist, priority) in enumerate(ratings.items()):
            db.execute("INSERT INTO artist_preferences VALUES (?,?,?,?,?)", (uid(600 + index), GROUP, ALEX, artist, priority))
            db.execute("INSERT INTO artist_preferences VALUES (?,?,?,?,?)", (uid(620 + index), GROUP, SAM, artist, "interested"))
    fake = FakeLLM()
    monkeypatch.setenv("AI_API_KEY", "test-key")
    monkeypatch.setattr(ai.httpx, "post", fake)

    def login(user_id):
        app.dependency_overrides[current_user] = lambda: {"id": user_id}
        return client

    login(ALEX)
    yield login, fake, db_path
    app.dependency_overrides.clear()


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def generate(client, **body):
    return ok(client.post(BASE + "/schedule-options/generate", json={"walking_minutes": 10, **body}))


def details(option):
    return json.loads(option["details_json"])


def assert_valid(db_path, option):
    """Every option passes the shared validator against the current saved inputs."""
    with transaction(db_path) as db:
        data = load_scheduling_data(db, GROUP)
    assert validate_items(build_context({**data, "walking_minutes": 10}), details(option)["items"]) == []


def rows_for(option, user):
    return [i for i in details(option)["items"] if i["user_id"] in (None, user)]


def check_changes_match_items(option, before_items, user):
    """The reported added/removed/replaced/adjusted sets are exactly the item differences."""
    change = details(option)["changes"][user]
    before = {i["performance_id"]: (parse_time(i["start_time"]), parse_time(i["end_time"])) for i in before_items if i["performance_id"]}
    after = {i["performance_id"]: (parse_time(i["start_time"]), parse_time(i["end_time"])) for i in rows_for(option, user) if i["performance_id"]}
    added = {v["performance_id"] for v in change["added"]} | {r["added"]["performance_id"] for r in change["replaced"]}
    removed = {v["performance_id"] for v in change["removed"]} | {r["removed"]["performance_id"] for r in change["replaced"]}
    assert added == after.keys() - before.keys()
    assert removed == before.keys() - after.keys()
    assert {v["performance_id"] for v in change["adjusted"]} == {p for p in after.keys() & before.keys() if after[p] != before[p]}


def test_request_confirm_generate_explain_apply_and_refine(env):
    login, llm, db_path = env
    client = login(ALEX)

    # Initial plan, applied by the organizer.
    first = generate(client)
    assert len(first["options"]) >= 2
    applied = ok(client.post(f"{BASE}/schedule-options/{first['options'][0]['id']}/apply"))
    schedule_path = f"{BASE}/schedules/{applied['id']}"
    plan_before = ok(client.get(schedule_path))

    # 1. "Give me a 30-minute dinner break between 6 and 8 PM." Parsing saves nothing.
    llm.drafts = [{"type": "break", "label": "dinner", "duration_minutes": 30, "start": "18:00", "end": "20:00"}]
    parsed = ok(client.post(BASE + "/ai/parse-request", json={"text": "Give me a 30-minute dinner break between 6 and 8 PM"}))
    draft, = parsed["constraints"]
    assert draft["user_id"] == ALEX and draft["replaces_id"] is None
    assert ok(client.get(BASE + "/constraints")) == []
    unconfirmed = generate(client)
    assert all(i["item_type"] != "break" for o in unconfirmed["options"] for i in details(o)["items"])

    # The member corrects the interpretation to 45 minutes before confirming; the correction is what counts.
    corrected = {**draft, "parameters_json": json.dumps({**json.loads(draft["parameters_json"]), "duration_minutes": 45})}
    dinner = ok(client.post(BASE + "/constraints", json=corrected))
    revised = generate(client)
    assert revised["options"]
    for option in revised["options"]:
        assert_valid(db_path, option)
        rest, = [i for i in details(option)["items"] if i["item_type"] == "break"]
        assert parse_time(rest["end_time"]) - parse_time(rest["start_time"]) == parse_time(at("00:45")) - parse_time(at("00:00"))
        assert parse_time(at("18:00")) <= parse_time(rest["start_time"]) and parse_time(rest["end_time"]) <= parse_time(at("20:00"))
        change = details(option)["changes"][ALEX]
        assert change["baseline"] == "applied_plan"
        assert [b["label"] for b in change["breaks_added"]] == ["dinner"]
        check_changes_match_items(option, [i for i in plan_before["items"] if i["user_id"] in (None, ALEX)], ALEX)
        assert any(r["type"] == "break" and r["text"].startswith("Takes the 45-minute dinner break") for r in change["requirements"])
        assert "adds the dinner" in details(option)["explanation"]
    # Stored options keep their explanations.
    stored = ok(client.get(BASE + "/schedule-options"))
    assert [details(o)["changes"] for o in stored] == [details(o)["changes"] for o in revised["options"]]
    # A removed set that the dinner break displaced says so.
    reasons = [v.get("reason", "") for o in revised["options"] for v in details(o)["changes"][ALEX]["removed"]]
    assert any(reason.startswith("to make room for the dinner") for reason in reasons)

    applied = ok(client.post(f"{BASE}/schedule-options/{revised['options'][0]['id']}/apply"))
    schedule_path = f"{BASE}/schedules/{applied['id']}"
    reopened = ok(client.get(schedule_path))
    assert any(i["item_type"] == "break" and i["break_name"] == "dinner" for i in reopened["items"])

    # 2. "Also make sure I see Vale." Both confirmed inputs now hold.
    llm.drafts = [{"type": "required_artist", "artist": "Vale"}]
    vale, = ok(client.post(BASE + "/ai/parse-request", json={"text": "Also make sure I see Vale"}))["constraints"]
    ok(client.post(BASE + "/constraints", json=vale))
    second = generate(client)
    assert second["options"]
    for option in second["options"]:
        assert_valid(db_path, option)
        assert SETS[VALE][0] in details(option)["assignments"][ALEX]
        assert any(i["item_type"] == "break" for i in details(option)["items"])
        check_changes_match_items(option, [i for i in reopened["items"] if i["user_id"] in (None, ALEX)], ALEX)

    # 3. "Move dinner earlier, between 5 and 7 PM." The parser points at the saved dinner break.
    llm.drafts = [{"type": "break", "label": "Dinner", "duration_minutes": 45, "start": "17:00", "end": "19:00"}]
    response = ok(client.post(BASE + "/ai/parse-request", json={"text": "Move dinner earlier, between 5 and 7 PM"}))
    moved, = response["constraints"]
    assert moved["replaces_id"] == dinner["id"]
    assert "replace your earlier dinner break" in response["explanation"]
    ok(client.post(BASE + "/constraints", json=moved))
    ok(client.post(BASE + "/constraints", json={**moved, "replaces_id": None}))  # a repeated confirmation
    saved = ok(client.get(BASE + "/constraints"))
    assert sorted(c["type"] for c in saved) == ["break", "required_artist"]
    third = generate(client)
    for option in third["options"]:
        assert_valid(db_path, option)
        rest, = [i for i in details(option)["items"] if i["item_type"] == "break"]
        assert parse_time(at("17:00")) <= parse_time(rest["start_time"]) and parse_time(rest["end_time"]) <= parse_time(at("19:00"))

    # Compare with an unapplied option instead of the applied plan.
    against_option = generate(client, baseline_option_id=second["options"][0]["id"])
    assert details(against_option["options"][0])["changes"][ALEX]["baseline"] == "option"

    # 4. An impossible request: Lumen and Vale play at the same time on different stages.
    llm.drafts = [{"type": "required_artist", "artist": "Lumen"}]
    lumen, = ok(client.post(BASE + "/ai/parse-request", json={"text": "I need to see Lumen too"}))["constraints"]
    ok(client.post(BASE + "/constraints", json=lumen))
    impossible = generate(client)
    assert impossible["options"] == []
    conflict = next(d for d in impossible["diagnostics"] if d["code"] == "requirement_conflict")
    assert "Lumen" in conflict["message"] and "Vale" in conflict["message"] and conflict["suggestion"]
    assert {conflict["artist_id"], conflict["related_artist_id"]} == {LUMEN, VALE}
    assert impossible["diagnostics"][-1]["code"] == "no_feasible_schedule"
    # Nothing was dropped or applied: the confirmed inputs and the applied plan are unchanged.
    assert len(ok(client.get(BASE + "/constraints"))) == 3
    assert ok(client.get(schedule_path)) == reopened
    assert ok(client.get(BASE + "/schedule-options", params={"include_diagnostics": True})) == impossible


def test_inputs_are_scoped_to_their_owner(env):
    login, llm, db_path = env
    alex = login(ALEX)
    mine = ok(alex.post(BASE + "/constraints", json={"user_id": ALEX, "type": "required_artist",
                                                     "parameters_json": json.dumps({"artist_id": NOVA})}))
    sam = login(SAM)
    for owner in (ALEX, None):
        attempt = sam.post(BASE + "/constraints", json={"user_id": owner, "type": "excluded_artist",
                                                        "parameters_json": json.dumps({"artist_id": NOVA})})
        assert attempt.status_code == 403
    assert sam.delete(f"{BASE}/constraints/{mine['id']}").status_code == 403
    assert sam.post(BASE + "/constraints", json={"user_id": SAM, "type": "required_artist", "replaces_id": mine["id"],
                                                 "parameters_json": json.dumps({"artist_id": ECHO})}).status_code == 403
    # Sam's own request only affects Sam.
    llm.drafts = [{"type": "excluded_artist", "artist": "Nova"}]
    parsed, = ok(sam.post(BASE + "/ai/parse-request", json={"text": "skip Nova"}))["constraints"]
    assert parsed["user_id"] == SAM
    ok(sam.post(BASE + "/constraints", json=parsed))
    option = generate(sam)["options"][0]
    assert SETS[NOVA][0] in details(option)["assignments"][ALEX]
    assert SETS[NOVA][0] not in details(option)["assignments"][SAM]
    assert [c["id"] for c in ok(login(ALEX).get(BASE + "/constraints")) if c["user_id"] == ALEX] == [mine["id"]]


def test_parser_failure_saves_nothing_and_explanations_need_no_llm(env, monkeypatch):
    login, llm, db_path = env
    client = login(ALEX)

    def down(url, **kwargs):
        raise ai.httpx.TimeoutException("slow")
    monkeypatch.setattr(ai.httpx, "post", down)
    assert client.post(BASE + "/ai/parse-request", json={"text": "dinner at 6"}).status_code == 502
    assert ok(client.get(BASE + "/constraints")) == []
    # Change explanations are deterministic, so generation works without any AI provider.
    monkeypatch.delenv("AI_API_KEY")
    option = generate(client)["options"][0]
    assert details(option)["changes"][ALEX]["summary"].startswith("No plan has been applied yet")


def test_suggested_options_pass_the_shared_validator_and_apply(env):
    login, llm, db_path = env
    client = login(ALEX)
    llm.replies = [{"drafts": [{"type": "required_artist", "artist": "Vale"}]},
                   {"tradeoff": 1, "draft": {"type": "excluded_artist", "artist": "Kite"}, "reason": "Fewer walks."}]
    suggested = ok(client.post(BASE + "/ai/suggest-schedules", json={"text": "I want Vale", "walking_minutes": 10}))
    assert suggested["options"]
    for option in suggested["options"]:
        detail = details(option)
        assert SETS[VALE][0] in detail["assignments"][ALEX]
        assert detail["changes"][ALEX]["summary"]
        assert any(r["preview_only"] for r in detail["changes"][ALEX]["requirements"])
    # Applying re-validates against the saved inputs plus the preview requirements.
    ok(client.post(f"{BASE}/schedule-options/{suggested['options'][0]['id']}/apply"))
    assert ok(client.get(BASE + "/constraints")) == []
