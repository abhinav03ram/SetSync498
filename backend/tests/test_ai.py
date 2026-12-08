import json
from datetime import datetime, timedelta

import httpx
import pytest
from backend import ai
from backend.ai_explain import explain_changes
from backend.main import app
from backend.dependencies import current_user
from backend.database import transaction
from backend.seed import seed, uid
from backend.scheduling_engine import generate_schedule_options

GROUP = uid(50)
CREATOR, MEMBER, OUTSIDER = uid(1), uid(2), uid(99)
NOVA, ECHO, LUMEN, KESTREL, GROVE = uid(30), uid(31), uid(32), uid(34), uid(20)
NOVA_SET, ECHO_SET, LUMEN_SET, VALE_SET = uid(40), uid(41), uid(42), uid(43)
CONSTRAINTS = f"/api/v1/groups/{GROUP}/constraints"
PARSE = f"/api/v1/groups/{GROUP}/ai/parse-request"
SUGGEST = f"/api/v1/groups/{GROUP}/ai/suggest-schedules"
EXPLAIN = f"/api/v1/groups/{GROUP}/ai/explain-conflict"
OPTIONS = f"/api/v1/groups/{GROUP}/schedule-options"


@pytest.fixture
def login(client, db_path):
    seed(db_path)

    def as_user(user_id):
        app.dependency_overrides[current_user] = lambda: {"id": user_id}

    yield as_user
    app.dependency_overrides.clear()


class FakeLLM:
    """Stands in for the chat API and remembers what it was sent.

    It gives the queued `replies` first, one per call, and after that the `drafts` a test sets.
    """

    def __init__(self):
        self.drafts = []
        self.replies = []
        self.headers = None
        self.sent = []

    def __call__(self, url, **kwargs):
        self.headers = kwargs["headers"]
        # Each call's messages: [system prompt, user message].
        self.sent.append(kwargs["json"]["messages"])
        reply = {"drafts": self.drafts}
        if self.replies:
            reply = self.replies.pop(0)
        content = json.dumps(reply)
        body = {"choices": [{"message": {"content": content}}]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))


@pytest.fixture
def llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setenv("AI_API_KEY", "test-key")
    monkeypatch.setattr(ai.httpx, "post", fake)
    return fake


def constraint(constraint_type, params):
    return {"user_id": MEMBER, "type": constraint_type, "parameters_json": json.dumps(params)}


# ---------------------------------------------------------------- constraints: create, list, delete

def test_create_list_and_delete_constraint(client, login):
    login(MEMBER)
    response = client.post(CONSTRAINTS, json=constraint("required_artist", {"artist_id": NOVA}))
    assert response.status_code == 200
    created = response.json()
    assert created["group_id"] == GROUP and created["user_id"] == MEMBER
    assert json.loads(created["parameters_json"]) == {"artist_id": NOVA}

    listed = client.get(CONSTRAINTS).json()
    assert [c["id"] for c in listed] == [created["id"]]

    response = client.delete(f"{CONSTRAINTS}/{created['id']}")
    assert response.status_code == 200
    assert response.json() is None
    assert client.get(CONSTRAINTS).json() == []


@pytest.mark.parametrize("constraint_type,params", [
    ("teleport", {}),
    ("required_artist", {"artist": "Nova"}),
    ("break", {"start": "2026-11-12T18:00:00-05:00", "end": "2026-11-12T20:00:00-05:00"}),
])
def test_invalid_constraints_rejected(client, login, constraint_type, params):
    login(MEMBER)
    response = client.post(CONSTRAINTS, json=constraint(constraint_type, params))
    assert response.status_code == 422
    assert client.get(CONSTRAINTS).json() == []


# ---------------------------------------------------------------- natural language -> constraints to confirm

