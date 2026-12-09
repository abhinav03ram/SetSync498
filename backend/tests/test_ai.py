import json
import httpx
import pytest
from backend import ai
from backend.main import app
from backend.dependencies import current_user
from backend.database import transaction
from backend.seed import seed, uid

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


CLASH = "Misses must-see Nova (Grove, 09:00-10:00) to see Echo instead"


@pytest.fixture
def clash(login, db_path):
    """The organizer also marks Echo must-see. Echo plays during Nova, so the best plan has one tradeoff: CLASH."""
    with transaction(db_path) as db:
        db.execute("UPDATE artist_preferences SET priority='must_see' WHERE user_id=? AND artist_id=?", (CREATOR, ECHO))


def details_of(response):
    return [json.loads(option["details_json"]) for option in response.json()["options"]]


def test_coordinator_proposes_a_constraint_and_the_engine_runs_again(client, login, llm, clash):
    login(MEMBER)
    # The parser finds no request. The best plan has one tradeoff (the organizer's two must-sees clash), so the
    # coordinator is asked, and it answers with a constraint for that member.
    llm.replies = [
        {"drafts": []},
        {"tradeoff": 1, "draft": {"type": "excluded_artist", "artist": "Echo"}},
        {"explanations": ["The organizer gave up Echo."]},
    ]
    response = client.post(SUGGEST, json={"text": "plan our day"})
    assert response.status_code == 200

    # The coordinator is a second role: its own prompt, and the plan's tradeoffs as numbered lines.
    system, message = llm.sent[1]
    assert system["content"] == ai.COORDINATOR_PROMPT
    assert message["content"] == f"Tradeoff 1: {CLASH}"

    # The engine ran again with that constraint, owned by the member who had the tradeoff.
    plans = details_of(response)
    for plan in plans:
        assert {"user_id": CREATOR, "type": "excluded_artist", "parameters": {"artist_id": ECHO}} in plan["constraints_applied"]
    # One of the new plans has no tradeoffs left, so the loop stops without asking the coordinator again.
    assert any(all(member["tradeoffs"] == [] for member in plan["members"]) for plan in plans)
    # The third call is the explainer's.
    assert len(llm.sent) == 3


def test_adjustment_that_does_not_help_is_dropped(client, login, llm, clash):
    login(MEMBER)
    # Asking for more time together does not remove the clash, so the first options are kept.
    llm.replies = [
        {"drafts": []},
        {"tradeoff": 1, "draft": {"type": "togetherness"}},
        {"explanations": []},
    ]
    response = client.post(SUGGEST, json={"text": "plan our day"})
    assert response.status_code == 200
    for details in details_of(response):
        assert details["constraints_applied"] == []
    assert len(llm.sent) == 3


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
        assert "explanation" not in details


# ---------------------------------------------------------------- confirmed constraints -> options the LLM refines

def test_generate_lets_the_coordinator_refine_the_options(client, login, llm, clash):
    login(CREATOR)
    # No text is parsed here: the member already confirmed and saved their constraints, so the first
    # LLM call is the coordinator's. It removes the one tradeoff of the best plan (the clash).
    llm.replies = [
        {"tradeoff": 1, "draft": {"type": "excluded_artist", "artist": "Echo"}},
        {"explanations": ["The organizer gave up Echo."]},
    ]
    response = client.post(f"{OPTIONS}/generate")
    assert response.status_code == 200
    assert llm.sent[0][1]["content"] == f"Tradeoff 1: {CLASH}"
    for plan in details_of(response):
        assert {"user_id": CREATOR, "type": "excluded_artist", "parameters": {"artist_id": ECHO}} in plan["constraints_applied"]


def test_the_llm_explains_every_option(client, login, llm, clash):
    login(CREATOR)
    # The coordinator's constraint does not help, so the engine's two options stay. Then the explainer answers.
    llm.replies = [
        {"tradeoff": 1, "draft": {"type": "togetherness"}},
        {"explanations": ["Balanced covers every must-see.", "This one keeps the group together."]},
    ]
    balanced, together = details_of(client.post(f"{OPTIONS}/generate"))

    # The explainer is a third role: its own prompt, and each plan's summary, constraints and tradeoffs.
    system, message = llm.sent[1]
    assert system["content"] == ai.EXPLAINER_PROMPT
    plan_1 = message["content"].splitlines()[0]
    assert plan_1 == f"Plan 1: {balanced['summary']} Constraints: none. Tradeoffs: {CLASH}."
    # The app shows `explanation` under "Why this plan?": the engine's summary, then the explainer's sentences.
    assert balanced["explanation"] == f"{balanced['summary']} Balanced covers every must-see."
    assert together["explanation"] == f"{together['summary']} This one keeps the group together."


