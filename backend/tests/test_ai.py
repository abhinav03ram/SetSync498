import json
from uuid import uuid4
import httpx
import pytest
from backend import ai, ai_llm, scheduling
from backend.main import app
from backend.models import ScheduleOption
from backend.dependencies import current_user
from backend.database import transaction
from backend.ai_scheduling import get_scheduling_engine
from backend.seed import seed, uid

GROUP = uid(50)
CREATOR, MEMBER, OUTSIDER = uid(1), uid(2), uid(99)
NOVA, KESTREL, GROVE = uid(30), uid(34), uid(20)
CONSTRAINTS = f"/api/v1/groups/{GROUP}/constraints"


@pytest.fixture
def login(client, db_path, monkeypatch):
    seed(db_path)
    # Tests use the demo parser unless they set a fake key themselves.
    monkeypatch.delenv("AI_API_KEY", raising=False)

    def as_user(user_id):
        app.dependency_overrides[current_user] = lambda: {"id": user_id}

    yield as_user
    app.dependency_overrides.clear()


def constraint(constraint_type, params, user_id=MEMBER):
    return {"user_id": user_id, "type": constraint_type, "parameters_json": json.dumps(params)}


def test_routes_registered(client):
    paths = client.get("/openapi.json").json()["paths"]
    for route in ai.router.routes:
        assert route.path in paths


def test_create_and_list_constraint(client, login):
    login(MEMBER)
    response = client.post(CONSTRAINTS, json=constraint("required_artist", {"artist_id": NOVA}))
    assert response.status_code == 200
    created = response.json()
    assert created["group_id"] == GROUP and created["user_id"] == MEMBER
    assert json.loads(created["parameters_json"]) == {"artist_id": NOVA}

    listed = client.get(CONSTRAINTS).json()
    assert [c["id"] for c in listed] == [created["id"]]


def test_parameters_are_normalized(client, login):
    login(MEMBER)
    params = {"start": "2026-11-12T18:00:00+00:00", "end": "2026-11-12T20:00:00+00:00", "duration_minutes": 30, "label": "dinner"}
    response = client.post(CONSTRAINTS, json=constraint("break", params))
    assert response.status_code == 200
    stored = json.loads(response.json()["parameters_json"])
    assert stored["duration_minutes"] == 30
    assert stored["start"].startswith("2026-11-12T18:00:00")


@pytest.mark.parametrize("constraint_type,params", [
    ("teleport", {}),
    ("required_artist", {"artist_id": uid(12345)}),
    ("required_artist", {"artist": "Nova"}),
    ("preferred_stage", {"stage_id": uid(777)}),
    ("break", {"start": "2026-11-12T18:00:00", "end": "2026-11-12T20:00:00", "duration_minutes": 30}),
    ("break", {"start": "2026-11-12T18:00:00Z", "end": "2026-11-12T18:20:00Z", "duration_minutes": 30}),
    ("time_window", {}),
    ("time_window", {"end": "2026-12-25T21:00:00Z"}),
    ("max_walking_time", {"max_minutes": 0}),
])
def test_invalid_constraints_rejected(client, login, constraint_type, params):
    login(MEMBER)
    response = client.post(CONSTRAINTS, json=constraint(constraint_type, params))
    assert response.status_code == 422
    assert set(response.json()) == {"code", "message"}
    assert client.get(CONSTRAINTS).json() == []


def test_parameters_json_must_be_a_json_object(client, login):
    login(MEMBER)
    for raw in ["not json", "[1, 2]", '"text"']:
        body = {"user_id": MEMBER, "type": "togetherness", "parameters_json": raw}
        assert client.post(CONSTRAINTS, json=body).status_code == 422


def test_non_member_is_forbidden(client, login):
    login(MEMBER)
    created = client.post(CONSTRAINTS, json=constraint("excluded_artist", {"artist_id": KESTREL})).json()
    login(OUTSIDER)
    assert client.get(CONSTRAINTS).status_code == 403
    assert client.post(CONSTRAINTS, json=constraint("togetherness", {}, OUTSIDER)).status_code == 403
    assert client.delete(f"{CONSTRAINTS}/{created['id']}").status_code == 403


def test_cannot_create_for_someone_else(client, login):
    login(MEMBER)
    response = client.post(CONSTRAINTS, json=constraint("togetherness", {}, uid(3)))
    assert response.status_code == 403