def test_parse_grounds_drafts_then_user_saves_them(client, login, llm):
    llm.drafts = [
        {"type": "required_artist", "artist": "nova"},
        {"type": "preferred_stage", "stage": "Grove"},
        {"type": "break", "label": "dinner", "duration_minutes": 30, "start": "18:00", "end": "20:00"},
        {"type": "time_window", "start": None, "end": "21:00"},
    ]
    login(MEMBER)
    response = client.post(PARSE, json={"text": "catch Nova near Grove, dinner between 6 and 8, out by nine"})
    assert response.status_code == 200
    body = response.json()
    assert llm.headers["Authorization"] == "Bearer test-key"
    assert body["explanation"].startswith("Understood: required_artist")
    assert all(c["user_id"] == MEMBER for c in body["constraints"])

    # Names became ids from the database; clock times became timestamps on the festival's day.
    found = {c["type"]: json.loads(c["parameters_json"]) for c in body["constraints"]}
    assert found["required_artist"] == {"artist_id": NOVA}
    assert found["preferred_stage"] == {"stage_id": GROVE}
    # The demo festival is in America/Detroit (UTC-5 in November): "18:00" is 6 pm there.
    assert found["break"] == {"label": "dinner", "duration_minutes": 30, "start": "2026-11-12T18:00:00-05:00", "end": "2026-11-12T20:00:00-05:00"}
    assert found["time_window"] == {"end": "2026-11-12T21:00:00-05:00"}

    # Parsing saves nothing; the user confirms by posting each constraint back.
    assert client.get(CONSTRAINTS).json() == []
    for item in body["constraints"]:
        assert client.post(CONSTRAINTS, json=item).status_code == 200
    assert len(client.get(CONSTRAINTS).json()) == 4


def test_confirm_generate_apply_and_regenerate_with_current_inputs(client, login, llm, db_path):
    login(CREATOR)
    # A controlled two-set lineup with 40 minutes between stages: 10 walking and 30 resting.
    with transaction(db_path) as db:
        db.execute("DELETE FROM artist_preferences WHERE group_id=?", (GROUP,))
        db.execute("DELETE FROM group_members WHERE group_id=? AND user_id<>?", (GROUP, CREATOR))
        db.execute("DELETE FROM performances WHERE festival_id=? AND id NOT IN (?,?)", (uid(10), NOVA_SET, ECHO_SET))
        db.executemany("UPDATE performances SET start_time=?, end_time=? WHERE id=?", [
            ("2026-11-12T18:00:00+00:00", "2026-11-12T19:00:00+00:00", NOVA_SET),
            ("2026-11-12T19:40:00+00:00", "2026-11-12T20:40:00+00:00", ECHO_SET),
        ])
    prefix = f"/api/v1/groups/{GROUP}"
    llm.drafts = [
        {"type": "required_artist", "artist": "Nova"},
        {"type": "break", "label": "Rest", "start": "14:00", "end": "14:40", "duration_minutes": 30},
    ]
    parsed = client.post(PARSE, json={"text": "See Nova and rest for thirty minutes after the set"})
    assert parsed.status_code == 200, parsed.text
    assert client.get(CONSTRAINTS).json() == []
    for draft in parsed.json()["constraints"]:
        assert client.post(CONSTRAINTS, json=draft).status_code == 200

    def set_echo(priority):
        assert client.put(f"{prefix}/preferences/{ECHO}", json={"priority": priority}).status_code == 200

    def generate(walking_minutes=10):
        response = client.post(f"{OPTIONS}/generate", json={
            "objective": "max_must_sees", "walking_minutes": walking_minutes,
        })
        assert response.status_code == 200, response.text
        return response.json()

    set_echo("must_see")
    longer_walk = generate(walking_minutes=71)["options"]
    assert longer_walk
    for option in longer_walk:
        detail = json.loads(option["details_json"])
        assert detail["assumptions"]["walking_minutes_between_stages"] == 71
        assert ECHO_SET not in detail["assignments"][CREATOR]
    first = generate()
    options = first["options"]
    assert len(options) >= 2
    assert [option["score"] for option in options] == sorted((option["score"] for option in options), reverse=True)
    assert options[0]["score"] > options[1]["score"]
    assert client.get(OPTIONS).json() == options
    assert client.get(OPTIONS, params={"include_diagnostics": True}).json() == first
    for option in options:
        detail = json.loads(option["details_json"])
        assert NOVA_SET in detail["assignments"][CREATOR]
        assert any(item["item_type"] == "break" for item in detail["items"])
    applied = client.post(f"{OPTIONS}/{options[0]['id']}/apply")
    assert applied.status_code == 200, applied.text
    schedule_path = f"{prefix}/schedules/{applied.json()['id']}"
    original = client.get(schedule_path).json()
    rest, = (item for item in original["items"] if item["item_type"] == "break")
    assert rest["break_name"] == "Rest"
    sets = {item["performance_id"]: item for item in original["items"] if item["item_type"] == "performance"}
    assert set(sets) == {NOVA_SET, ECHO_SET}
    rest_start, rest_end = (datetime.fromisoformat(rest[key]) for key in ("start_time", "end_time"))
    nova_end = datetime.fromisoformat(sets[NOVA_SET]["end_time"])
    echo_start = datetime.fromisoformat(sets[ECHO_SET]["start_time"])
    assert nova_end <= rest_start < rest_end <= echo_start
    assert rest_end - rest_start == timedelta(minutes=30)
    assert max(rest_start - nova_end, echo_start - rest_end) >= timedelta(minutes=10)

    set_echo("skip")
    assert client.get(OPTIONS).json() == []
    assert client.post(f"{OPTIONS}/{options[0]['id']}/apply").status_code == 409
    refreshed = generate()
    assert ECHO_SET not in json.loads(refreshed["options"][0]["details_json"])["assignments"][CREATOR]
    assert client.get(schedule_path).json() == original

    assert client.post(CONSTRAINTS, json={
        "user_id": CREATOR, "type": "excluded_artist", "parameters_json": json.dumps({"artist_id": ECHO}),
    }).status_code == 200
    only = generate()
    assert len(only["options"]) == 1
    assert any(problem["code"] == "no_distinct_alternative" for problem in only["diagnostics"])
    assert client.get(OPTIONS, params={"include_diagnostics": True}).json() == only

    assert client.post(CONSTRAINTS, json={
        "user_id": CREATOR, "type": "excluded_artist", "parameters_json": json.dumps({"artist_id": NOVA}),
    }).status_code == 200
    impossible = generate()
    assert impossible["options"] == []
    assert any("Nova" in problem["message"] for problem in impossible["diagnostics"])
    assert client.get(OPTIONS, params={"include_diagnostics": True}).json() == impossible
    assert client.get(schedule_path).json() == original