def test_generate_uses_the_apps_walking_allowance(client, login):
    login(CREATOR)
    # Vale starts on the other stage the minute Nova ends: the organizer gets both only when the walk takes no time.
    walk_10 = details_of(client.post(f"{OPTIONS}/generate"))[0]
    walk_0 = details_of(client.post(f"{OPTIONS}/generate?walking_minutes=0"))[0]
    assert walk_0["assumptions"]["walking_minutes_between_stages"] == 0
    assert VALE_SET not in walk_10["assignments"][CREATOR]
    assert VALE_SET in walk_0["assignments"][CREATOR]


def test_objective_is_a_constraint_the_engine_plans_with(client, login):
    login(MEMBER)
    # The selected objective is saved like any other constraint, for the whole group.
    objective = {"user_id": None, "type": "objective", "parameters_json": json.dumps({"strategy": "max_together"})}
    assert client.post(CONSTRAINTS, json=objective).status_code == 200
    assert client.post(CONSTRAINTS, json={**objective, "parameters_json": "{}"}).status_code == 422
    for plan in details_of(client.post(f"{OPTIONS}/generate")):
        assert plan["strategy"] in ("max_together", "alternative")


def test_required_artist_that_cannot_fit_is_explained_instead_of_options(client, login):
    login(MEMBER)
    # Echo plays at the same time as Nova, this member's must-see, so the engine cannot give them both.
    client.post(CONSTRAINTS, json=constraint("required_artist", {"artist_id": ECHO}))
    response = client.post(f"{OPTIONS}/generate")
    assert response.status_code == 422
    assert "Your request cannot be met" in response.json()["message"]
    assert "Echo (Canopy, 09:00-10:00) to see Nova instead" in response.json()["message"]


def test_required_artists_are_checked_for_every_member(client, login):
    login(CREATOR)
    # Another member requires two artists who play at the same time: nobody is given options that leave one out.
    client.post(CONSTRAINTS, json=constraint("required_artist", {"artist_id": NOVA}))
    client.post(CONSTRAINTS, json=constraint("required_artist", {"artist_id": ECHO}))
    response = client.post(f"{OPTIONS}/generate")
    assert response.status_code == 422
    assert "Your request cannot be met: Misses must-see" in response.json()["message"]


def test_group_wide_required_artists_are_checked(client, login):
    login(CREATOR)
    # A constraint with no owner is the whole group's, so every member needs both sets.
    for artist in (NOVA, ECHO):
        client.post(CONSTRAINTS, json={**constraint("required_artist", {"artist_id": artist}), "user_id": None})
    assert client.post(f"{OPTIONS}/generate").status_code == 422


def test_option_that_misses_a_required_artist_is_replaced(client, login):
    login(CREATOR)
    # The third member requires Echo. Staying together would cost them Echo, so that plan is left out
    # and the engine adds another schedule that gives them Echo.
    client.post(CONSTRAINTS, json={**constraint("required_artist", {"artist_id": ECHO}), "user_id": uid(3)})
    response = client.post(f"{OPTIONS}/generate")
    assert response.status_code == 200
    assert [option["option_type"] for option in response.json()["options"]] == ["balanced", "alternative"]
    for plan in details_of(response):
        assert ECHO_SET in plan["assignments"][uid(3)]


def test_coordinator_cannot_cancel_a_required_artist(client, login, llm, clash):
    login(CREATOR)
    # The organizer required Echo. The coordinator proposes that they give up Echo, which is not kept.
    client.post(CONSTRAINTS, json={**constraint("required_artist", {"artist_id": ECHO}), "user_id": CREATOR})
    llm.replies = [
        {"tradeoff": 1, "draft": {"type": "excluded_artist", "artist": "Echo"}},
        {"explanations": []},
    ]
    response = client.post(f"{OPTIONS}/generate")
    assert response.status_code == 200
    for plan in details_of(response):
        assert [c["type"] for c in plan["constraints_applied"]] == ["required_artist"]
        assert ECHO_SET in plan["assignments"][CREATOR]


def test_break_that_cannot_fit_is_explained_instead_of_options(client, login):
    login(MEMBER)
    # A 30-minute break does not fit in a 10-minute window, so the engine cannot apply the constraint.
    window = {"label": "dinner", "duration_minutes": 30, "start": "2026-11-12T12:00:00+00:00", "end": "2026-11-12T12:10:00+00:00"}
    client.post(CONSTRAINTS, json=constraint("break", window))
    response = client.post(f"{OPTIONS}/generate")
    assert response.status_code == 422
    assert "Your request cannot be met: Ignored break constraint" in response.json()["message"]