def test_group_wide_constraints_are_creator_only(client, login):
    login(MEMBER)
    assert client.post(CONSTRAINTS, json=constraint("togetherness", {}, None)).status_code == 403
    login(CREATOR)
    response = client.post(CONSTRAINTS, json=constraint("togetherness", {}, None))
    assert response.status_code == 200
    assert response.json()["user_id"] is None


def test_delete_own_constraint(client, login):
    login(MEMBER)
    created = client.post(CONSTRAINTS, json=constraint("preferred_stage", {"stage_id": GROVE})).json()
    response = client.delete(f"{CONSTRAINTS}/{created['id']}")
    assert response.status_code == 200
    assert response.json() is None
    assert client.get(CONSTRAINTS).json() == []


def test_cannot_delete_other_members_constraint(client, login):
    login(MEMBER)
    created = client.post(CONSTRAINTS, json=constraint("required_artist", {"artist_id": NOVA})).json()
    login(CREATOR)
    assert client.delete(f"{CONSTRAINTS}/{created['id']}").status_code == 403
    assert len(client.get(CONSTRAINTS).json()) == 1


def test_delete_missing_constraint(client, login):
    login(MEMBER)
    assert client.delete(f"{CONSTRAINTS}/{uid(4242)}").status_code == 404


PARSE = f"/api/v1/groups/{GROUP}/ai/parse-request"


def parse(client, text):
    return client.post(PARSE, json={"text": text})


def test_parse_supported_phrases(client, login):
    login(MEMBER)
    text = "30-minute dinner between 6 and 8 pm, must see Nova, avoid Kestrel, stay together, leave by 9 pm, reduce walking"
    response = parse(client, text)
    assert response.status_code == 200
    body = response.json()
    assert body["explanation"].startswith("[Demo parser")
    found = {c["type"]: json.loads(c["parameters_json"]) for c in body["constraints"]}
    assert found["required_artist"] == {"artist_id": NOVA}
    assert found["excluded_artist"] == {"artist_id": KESTREL}
    assert found["break"]["duration_minutes"] == 30
    # The demo festival is in America/Detroit (UTC-5 in November): "6 pm" is 18:00 there.
    assert found["break"]["start"] == "2026-11-12T18:00:00-05:00"
    assert found["break"]["end"] == "2026-11-12T20:00:00-05:00"
    assert found["time_window"]["end"] == "2026-11-12T21:00:00-05:00"
    assert found["togetherness"] == {}
    assert found["max_walking_time"] == {"max_minutes": None}
    assert all(c["user_id"] == MEMBER for c in body["constraints"])


def test_parse_stage_and_meetup(client, login):
    login(MEMBER)
    body = parse(client, "prefer the Grove stage and meet at Canopy at 7:30 pm").json()
    found = {c["type"]: json.loads(c["parameters_json"]) for c in body["constraints"]}
    assert found["preferred_stage"] == {"stage_id": GROVE}
    assert found["meetup"]["location"] == "Canopy"
    assert found["meetup"]["time"] == "2026-11-12T19:30:00-05:00"


def test_parse_reads_clock_times_in_each_festivals_timezone(client, login, db_path):
    with transaction(db_path) as db:
        db.execute("UPDATE festivals SET timezone='America/Los_Angeles' WHERE id=?", (uid(10),))
    login(MEMBER)
    body = parse(client, "30-minute dinner between 6 and 8 pm").json()
    found = json.loads(body["constraints"][0]["parameters_json"])
    assert found["start"] == "2026-11-12T18:00:00-08:00"
    assert found["end"] == "2026-11-12T20:00:00-08:00"


def test_parsed_constraints_can_be_saved_and_parse_does_not_save(client, login):
    login(MEMBER)
    constraints = parse(client, "must see Mira Sol and leave by 9 pm").json()["constraints"]
    assert client.get(CONSTRAINTS).json() == []
    for item in constraints:
        assert client.post(CONSTRAINTS, json=item).status_code == 200
    assert len(client.get(CONSTRAINTS).json()) == 2


def test_parse_unknown_artist(client, login):
    login(MEMBER)
    response = parse(client, "must see Taylor Swift")
    assert response.status_code == 422
    assert "Unknown artist 'Taylor Swift'" in response.json()["message"]