def test_parse_unknown_artist_or_nothing_found(client, login, llm):
    login(MEMBER)
    llm.drafts = [{"type": "required_artist", "artist": "Taylor Swift"}]
    response = client.post(PARSE, json={"text": "must see Taylor Swift"})
    assert response.status_code == 422
    assert "Unknown artist 'Taylor Swift'" in response.json()["message"]
    # The LLM was asked twice: once for the request, once to correct its rejected answer.
    assert len(llm.sent) == 2

    llm.drafts = []
    assert client.post(PARSE, json={"text": "make it fun"}).status_code == 422


def test_parse_break_window_that_ends_after_midnight(client, login, llm):
    login(MEMBER)
    llm.drafts = [{"type": "break", "start": "23:30", "end": "01:00", "duration_minutes": 30}]
    response = client.post(PARSE, json={"text": "Take a half-hour break between 11:30 pm and 1 am"})
    assert response.status_code == 200, response.text
    parsed, = response.json()["constraints"]
    params = json.loads(parsed["parameters_json"])
    assert params["start"] == "2026-11-12T23:30:00-05:00"
    assert params["end"] == "2026-11-13T01:00:00-05:00"


def test_parser_is_told_the_festivals_names(client, login, llm):
    login(MEMBER)
    llm.drafts = [{"type": "togetherness"}]
    assert client.post(PARSE, json={"text": "keep us together"}).status_code == 200
    # Context: the user message carries the lineup's artist and stage names next to the request.
    message = llm.sent[0][1]["content"]
    assert "nova" in message and "mira sol" in message and "grove" in message
    assert "keep us together" in message


def test_parser_corrects_a_rejected_answer(client, login, llm):
    login(MEMBER)
    # The first answer names an artist the lineup does not have; the second answer fixes it.
    llm.replies = [
        {"drafts": [{"type": "required_artist", "artist": "Nova Band"}]},
        {"drafts": [{"type": "required_artist", "artist": "Nova"}]},
    ]
    response = client.post(PARSE, json={"text": "must see the Nova band"})
    assert response.status_code == 200
    assert json.loads(response.json()["constraints"][0]["parameters_json"]) == {"artist_id": NOVA}
    # Self-correction: the second call tells the LLM why its first answer was rejected.
    assert len(llm.sent) == 2
    assert "Unknown artist 'Nova Band' at this festival" in llm.sent[1][1]["content"]


