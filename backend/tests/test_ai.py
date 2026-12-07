import json
import httpx
import pytest
from backend import ai_parser
from backend.main import app
from backend.dependencies import current_user
from backend.database import transaction
from backend.seed import seed, uid

GROUP = uid(50)
CREATOR, MEMBER, OUTSIDER = uid(1), uid(2), uid(99)
NOVA, KESTREL, GROVE = uid(30), uid(34), uid(20)
NOVA_SET, ECHO_SET, LUMEN_SET, VALE_SET = uid(40), uid(41), uid(42), uid(43)
CONSTRAINTS = f"/api/v1/groups/{GROUP}/constraints"
PARSE = f"/api/v1/groups/{GROUP}/ai/parse-request"
SUGGEST = f"/api/v1/groups/{GROUP}/ai/suggest-schedules"
EXPLAIN = f"/api/v1/groups/{GROUP}/ai/explain-conflict"


@pytest.fixture
def login(client, db_path):
    seed(db_path)

    def as_user(user_id):
        app.dependency_overrides[current_user] = lambda: {"id": user_id}

    yield as_user
    app.dependency_overrides.clear()


class FakeLLM:
    """Stands in for the chat API: answers with the drafts a test sets and remembers the headers it was sent."""

    def __init__(self):
        self.drafts = []
        self.headers = None

    def __call__(self, url, **kwargs):
        self.headers = kwargs["headers"]
        content = json.dumps({"drafts": self.drafts})
        body = {"choices": [{"message": {"content": content}}]}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))


@pytest.fixture
def llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setenv("AI_API_KEY", "test-key")
    monkeypatch.setattr(ai_parser.httpx, "post", fake)
    return fake


def constraint(constraint_type, params, user_id=MEMBER):
    return {"user_id": user_id, "type": constraint_type, "parameters_json": json.dumps(params)}


def parameters_by_type(constraints):
    return {c["type"]: json.loads(c["parameters_json"]) for c in constraints}


# ---------------------------------------------------------------- constraints: create, list, delete

def test_create_and_list_constraint(client, login):
    login(MEMBER)
    response = client.post(CONSTRAINTS, json=constraint("required_artist", {"artist_id": NOVA}))
    assert response.status_code == 200
    created = response.json()
    assert created["group_id"] == GROUP and created["user_id"] == MEMBER
    assert json.loads(created["parameters_json"]) == {"artist_id": NOVA}

    listed = client.get(CONSTRAINTS).json()
    assert [c["id"] for c in listed] == [created["id"]]


@pytest.mark.parametrize("constraint_type,parameters_json", [
    ("teleport", "{}"),
    ("required_artist", '{"artist": "Nova"}'),
    ("break", '{"start": "2026-11-12T18:00:00", "end": "2026-11-12T20:00:00", "duration_minutes": 30}'),
    ("max_walking_time", '{"max_minutes": 0}'),
    ("togetherness", "not json"),
])
def test_invalid_constraints_rejected(client, login, constraint_type, parameters_json):
    login(MEMBER)
    body = {"user_id": MEMBER, "type": constraint_type, "parameters_json": parameters_json}
    response = client.post(CONSTRAINTS, json=body)
    assert response.status_code == 422
    assert client.get(CONSTRAINTS).json() == []


def test_constraint_permissions(client, login):
    login(MEMBER)
    # A member cannot create a constraint for someone else or for the whole group.
    assert client.post(CONSTRAINTS, json=constraint("togetherness", {}, uid(3))).status_code == 403
    assert client.post(CONSTRAINTS, json=constraint("togetherness", {}, None)).status_code == 403
    login(CREATOR)
    response = client.post(CONSTRAINTS, json=constraint("togetherness", {}, None))
    assert response.status_code == 200
    assert response.json()["user_id"] is None
    login(OUTSIDER)
    assert client.get(CONSTRAINTS).status_code == 403


def test_delete_constraint(client, login):
    login(MEMBER)
    created = client.post(CONSTRAINTS, json=constraint("preferred_stage", {"stage_id": GROVE})).json()
    # Only the owner may delete a personal constraint, not even the group creator.
    login(CREATOR)
    assert client.delete(f"{CONSTRAINTS}/{created['id']}").status_code == 403
    login(MEMBER)
    response = client.delete(f"{CONSTRAINTS}/{created['id']}")
    assert response.status_code == 200
    assert response.json() is None
    assert client.get(CONSTRAINTS).json() == []
    assert client.delete(f"{CONSTRAINTS}/{created['id']}").status_code == 404


# ---------------------------------------------------------------- natural language -> constraints to confirm