def test_parse_ambiguous_day(client, login, db_path):
    with transaction(db_path) as db:
        db.execute("INSERT INTO performances(id,festival_id,artist_id,stage_id,start_time,end_time) VALUES (?,?,?,?,?,?)", (uid(47), uid(10), NOVA, GROVE, "2026-11-13T15:00:00+00:00", "2026-11-13T16:00:00+00:00"))
    login(MEMBER)
    response = parse(client, "leave by 9 pm")
    assert response.status_code == 422
    assert "Ambiguous day" in response.json()["message"]
    assert parse(client, "leave by 9 pm on 2026-11-13").status_code == 200


def test_parse_impossible_and_unsupported(client, login):
    login(MEMBER)
    assert parse(client, "60-minute dinner between 6 and 6:30 pm").status_code == 422
    assert parse(client, "make it fun").status_code == 422


def test_parse_requires_membership(client, login):
    login(OUTSIDER)
    assert parse(client, "must see Nova").status_code == 403


SUGGEST = f"/api/v1/groups/{GROUP}/ai/suggest-schedules"


class FakeEngine:
    """Stands in for Agent 4's generate_options and remembers what it was given."""

    def __init__(self):
        self.received = None

    def __call__(self, data):
        self.received = data
        return [
            ScheduleOption(id=uuid4(), group_id=data["group_id"], option_type="together", score=0.9, details_json='{"items": []}'),
            ScheduleOption(id=uuid4(), group_id=data["group_id"], option_type="split", score=0.7, details_json='{"items": []}'),
        ]


@pytest.fixture
def engine(login):
    fake = FakeEngine()
    app.dependency_overrides[get_scheduling_engine] = lambda: fake
    return fake


def test_suggest_uses_real_group_data(client, login, engine, db_path):
    with transaction(db_path) as db:
        db.execute("INSERT INTO schedules VALUES (?,?,?,?,?,1)", (uid(60), GROUP, "Main plan", CREATOR, "2026-11-12T12:00:00+00:00"))
    login(MEMBER)
    client.post(CONSTRAINTS, json=constraint("excluded_artist", {"artist_id": KESTREL}))

    response = client.post(SUGGEST, json={"text": "must see Nova"})
    assert response.status_code == 200
    assert [o["option_type"] for o in response.json()["options"]] == ["together", "split"]

    data = engine.received
    assert sorted(data["members"]) == [uid(1), uid(2), uid(3), uid(4)]
    assert len(data["performances"]) == 7
    nova = [p for p in data["performances"] if p["artist_id"] == NOVA][0]
    assert nova["artist_name"] == "Nova" and nova["stage_name"] == "Grove"
    assert len(data["preferences"]) == 28
    assert data["active_schedule"]["name"] == "Main plan"
    assert [c["type"] for c in data["constraints"]] == ["excluded_artist", "required_artist"]
    assert client.get(CONSTRAINTS).json()[0]["type"] == "excluded_artist"  # the typed constraint is not saved


def test_suggest_stores_options(client, login, engine, db_path):
    login(MEMBER)
    options = client.post(SUGGEST, json={"text": "plan our day"}).json()["options"]
    with transaction(db_path) as db:
        stored = {row["id"] for row in db.execute("SELECT id FROM schedule_options")}
    assert stored == {o["id"] for o in options}


def test_suggest_without_engine_is_unavailable(client, login, monkeypatch):
    monkeypatch.delattr(scheduling, "generate_options", raising=False)
    login(MEMBER)
    response = client.post(SUGGEST, json={"text": "plan our day"})
    assert response.status_code == 503


def test_suggest_rejects_unknown_artist_and_outsiders(client, login, engine):
    login(MEMBER)
    assert client.post(SUGGEST, json={"text": "must see Taylor Swift"}).status_code == 422
    login(OUTSIDER)
    assert client.post(SUGGEST, json={"text": "plan our day"}).status_code == 403
    assert engine.received is None


EXPLAIN = f"/api/v1/groups/{GROUP}/ai/explain-conflict"
NOVA_SET, ECHO_SET, LUMEN_SET, VALE_SET = uid(40), uid(41), uid(42), uid(43)


def explain(client, performance_ids):
    return client.post(EXPLAIN, json={"performance_ids": performance_ids})