def test_llm_failure_is_a_provider_error(client, login, llm, monkeypatch, db_path):
    login(MEMBER)

    # A provider that does not answer: no parsed constraints and no schedule options.
    def timeout(url, **kwargs):
        raise httpx.TimeoutException("slow")
    monkeypatch.setattr(ai.httpx, "post", timeout)
    assert client.post(PARSE, json={"text": "must see Nova"}).status_code == 502
    assert client.post(SUGGEST, json={"text": "must see Nova"}).status_code == 502
    with transaction(db_path) as db:
        assert db.execute("SELECT COUNT(*) FROM schedule_options").fetchone()[0] == 0

    # No key configured: a clear error instead of a call that cannot succeed.
    monkeypatch.delenv("AI_API_KEY")
    response = client.post(PARSE, json={"text": "must see Nova"})
    assert response.status_code == 502
    assert "AI_API_KEY" in response.json()["message"]


# ---------------------------------------------------------------- natural language -> schedule options

def test_suggest_uses_saved_and_typed_constraints(client, login, llm, db_path):
    login(MEMBER)
    client.post(CONSTRAINTS, json=constraint("excluded_artist", {"artist_id": KESTREL}))
    llm.drafts = [{"type": "required_artist", "artist": "Mira Sol"}]

    response = client.post(SUGGEST, json={"text": "I have to see Mira Sol"})
    assert response.status_code == 200
    options = response.json()["options"]
    assert len(options) >= 1

    # The real engine ran with the saved constraint and the typed one.
    details = json.loads(options[0]["details_json"])
    assert [c["type"] for c in details["constraints_applied"]] == ["excluded_artist", "required_artist"]
    assert uid(44) not in details["assignments"][MEMBER]  # Kestrel's set
    assert uid(46) in details["assignments"][MEMBER]  # Mira Sol's set

    # The options are stored so one can be applied; the typed constraint is not saved.
    with transaction(db_path) as db:
        stored = {row["id"] for row in db.execute("SELECT id FROM schedule_options")}
    assert stored == {o["id"] for o in options}
    assert [c["type"] for c in client.get(CONSTRAINTS).json()] == ["excluded_artist"]


LATE_TO_VALE = "Arrives 10 min late to Vale (Canopy, 10:00-11:00) after walking from another stage"


def details_of(response):
    return [json.loads(option["details_json"]) for option in response.json()["options"]]


def test_coordinator_proposes_a_constraint_and_the_engine_runs_again(client, login, llm):
    login(MEMBER)
    # The parser finds no request. The best plan has one tradeoff (the organizer is late to Vale), so the
    # coordinator is asked, and it answers with a constraint for that member.
    llm.replies = [
        {"drafts": []},
        {"tradeoff": 1, "draft": {"type": "max_walking_time", "max_minutes": 0}, "reason": "Staying at one stage means nobody is late."},
    ]
    response = client.post(SUGGEST, json={"text": "plan our day"})
    assert response.status_code == 200

    # The coordinator is a second role: its own prompt, and the plan's tradeoffs as numbered lines.
    system, message = llm.sent[1]
    assert system["content"] == ai.COORDINATOR_PROMPT
    assert message["content"] == f"Tradeoff 1: {LATE_TO_VALE}"

    # The engine ran again with that constraint, owned by the member who had the tradeoff.
    adjusted = [details for details in details_of(response) if "ai_adjustment" in details]
    assert len(adjusted) == 1
    plan = adjusted[0]
    assert {"user_id": CREATOR, "type": "max_walking_time", "parameters": {"max_minutes": 0}} in plan["constraints_applied"]
    # The new plan has no tradeoffs left, and its explanation carries the coordinator's reason.
    assert all(member["tradeoffs"] == [] for member in plan["members"])
    assert plan["explanation"].startswith(f"AI adjusted this plan: Staying at one stage means nobody is late. {plan['summary']}")
    # The coordinator's constraint is a preview: it is marked as such and was never saved.
    organizer = plan["changes"][CREATOR]["requirements"]
    assert {"type": "max_walking_time", "text": "No walk is longer than 0 min.", "hard": True, "preview_only": True} in organizer
    assert client.get(CONSTRAINTS).json() == []
    # With nothing left to fix, the loop stops without asking the coordinator again.
    assert len(llm.sent) == 2


def test_adjustment_that_does_not_help_is_dropped(client, login, llm):
    login(MEMBER)
    # Asking for more time together does not remove the late arrival, so the first options are kept.
    llm.replies = [
        {"drafts": []},
        {"tradeoff": 1, "draft": {"type": "togetherness"}, "reason": "Stay together."},
    ]
    response = client.post(SUGGEST, json={"text": "plan our day"})
    assert response.status_code == 200
    for details in details_of(response):
        assert details["constraints_applied"] == []
        assert "ai_adjustment" not in details
    assert len(llm.sent) == 2