def test_parse_grounds_drafts_then_user_saves_them(client, login, llm):
    llm.drafts = [
        {"type": "required_artist", "artist": "nova"},
        {"type": "preferred_stage", "stage": "Grove"},
        {"type": "break", "label": "dinner", "duration_minutes": 30, "start": "18:00", "end": "20:00"},
        {"type": "time_window", "end": "21:00"},
    ]
    login(MEMBER)
    response = client.post(PARSE, json={"text": "catch Nova near Grove, dinner between 6 and 8, out by nine"})
    assert response.status_code == 200
    body = response.json()
    assert llm.headers["Authorization"] == "Bearer test-key"
    assert body["explanation"].startswith("Understood: required_artist")
    assert all(c["user_id"] == MEMBER for c in body["constraints"])

    # Names became ids from the database; clock times became timestamps on the festival's day.
    found = parameters_by_type(body["constraints"])
    assert found["required_artist"] == {"artist_id": NOVA}
    assert found["preferred_stage"] == {"stage_id": GROVE}
    # The demo festival is in America/Detroit (UTC-5 in November): "18:00" is 6 pm there.
    assert found["break"]["start"] == "2026-11-12T18:00:00-05:00"
    assert found["break"]["end"] == "2026-11-12T20:00:00-05:00"
    assert found["time_window"]["end"] == "2026-11-12T21:00:00-05:00"

    # Parsing saves nothing; the user confirms by posting each constraint back.
    assert client.get(CONSTRAINTS).json() == []
    for item in body["constraints"]:
        assert client.post(CONSTRAINTS, json=item).status_code == 200
    assert len(client.get(CONSTRAINTS).json()) == 4


def test_parse_unknown_artist(client, login, llm):
    llm.drafts = [{"type": "required_artist", "artist": "Taylor Swift"}]
    login(MEMBER)
    response = client.post(PARSE, json={"text": "must see Taylor Swift"})
    assert response.status_code == 422
    assert "Unknown artist 'Taylor Swift'" in response.json()["message"]


def test_parse_ambiguous_day(client, login, llm, db_path):
    # A second day with sets: "9 pm" alone no longer says which day.
    with transaction(db_path) as db:
        db.execute("INSERT INTO performances(id,festival_id,artist_id,stage_id,start_time,end_time) VALUES (?,?,?,?,?,?)", (uid(47), uid(10), NOVA, GROVE, "2026-11-13T15:00:00+00:00", "2026-11-13T16:00:00+00:00"))
    llm.drafts = [{"type": "time_window", "end": "21:00"}]
    login(MEMBER)
    response = client.post(PARSE, json={"text": "leave by 9 pm"})
    assert response.status_code == 422
    assert "Ambiguous day" in response.json()["message"]

    response = client.post(PARSE, json={"text": "leave by 9 pm on 2026-11-13"})
    assert response.status_code == 200
    found = parameters_by_type(response.json()["constraints"])
    assert found["time_window"]["end"] == "2026-11-13T21:00:00-05:00"


def test_parse_nothing_found(client, login, llm):
    llm.drafts = []
    login(MEMBER)
    assert client.post(PARSE, json={"text": "make it fun"}).status_code == 422


def test_llm_failure_is_a_provider_error(client, login, llm, monkeypatch, db_path):
    login(MEMBER)
    # An answer that does not match the draft model.
    llm.drafts = [{"type": "teleport"}]
    assert client.post(PARSE, json={"text": "beam me up"}).status_code == 502

    # A provider that does not answer: no parsed constraints and no schedule options.
    def timeout(url, **kwargs):
        raise httpx.TimeoutException("slow")
    monkeypatch.setattr(ai_parser.httpx, "post", timeout)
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


# ---------------------------------------------------------------- conflict explanation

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


def test_explain_stage_change(client, login):
    login(MEMBER)
    text = explain(client, [VALE_SET, NOVA_SET]).json()["explanation"]
    assert text == "Going from Grove to Canopy after Nova leaves 0 min to walk."


def test_explain_no_conflict(client, login):
    login(MEMBER)
    text = explain(client, [NOVA_SET, LUMEN_SET]).json()["explanation"]
    assert text.startswith("No conflicts found")


def test_explain_unknown_performance(client, login):
    login(MEMBER)
    assert explain(client, [NOVA_SET, uid(4040)]).status_code == 404


def test_ai_routes_require_membership(client, login, llm):
    login(OUTSIDER)
    assert client.post(PARSE, json={"text": "must see Nova"}).status_code == 403
    assert client.post(SUGGEST, json={"text": "must see Nova"}).status_code == 403
    assert explain(client, [NOVA_SET]).status_code == 403
    assert llm.headers is None