def test_break_with_no_room_is_explained_instead_of_options(client, login):
    login(MEMBER)
    # A meetup fills the whole 15 minutes the break may use, so the engine finds no room for the break.
    client.post(CONSTRAINTS, json=constraint("meetup", {"location": "Gate", "time": "2026-11-12T12:00:00+00:00"}))
    window = {"label": "dinner", "duration_minutes": 15, "start": "2026-11-12T12:00:00+00:00", "end": "2026-11-12T12:15:00+00:00"}
    client.post(CONSTRAINTS, json=constraint("break", window))
    response = client.post(f"{OPTIONS}/generate")
    assert response.status_code == 422
    assert "Your request cannot be met: No room for dinner break between 07:00 and 07:15." in response.json()["message"]


# ---------------------------------------------------------------- conflict explanation

def explain(client, performance_ids):
    return client.post(EXPLAIN, json={"performance_ids": performance_ids})


def test_explain_overlap_without_an_alternative(client, login):
    login(MEMBER)
    response = explain(client, [NOVA_SET, ECHO_SET])
    assert response.status_code == 200
    text = response.json()["explanation"]
    # Seeded sets start at 14:00 UTC, which is 09:00 at the (Detroit) festival.
    assert "Echo (Canopy, 09:00-10:00) and Nova (Grove, 09:00-10:00) overlap by 60 min." in text
    # Nothing else plays during that hour, so the explanation says there is no alternative.
    assert "If you keep Nova, no other set fits in place of Echo." in text
    assert "If you keep Echo, no other set fits in place of Nova." in text


def test_explain_overlap_recommends_a_later_set(client, login, db_path):
    # An extra Lumen set that overlaps Nova's; Lumen's regular set comes right after Nova on the same stage.
    extra_set = uid(47)
    with transaction(db_path) as db:
        db.execute("INSERT INTO performances(id,festival_id,artist_id,stage_id,start_time,end_time) VALUES (?,?,?,?,?,?)", (extra_set, uid(10), LUMEN, GROVE, "2026-11-12T14:30:00+00:00", "2026-11-12T15:30:00+00:00"))
    login(MEMBER)
    text = explain(client, [NOVA_SET, extra_set]).json()["explanation"]
    assert "Nova (Grove, 09:00-10:00) and Lumen (Grove, 09:30-10:30) overlap by 30 min." in text
    assert "To keep Nova, you could swap Lumen for Lumen (Grove, 10:00-11:00)." in text


def test_explain_stage_change_recommends_an_alternative(client, login):
    login(MEMBER)
    text = explain(client, [VALE_SET, NOVA_SET]).json()["explanation"]
    assert "Nova (Grove, 09:00-10:00) and Vale (Canopy, 10:00-11:00) are 0 min apart on different stages, and the walk takes 10 min." in text
    # Lumen plays on Nova's stage during Vale's hour, so swapping Vale for it needs no walk.
    assert "To keep Nova, you could swap Vale for Lumen (Grove, 10:00-11:00)." in text
    # The only other set during Nova's hour is Echo, which this member marked skip.
    assert "If you keep Vale, no other set fits in place of Nova." in text


def test_recommendation_fits_the_rest_of_the_plan(client, login):
    login(CREATOR)
    # Lumen and Harbor are too far apart. Vale plays during Lumen on Harbor's stage, but Nova, also chosen, ends
    # on the other stage the minute Vale starts, so Vale is not recommended.
    text = explain(client, [NOVA_SET, LUMEN_SET, uid(45)]).json()["explanation"]
    assert "If you keep Harbor, no other set fits in place of Lumen." in text
    # Without Nova in the plan, Vale is the recommendation.
    text = explain(client, [LUMEN_SET, uid(45)]).json()["explanation"]
    assert "To keep Harbor, you could swap Lumen for Vale (Canopy, 10:00-11:00)." in text


def test_explain_no_conflict(client, login):
    login(MEMBER)
    # Same stage, back to back: nothing to explain and nothing to recommend.
    text = explain(client, [NOVA_SET, LUMEN_SET]).json()["explanation"]
    assert text == "No conflicts found: these performances don't overlap and leave enough time to walk between stages."


def test_explain_uses_the_apps_walking_allowance(client, login):
    login(MEMBER)
    # Vale starts on another stage the minute Nova ends: a conflict for a 10-minute walk, none when no walk is needed.
    response = client.post(EXPLAIN, json={"performance_ids": [VALE_SET, NOVA_SET], "walking_minutes": 0})
    assert response.json()["explanation"].startswith("No conflicts found")


def test_ai_routes_require_membership(client, login, llm):
    login(OUTSIDER)
    assert client.get(CONSTRAINTS).status_code == 403
    assert client.post(PARSE, json={"text": "must see Nova"}).status_code == 403
    assert client.post(SUGGEST, json={"text": "must see Nova"}).status_code == 403
    assert explain(client, [NOVA_SET]).status_code == 403
    assert llm.headers is None