def test_coordinator_failure_still_returns_the_options(client, login, llm, monkeypatch):
    login(MEMBER)

    # The provider answers the parser, then stops answering before the coordinator's turn.
    def parser_then_timeout(url, **kwargs):
        if llm.sent:
            raise httpx.TimeoutException("slow")
        return llm(url, **kwargs)
    monkeypatch.setattr(ai.httpx, "post", parser_then_timeout)

    response = client.post(SUGGEST, json={"text": "plan our day"})
    assert response.status_code == 200
    # Fallback: the options come back as the engine first made them.
    options = details_of(response)
    assert len(options) == 2
    for details in options:
        assert details["constraints_applied"] == []
        assert "ai_adjustment" not in details


# ---------------------------------------------------------------- what a generated option changes

def explained_options(db_path):
    """Options for the saved constraints, explained for MEMBER the way both generate routes do it."""
    with transaction(db_path) as db:
        options = generate_schedule_options(GROUP, db=db)
        options = explain_changes(db, GROUP, MEMBER, options)
    return [json.loads(option.details_json) for option in options]


def test_option_explains_what_changes_on_my_schedule(client, login, db_path):
    # The organizer applies the first option, so this member's schedule is Nova, Lumen, Kestrel, Mira Sol.
    login(CREATOR)
    first = client.post(f"{OPTIONS}/generate").json()["options"][0]
    assert client.post(f"{OPTIONS}/{first['id']}/apply").status_code == 200

    # The member confirms a new constraint; the options generated next say what they change for this member.
    login(MEMBER)
    client.post(CONSTRAINTS, json=constraint("excluded_artist", {"artist_id": KESTREL}))
    balanced, together = explained_options(db_path)
    assert balanced["explanation"].startswith(balanced["summary"])
    assert "Compared with the applied group plan, this plan removes Kestrel (Grove, 11:00-12:00) (excluded artist)." in balanced["explanation"]
    mine = balanced["changes"][MEMBER]
    assert mine["baseline"] == "applied_plan"
    assert [(v["performance_id"], v["reason"]) for v in mine["removed"]] == [(uid(44), "excluded artist")]
    assert mine["added"] == mine["replaced"] == mine["adjusted"] == []
    assert {"type": "excluded_artist", "text": "Avoids Kestrel, as requested.", "hard": True, "preview_only": False} in mine["requirements"]

    # A set that keeps its slot but moves to another stage is a replacement, not an add and a drop.
    pairs = [(r["removed"]["artist_name"], r["added"]["artist_name"]) for r in together["changes"][MEMBER]["replaced"]]
    assert pairs == [("Lumen", "Vale"), ("Kestrel", "Harbor")]
    # Mira Sol stays, but the walk from Canopy makes the member arrive later: an attendance change.
    mira, = together["changes"][MEMBER]["adjusted"]
    assert (mira["artist_name"], mira["before"]["text"], mira["after"]["text"]) == ("Mira Sol", "12:00-13:00", "12:10-13:00")
    assert mira["reason"] == "after the 10-minute walk from Canopy"
    # Every member gets an entry, so the explanation survives a reload by anyone in the group.
    assert set(together["changes"]) == {uid(1), uid(2), uid(3), uid(4)}


def test_option_without_a_current_schedule_is_a_first_plan(client, login, db_path):
    login(MEMBER)
    balanced = explained_options(db_path)[0]
    mine = balanced["changes"][MEMBER]
    assert mine["baseline"] == "none" and mine["added"] == [] and mine["removed"] == []
    assert "No plan has been applied yet, so this is a first plan with 4 sets." in balanced["explanation"]


def test_required_artist_outranks_an_overlapping_soft_must_see(client, login, db_path):
    login(MEMBER)
    # Echo is required. Nova is a soft must-see and can be missed.
    client.post(CONSTRAINTS, json=constraint("required_artist", {"artist_id": ECHO}))
    options = explained_options(db_path)
    assert options
    for details in options:
        assert ECHO_SET in details["assignments"][MEMBER]
        assert NOVA_SET not in details["assignments"][MEMBER]


# ---------------------------------------------------------------- conflict explanation

def explain(client, performance_ids):
    return client.post(EXPLAIN, json={"performance_ids": performance_ids})