def test_explain_overlap_and_competing_must_sees(client, login):
    login(MEMBER)
    response = explain(client, [NOVA_SET, ECHO_SET])
    assert response.status_code == 200
    text = response.json()["explanation"]
    # Seeded sets start at 14:00 UTC, which is 09:00 at the (Detroit) festival.
    assert "Nova (Grove, 09:00-10:00) and Echo (Canopy, 09:00-10:00) overlap by 60 min." in text
    assert "Picking Nova skips Echo, a must-see for Jordan." in text
    assert "Picking Echo skips Nova, a must-see for Alex, Sam." in text


def test_explain_stage_change_and_break(client, login):
    login(MEMBER)
    params = {"start": "2026-11-12T14:30:00Z", "end": "2026-11-12T15:30:00Z", "duration_minutes": 30, "label": "dinner"}
    client.post(CONSTRAINTS, json=constraint("break", params))
    text = explain(client, [VALE_SET, NOVA_SET]).json()["explanation"]
    assert "Going from Grove to Canopy after Nova leaves 0 min to walk." in text
    assert "Nova (Grove, 09:00-10:00) falls in Sam's dinner window (09:30-10:30, needs 30 min)." in text


def test_explain_no_conflict(client, login):
    login(MEMBER)
    text = explain(client, [NOVA_SET, LUMEN_SET]).json()["explanation"]
    assert text.startswith("No conflicts found")


def test_explain_unknown_performance_and_outsider(client, login):
    login(MEMBER)
    assert explain(client, [NOVA_SET, uid(4040)]).status_code == 404
    login(OUTSIDER)
    assert explain(client, [NOVA_SET]).status_code == 403


def llm_reply(content):
    """Build what the fake provider returns for a given message content."""
    def fake_post(url, json, headers, timeout):
        fake_post.sent = {"url": url, "json": json, "headers": headers}
        body = {"choices": [{"message": {"content": content}}]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))
    return fake_post


def test_llm_parse_uses_provider_and_grounds_result(client, login, monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "test-key")
    fake = llm_reply('{"drafts": [{"type": "required_artist", "artist": "nova"}, {"type": "time_window", "end": "21:00"}]}')
    monkeypatch.setattr(ai_llm.httpx, "post", fake)
    login(MEMBER)
    response = parse(client, "I really want to catch Nova and be out by nine")
    assert response.status_code == 200
    body = response.json()
    assert body["explanation"].startswith("[AI parser")
    assert [c["type"] for c in body["constraints"]] == ["required_artist", "time_window"]
    assert json.loads(body["constraints"][0]["parameters_json"]) == {"artist_id": NOVA}
    assert fake.sent["headers"]["Authorization"] == "Bearer test-key"
    assert "test-key" not in response.text


def test_llm_break_is_read_in_festival_timezone(client, login, monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "test-key")
    fake = llm_reply('{"drafts": [{"type": "break", "label": "break", "duration_minutes": 30, "start": "18:00", "end": "20:00"}]}')
    monkeypatch.setattr(ai_llm.httpx, "post", fake)
    login(MEMBER)
    body = parse(client, "i need a 30 min break sometime between 6-8 pm").json()
    found = json.loads(body["constraints"][0]["parameters_json"])
    # Regression: this used to be stored as 18:00 UTC, which the app showed as 1-3 pm.
    assert found["start"] == "2026-11-12T18:00:00-05:00"
    assert found["end"] == "2026-11-12T20:00:00-05:00"


def test_llm_bad_answer_is_provider_error(client, login, monkeypatch):
    monkeypatch.setenv("AI_API_KEY", "test-key")
    monkeypatch.setattr(ai_llm.httpx, "post", llm_reply('{"drafts": [{"type": "teleport"}]}'))
    login(MEMBER)
    assert parse(client, "beam me up").status_code == 502


def test_llm_timeout_gives_no_fake_suggestions(client, login, engine, monkeypatch):
    def timeout(*args, **kwargs):
        raise httpx.TimeoutException("slow")
    monkeypatch.setenv("AI_API_KEY", "test-key")
    monkeypatch.setattr(ai_llm.httpx, "post", timeout)
    login(MEMBER)
    assert parse(client, "must see Nova").status_code == 502
    assert client.post(SUGGEST, json={"text": "must see Nova"}).status_code == 502
    assert engine.received is None