def test_explain_overlap_without_an_alternative(client, login):
    login(MEMBER)
    response = explain(client, [NOVA_SET, ECHO_SET])
    assert response.status_code == 200
    body = response.json()
    assert body["schedule_source"] == "selected_performances"
    conflict, = body["conflicts"]
    assert conflict["type"] == "overlap" and conflict["overlap_minutes"] == 60
    # Seeded sets start at 14:00 UTC, which is 09:00 at the (Detroit) festival.
    assert conflict["message"] == "Echo at Canopy (09:00-10:00) and Nova at Grove (09:00-10:00) overlap for 60 min."
    # Half of each set plus the walk does not fit, and nothing else plays then: no alternative.
    assert conflict["recommendations"] == []
    assert conflict["no_alternative_reason"].startswith("No suitable alternative")
    assert body["explanation"].splitlines() == [conflict["message"], conflict["no_alternative_reason"]]


def test_explain_overlap_recommends_a_later_set(client, login, db_path):
    # An extra Lumen set that overlaps Nova's; Lumen's regular set comes right after Nova on the same stage.
    extra_set = uid(47)
    with transaction(db_path) as db:
        db.execute("INSERT INTO performances(id,festival_id,artist_id,stage_id,start_time,end_time) VALUES (?,?,?,?,?,?)", (extra_set, uid(10), LUMEN, GROVE, "2026-11-12T14:30:00+00:00", "2026-11-12T15:30:00+00:00"))
    login(MEMBER)
    conflict, = explain(client, [NOVA_SET, extra_set]).json()["conflicts"]
    assert conflict["message"] == "Nova at Grove (09:00-10:00) and Lumen at Grove (09:30-10:30) overlap for 30 min."
    found = {r["kind"]: r for r in conflict["recommendations"]}
    # Same stage, so no walk: either partial attendance keeps both sets.
    assert found["leave_earlier"]["message"].startswith("Leave Nova at 09:30 instead of 10:00.")
    assert found["arrive_later"]["message"] == "Arrive at Lumen at 10:00 instead of 09:30, after Nova ends."
    # Lumen's other set is an alternative time for the same artist.
    later = found["other_set_same_artist"]
    assert later["message"] == "See Lumen at Grove, 10:00-11:00 instead, and keep Nova."
    assert later["changes"][0]["performance_id"] == LUMEN_SET and later["changes"][0]["replaced_performance_id"] == extra_set


def test_explain_stage_change_recommends_an_alternative(client, login):
    login(MEMBER)
    conflict, = explain(client, [VALE_SET, NOVA_SET]).json()["conflicts"]
    assert conflict["type"] == "walking"
    assert (conflict["available_minutes"], conflict["required_walk_minutes"], conflict["shortfall_minutes"]) == (0, 10, 10)
    assert conflict["message"] == ("You leave Nova at Grove at 10:00, and Vale at Canopy starts at 10:00. "
                                   "That leaves 0 min to walk, but the walk takes 10 min (10 min short).")
    messages = [r["message"] for r in conflict["recommendations"]]
    assert "Arrive at Vale at 10:10 instead of 10:00, after the 10-minute walk from Grove." in messages
    assert "Leave Nova at 09:50 instead of 10:00. That leaves the 10-minute walk to Canopy for Vale at 10:00." in messages
    # Lumen plays on Nova's stage during Vale's hour, so swapping Vale for it needs no walk.
    assert "Keep Nova and swap Vale for Lumen (Grove, 10:00-11:00, interested)." in messages
    # Echo, the only other set during Nova's hour, is marked skip by this member and is not offered.
    assert not any("Echo" in message for message in messages)


def test_explain_no_conflict(client, login):
    login(MEMBER)
    # Same stage, back to back: nothing to explain and nothing to recommend.
    body = explain(client, [NOVA_SET, LUMEN_SET]).json()
    assert body["explanation"] == "No conflicts found: these performances don't overlap and need no walk between stages."
    assert body["conflicts"] == []


def test_ai_routes_require_membership(client, login, llm):
    login(OUTSIDER)
    assert client.get(CONSTRAINTS).status_code == 403
    assert client.post(PARSE, json={"text": "must see Nova"}).status_code == 403
    assert client.post(SUGGEST, json={"text": "must see Nova"}).status_code == 403
    assert explain(client, [NOVA_SET]).status_code == 403
    assert llm.headers is None
