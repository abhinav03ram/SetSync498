"""API tests for scheduling: schedules, options, personal plans, meetups."""
import json
from uuid import uuid4

import pytest

from backend import scheduling
from backend.database import transaction
from backend.dependencies import current_user
from backend.main import app
from backend.seed import seed, uid

GROUP, OTHER_GROUP = uid(50), uid(51)
ALEX, SAM, JORDAN, DANIEL, EVE, OUTSIDER = uid(1), uid(2), uid(3), uid(4), uid(5), uid(99)  # Alex created GROUP
NOVA_SET, ECHO_SET, LUMEN_SET, VALE_SET = uid(40), uid(41), uid(42), uid(43)
FOREIGN_SET = uid(49)
BASE = f"/api/v1/groups/{GROUP}"
NOW = "2026-11-12T12:00:00+00:00"


@pytest.fixture
def as_user(client, db_path):
    """Seeded DB plus a second group (Eve) and a second festival; returns a login helper."""
    seed(db_path)
    with transaction(db_path) as db:
        db.execute("INSERT INTO users VALUES (?,?,?,?,?)", (EVE, "Eve", "eve@example.com", "x", NOW))
        db.execute("INSERT INTO groups VALUES (?,?,?,?,?)", (OTHER_GROUP, "Other Crew", uid(10), EVE, NOW))
        db.execute("INSERT INTO group_members VALUES (?,?,?)", (OTHER_GROUP, EVE, NOW))
        db.execute("INSERT INTO festivals(id,name,location,start_date,end_date) VALUES (?,?,?,?,?)", (uid(11), "Other fest", None, None, None))
        db.execute("INSERT INTO stages(id,festival_id,name,location) VALUES (?,?,?,?)", (uid(25), uid(11), "Elsewhere", None))
        db.execute("INSERT INTO performances(id,festival_id,artist_id,stage_id,start_time,end_time) VALUES (?,?,?,?,?,?)",
                   (FOREIGN_SET, uid(11), uid(30), uid(25), "2026-11-12T20:00:00+00:00", "2026-11-12T21:00:00+00:00"))

    def login(user_id):
        app.dependency_overrides[current_user] = lambda: {"id": user_id}
        return client

    yield login
    app.dependency_overrides.clear()


def rows(db_path, sql, params=()):
    with transaction(db_path) as db:
        return [dict(r) for r in db.execute(sql, params)]


def options_by_type(client):
    response = client.post(f"{BASE}/schedule-options/generate")
    assert response.status_code == 200, response.text
    return {o["option_type"]: o for o in response.json()["options"]}


def apply(client, option):
    return client.post(f"{BASE}/schedule-options/{option['id']}/apply")


def item(schedule_id, performance_id=None, start="14:00", end="15:00", item_type="performance", user_id=None, item_id=None):
    return {"id": item_id or str(uuid4()), "schedule_id": schedule_id, "performance_id": performance_id, "user_id": user_id,
            "item_type": item_type, "start_time": f"2026-11-12T{start}:00+00:00", "end_time": f"2026-11-12T{end}:00+00:00"}


def test_routes_registered(client):
    paths = client.get("/openapi.json").json()["paths"]
    for route in scheduling.router.routes:
        assert route.path in paths


# ---------------------------------------------------------------- access control

def test_requires_bearer_token(client, db_path):
    seed(db_path)
    assert client.get(f"{BASE}/schedules").status_code == 401


def test_non_members_are_forbidden(as_user):
    client = as_user(OUTSIDER)
    for method, path, body in [
        ("get", f"{BASE}/schedules", None), ("post", f"{BASE}/schedules", {"name": "x"}),
        ("post", f"{BASE}/schedule-options/generate", None), ("get", f"{BASE}/schedule-options", None),
        ("get", f"{BASE}/personal-schedule", None), ("patch", f"{BASE}/personal-schedule", {"items": []}),
        ("get", f"{BASE}/meetups", None), ("post", f"{BASE}/meetups", {"location": "Gate", "meetup_time": NOW}),
    ]:
        response = client.request(method, path, json=body)
        assert response.status_code == 403, (method, path)
        assert set(response.json()) == {"code", "message"}


# ---------------------------------------------------------------- schedules

def test_create_list_get_schedule(as_user, db_path):
    client = as_user(SAM)
    created = client.post(f"{BASE}/schedules", json={"name": "  Saturday  "})
    assert created.status_code == 200
    schedule = created.json()
    assert schedule["name"] == "Saturday" and schedule["created_by"] == SAM and schedule["is_active"] is False
    assert schedule["group_id"] == GROUP
    assert client.get(f"{BASE}/schedules").json() == [schedule]
    assert client.get(f"{BASE}/schedules/{schedule['id']}").json() == {**schedule, "items": [], "attendance": []}
    assert rows(db_path, "SELECT name FROM schedules WHERE id=?", (schedule["id"],)) == [{"name": "Saturday"}]
    assert client.post(f"{BASE}/schedules", json={"name": "   "}).status_code == 422


def test_schedules_are_isolated_per_group(as_user):
    schedule = as_user(SAM).post(f"{BASE}/schedules", json={"name": "Ours"}).json()
    client = as_user(EVE)
    assert client.get(f"/api/v1/groups/{OTHER_GROUP}/schedules").json() == []
    assert client.get(f"/api/v1/groups/{OTHER_GROUP}/schedules/{schedule['id']}").status_code == 404
    assert client.patch(f"/api/v1/groups/{OTHER_GROUP}/schedules/{schedule['id']}", json={"name": "Mine"}).status_code == 404
    assert as_user(SAM).get(f"{BASE}/schedules/{uuid4()}").status_code == 404


def test_schedule_update_permissions(as_user):
    schedule = as_user(SAM).post(f"{BASE}/schedules", json={"name": "Draft"}).json()
    url = f"{BASE}/schedules/{schedule['id']}"
    assert as_user(SAM).patch(url, json={"name": "Sam's plan"}).json()["name"] == "Sam's plan"
    assert as_user(JORDAN).patch(url, json={"name": "Hijack"}).status_code == 403
    assert as_user(SAM).patch(url, json={"is_active": True}).status_code == 403
    assert as_user(SAM).patch(url, json={"name": ""}).status_code == 422
    activated = as_user(ALEX).patch(url, json={"name": "Final", "is_active": True}).json()
    assert activated["name"] == "Final" and activated["is_active"] is True


def test_only_one_active_schedule(as_user):
    client = as_user(ALEX)
    first = client.post(f"{BASE}/schedules", json={"name": "A"}).json()
    second = client.post(f"{BASE}/schedules", json={"name": "B"}).json()
    client.patch(f"{BASE}/schedules/{first['id']}", json={"is_active": True})
    client.patch(f"{BASE}/schedules/{second['id']}", json={"is_active": True})
    active = {s["name"]: s["is_active"] for s in client.get(f"{BASE}/schedules").json()}
    assert active == {"A": False, "B": True}
    client.patch(f"{BASE}/schedules/{second['id']}", json={"is_active": False})
    assert not any(s["is_active"] for s in client.get(f"{BASE}/schedules").json())


# ---------------------------------------------------------------- options

def test_generate_uses_seed_data_and_persists(as_user, db_path):
    client = as_user(JORDAN)
    options = options_by_type(client)
    # On the seed lineup Balanced and Max must-sees coincide, so only two distinct options come back.
    assert list(options) == ["balanced", "max_together"]
    balanced = json.loads(options["balanced"]["details_json"])
    together = json.loads(options["max_together"]["details_json"])
    assert balanced["same_as"] == ["max_must_sees"]
    assert balanced["metrics"]["must_sees_covered"] == balanced["metrics"]["must_sees_total"] == 3
    assert balanced["assignments"][JORDAN][0] == ECHO_SET
    assert together["metrics"]["shared_ratio"] == 1.0 and together["metrics"]["must_sees_covered"] == 2
    assert all(i["user_id"] is None for i in together["items"])
    jordan = next(m for m in together["members"] if m["user_id"] == JORDAN)
    assert any("Misses must-see Echo" in t for t in jordan["tradeoffs"])
    festival_sets = {r["id"] for r in rows(db_path, "SELECT id FROM performances WHERE festival_id=?", (uid(10),))}
    assert set(balanced["selected_performance_ids"]) <= festival_sets
    stored = rows(db_path, "SELECT id, schedule_id FROM schedule_options WHERE group_id=?", (GROUP,))
    assert {r["id"] for r in stored} == {o["id"] for o in options.values()} and all(r["schedule_id"] is None for r in stored)
    assert [o["id"] for o in client.get(f"{BASE}/schedule-options").json()] == [o["id"] for o in options.values()]
    assert as_user(EVE).get(f"/api/v1/groups/{OTHER_GROUP}/schedule-options").json() == []


def test_generation_is_deterministic(as_user):
    client = as_user(SAM)
    first, second = options_by_type(client), options_by_type(client)
    assert {k: v["details_json"] for k, v in first.items()} == {k: v["details_json"] for k, v in second.items()}


def test_generation_reads_saved_constraints(as_user, db_path):
    params = {"start": "2026-11-12T15:00:00+00:00", "end": "2026-11-12T16:00:00+00:00", "duration_minutes": 30, "label": "dinner"}
    with transaction(db_path) as db:
        db.execute("INSERT INTO scheduling_constraints VALUES (?,?,?,?,?)", (str(uuid4()), GROUP, SAM, "break", json.dumps(params)))
    for option in options_by_type(as_user(SAM)).values():
        details = json.loads(option["details_json"])
        assert LUMEN_SET not in details["assignments"][SAM]
        breaks = [i for i in details["items"] if i["item_type"] == "break"]
        assert breaks == [{**breaks[0], "user_id": SAM, "start_time": "2026-11-12T15:00:00+00:00", "end_time": "2026-11-12T15:30:00+00:00"}]


def test_apply_option_persists_items_and_activates(as_user, db_path):
    options = options_by_type(as_user(SAM))
    assert apply(as_user(SAM), options["balanced"]).status_code == 403
    old = as_user(ALEX).post(f"{BASE}/schedules", json={"name": "Old"}).json()
    as_user(ALEX).patch(f"{BASE}/schedules/{old['id']}", json={"is_active": True})

    response = apply(as_user(ALEX), options["balanced"])
    assert response.status_code == 200
    schedule = response.json()
    assert schedule["name"] == "Balanced plan" and schedule["is_active"] is True and schedule["created_by"] == ALEX
    details = json.loads(options["balanced"]["details_json"])
    stored = rows(db_path, "SELECT performance_id, user_id, item_type, start_time, end_time FROM schedule_items WHERE schedule_id=?", (schedule["id"],))
    expected = [{k: i[k] for k in ("performance_id", "user_id", "item_type", "start_time", "end_time")} for i in details["items"]]
    key = lambda r: (r["start_time"], r["user_id"] or "", r["performance_id"] or "")
    assert sorted(stored, key=key) == sorted(expected, key=key)
    states = {s["id"]: s["is_active"] for s in as_user(ALEX).get(f"{BASE}/schedules").json()}
    assert states == {old["id"]: False, schedule["id"]: True}
    assert rows(db_path, "SELECT schedule_id FROM schedule_options WHERE id=?", (options["balanced"]["id"],)) == [{"schedule_id": schedule["id"]}]

    again = apply(as_user(ALEX), options["balanced"]).json()
    assert again["id"] == schedule["id"]
    assert len(rows(db_path, "SELECT id FROM schedule_items WHERE schedule_id=?", (schedule["id"],))) == len(expected)


def test_apply_rejects_unknown_foreign_and_stale_options(as_user, db_path):
    client = as_user(ALEX)
    assert client.post(f"{BASE}/schedule-options/{uuid4()}/apply").status_code == 404
    foreign = str(uuid4())
    stale = str(uuid4())
    details = {"items": [{"item_type": "performance", "performance_id": FOREIGN_SET, "user_id": None,
                          "start_time": "2026-11-12T20:00:00+00:00", "end_time": "2026-11-12T21:00:00+00:00"}]}
    with transaction(db_path) as db:
        db.execute("INSERT INTO schedule_options VALUES (?,?,?,?,?,?)", (foreign, OTHER_GROUP, None, "balanced", 1, "{}"))
        db.execute("INSERT INTO schedule_options VALUES (?,?,?,?,?,?)", (stale, GROUP, None, "balanced", 1, json.dumps(details)))
    assert client.post(f"{BASE}/schedule-options/{foreign}/apply").status_code == 404
    assert client.post(f"{BASE}/schedule-options/{stale}/apply").status_code == 422
    assert rows(db_path, "SELECT id FROM schedules WHERE group_id=?", (GROUP,)) == []


# ---------------------------------------------------------------- personal schedule

def applied(as_user, option_type):
    option = options_by_type(as_user(ALEX))[option_type]
    return apply(as_user(ALEX), option).json(), json.loads(option["details_json"])


def test_personal_schedule_after_apply(as_user):
    assert as_user(JORDAN).get(f"{BASE}/personal-schedule").json() == []
    schedule, details = applied(as_user, "balanced")
    mine = as_user(JORDAN).get(f"{BASE}/personal-schedule").json()
    assert [i["performance_id"] for i in mine if i["item_type"] == "performance"] == details["assignments"][JORDAN]
    assert all(i["user_id"] in (None, JORDAN) and i["schedule_id"] == schedule["id"] for i in mine)


def test_personal_patch_replaces_only_own_items(as_user, db_path):
    schedule, _ = applied(as_user, "balanced")
    before = rows(db_path, "SELECT * FROM schedule_items WHERE schedule_id=? AND is_personal=0 ORDER BY id", (schedule["id"],))
    new_items = [item(schedule["id"], ECHO_SET), item(schedule["id"], item_type="break", start="15:00", end="15:30")]
    response = as_user(JORDAN).patch(f"{BASE}/personal-schedule", json={"items": new_items})
    assert response.status_code == 200, response.text
    returned = response.json()
    assert {i["id"] for i in returned if i["user_id"] == JORDAN} == {i["id"] for i in new_items}
    assert rows(db_path, "SELECT id FROM schedule_items WHERE schedule_id=? AND user_id=? AND is_personal=1 ORDER BY id", (schedule["id"], JORDAN)) == \
        sorted(({"id": i["id"]} for i in new_items), key=lambda r: r["id"])
    after = rows(db_path, "SELECT * FROM schedule_items WHERE schedule_id=? AND is_personal=0 ORDER BY id", (schedule["id"],))
    assert after == before

    # Editing an existing own item keeps its id; an empty list clears all own items.
    edited = [{**new_items[0], "start_time": "2026-11-12T14:15:00+00:00"}]
    assert as_user(JORDAN).patch(f"{BASE}/personal-schedule", json={"items": edited}).json()[0]["start_time"] == "2026-11-12T14:15:00Z"
    assert as_user(JORDAN).patch(f"{BASE}/personal-schedule", json={"items": []}).status_code == 200
    assert rows(db_path, "SELECT id FROM schedule_items WHERE user_id=? AND is_personal=1", (JORDAN,)) == []


def test_personal_snapshot_omits_all_unsent_group_items(as_user):
    schedule, _ = applied(as_user, "max_together")
    assert NOVA_SET in [i["performance_id"] for i in as_user(JORDAN).get(f"{BASE}/personal-schedule").json()]
    as_user(JORDAN).patch(f"{BASE}/personal-schedule", json={"items": [item(schedule["id"], ECHO_SET)]})
    jordan = [i["performance_id"] for i in as_user(JORDAN).get(f"{BASE}/personal-schedule").json()]
    assert jordan == [ECHO_SET]
    assert NOVA_SET in [i["performance_id"] for i in as_user(SAM).get(f"{BASE}/personal-schedule").json()]


def test_personal_patch_validation_is_atomic(as_user, db_path):
    assert as_user(JORDAN).patch(f"{BASE}/personal-schedule", json={"items": []}).status_code == 404  # nothing active yet
    schedule, _ = applied(as_user, "max_together")
    sid = schedule["id"]
    group_item = rows(db_path, "SELECT id FROM schedule_items WHERE schedule_id=? AND user_id IS NULL LIMIT 1", (sid,))[0]["id"]
    kept = item(sid, ECHO_SET)
    assert as_user(JORDAN).patch(f"{BASE}/personal-schedule", json={"items": [kept]}).status_code == 200
    other = as_user(SAM).post(f"{BASE}/schedules", json={"name": "Not active"}).json()

    def patch(items):
        return as_user(JORDAN).patch(f"{BASE}/personal-schedule", json={"items": items})

    overlap = patch([item(sid, ECHO_SET), item(sid, item_type="break", start="14:30", end="14:45")])
    assert overlap.status_code == 422 and "overlap" in overlap.json()["message"]
    assert patch([item(other["id"], ECHO_SET)]).status_code == 422                       # not the active schedule
    assert patch([item(sid, ECHO_SET, user_id=SAM)]).status_code == 403                  # someone else's item
    assert patch([item(sid, ECHO_SET, item_id=group_item)]).status_code == 422          # group plan item id
    assert patch([item(sid, FOREIGN_SET, start="20:00", end="21:00")]).status_code == 422  # other festival
    assert patch([item(sid, ECHO_SET, start="13:30", end="15:00")]).status_code == 422   # outside the set
    assert patch([item(sid, NOVA_SET, item_type="break")]).status_code == 422            # break with a performance
    assert patch([item(sid, None)]).status_code == 422                                   # performance without id
    assert patch([item(sid, item_type="nap")]).status_code == 422
    dup = item(sid, item_type="break", start="16:00", end="16:30")
    assert patch([dup, dup]).status_code == 422
    assert rows(db_path, "SELECT id FROM schedule_items WHERE user_id=?", (JORDAN,)) == [{"id": kept["id"]}]


# ---------------------------------------------------------------- meetups

def test_meetup_lifecycle(as_user, db_path):
    created = as_user(SAM).post(f"{BASE}/meetups", json={"location": " Grove gate ", "meetup_time": "2026-11-12T18:00:00Z"})
    assert created.status_code == 200
    meetup = created.json()
    assert meetup["location"] == "Grove gate" and meetup["status"] == "planned" and meetup["created_by"] == SAM
    early = as_user(JORDAN).post(f"{BASE}/meetups", json={"location": "Canopy bar", "meetup_time": "2026-11-12T13:00:00+00:00"}).json()
    assert [m["id"] for m in as_user(DANIEL).get(f"{BASE}/meetups").json()] == [early["id"], meetup["id"]]
    url = f"{BASE}/meetups/{meetup['id']}"

    assert as_user(JORDAN).patch(url, json={"location": "Elsewhere"}).status_code == 403
    moved = as_user(SAM).patch(url, json={"meetup_time": "2026-11-12T19:00:00+00:00"}).json()
    assert moved["meetup_time"] == "2026-11-12T19:00:00Z" and moved["location"] == "Grove gate"
    assert as_user(ALEX).patch(url, json={"location": "Main gate"}).json()["location"] == "Main gate"  # group creator
    assert as_user(SAM).patch(url, json={"location": " "}).status_code == 422
    assert as_user(SAM).patch(url, json={"status": "lost"}).status_code == 422

    assert as_user(JORDAN).post(f"{url}/respond", json={"response": "maybe"}).json() == {"meetup_id": meetup["id"], "user_id": JORDAN, "response": "maybe"}
    as_user(JORDAN).post(f"{url}/respond", json={"response": "yes"})
    as_user(DANIEL).post(f"{url}/respond", json={"response": "no"})
    assert as_user(DANIEL).post(f"{url}/respond", json={"response": "perhaps"}).status_code == 422
    stored = rows(db_path, "SELECT user_id, response FROM meetup_responses WHERE meetup_id=? ORDER BY user_id", (meetup["id"],))
    assert stored == [{"user_id": JORDAN, "response": "yes"}, {"user_id": DANIEL, "response": "no"}]

    assert as_user(SAM).patch(url, json={"status": "cancelled"}).json()["status"] == "cancelled"
    assert as_user(JORDAN).post(f"{url}/respond", json={"response": "yes"}).status_code == 422


def test_meetups_are_isolated_per_group(as_user):
    meetup = as_user(SAM).post(f"{BASE}/meetups", json={"location": "Gate", "meetup_time": NOW}).json()
    client = as_user(EVE)
    other = f"/api/v1/groups/{OTHER_GROUP}/meetups"
    assert client.get(other).json() == []
    assert client.patch(f"{other}/{meetup['id']}", json={"status": "cancelled"}).status_code == 404
    assert client.post(f"{other}/{meetup['id']}/respond", json={"response": "yes"}).status_code == 404
    assert as_user(OUTSIDER).post(f"{BASE}/meetups/{meetup['id']}/respond", json={"response": "yes"}).status_code == 403


def test_personal_edit_lifecycle_and_private_history(as_user, db_path):
    schedule, _ = applied(as_user, "max_together")
    sid = schedule["id"]
    path = f"{BASE}/personal-schedule"
    history = path + "/history"
    shared = as_user(SAM).get(path).json()
    client = as_user(JORDAN)
    assert client.get(path).json() == shared
    assert client.get(history).json() == []
    nova = next(row for row in shared if row["performance_id"] == NOVA_SET)

    def save(items, copies=None):
        response = client.patch(path, json={"schedule_id": sid, "items": items, "copied_item_ids": copies or {}})
        assert response.status_code == 200, response.text
        saved = response.json()
        assert client.get(path).json() == saved
        return saved

    original_copies = {row["id"]: str(uuid4()) for row in shared if row["id"] != nova["id"]}
    retained = [{**row, "id": original_copies[row["id"]]} for row in shared if row["id"] in original_copies]
    rest = item(sid, item_type="break", start="04:55", end="05:15")
    # 11:55 PM to 12:15 AM in Detroit.
    rest.update(start_time="2026-11-12T23:55:00-05:00", end_time="2026-11-13T00:15:00-05:00")
    echo = item(sid, ECHO_SET)
    plan = save(retained + [echo, rest], original_copies)
    assert nova["performance_id"] not in [row["performance_id"] for row in plan]
    assert any(row["performance_id"] == ECHO_SET for row in plan)
    assert plan[-1]["start_time"] == "2026-11-13T04:55:00Z"
    assert plan[-1]["end_time"] == "2026-11-13T05:15:00Z"
    first = client.get(history).json()[0]
    assert first["schedule_id"] == sid and first["user_id"] == JORDAN
    assert first["saved_at"]
    assert [c["before"]["performance_id"] for c in first["changes"] if c["before"]] == [NOVA_SET]
    assert sorted(c["after"]["item_type"] for c in first["changes"] if c["after"]) == ["break", "performance"]

    # Replace a performance, edit a break, and check the paired before/after values.
    plan = save([
        {**row, "performance_id": NOVA_SET} if row["id"] == echo["id"] else
        {**row, "end_time": "2026-11-13T05:25:00Z"} if row["id"] == rest["id"] else row
        for row in plan
    ])
    changes = client.get(history).json()[0]["changes"]
    assert [(change["before"]["label"], change["after"]["label"]) for change in changes] == [
        ("Echo", "Nova"), ("Break", "Break")
    ]
    assert changes[0]["after"]["stage"]
    assert changes[1]["after"]["end_time"] == "2026-11-13T05:25:00Z"

    plan = save([
        item(sid, item_type="break", item_id=echo["id"]) if row["id"] == echo["id"] else row
        for row in plan if row["id"] != rest["id"]
    ])
    changes = client.get(history).json()[0]["changes"]
    assert [(c["before"]["item_type"], c["after"]["item_type"] if c["after"] else None) for c in changes] == [
        ("performance", "break"), ("break", None)
    ]
    plan = save([item(sid, ECHO_SET, item_id=echo["id"]) if row["id"] == echo["id"] else row for row in plan])
    assert client.get(history).json()[0]["changes"][0]["after"]["performance_id"] == ECHO_SET

    before_noop = client.get(history).json()
    save([{**row, "id": str(uuid4())} for row in reversed(plan)])
    assert client.get(history).json() == before_noop
    assert save([]) == []
    assert len(client.get(history).json()) == 5
    assert len(rows(db_path, "SELECT * FROM personal_schedule_revisions")) == 5
    with transaction(db_path) as db:
        db.execute("UPDATE artists SET name='Renamed later' WHERE id=?", (uid(30),))
    revisions = client.get(history).json()
    assert revisions[-1] == first
    assert [revision["saved_at"] for revision in revisions] == sorted(
        (revision["saved_at"] for revision in revisions), reverse=True
    )
    assert as_user(SAM).get(history).json() == []
    assert as_user(SAM).get(path).json() == shared
    assert as_user(ALEX).get(history).json() == []
    assert as_user(OUTSIDER).get(history).status_code == 403
    assert as_user(JORDAN).get(f"/api/v1/groups/{OTHER_GROUP}/personal-schedule/history").status_code == 403


def test_inherited_performance_replacement_and_group_reapplication(as_user):
    owner = as_user(ALEX)
    option = options_by_type(owner)["max_together"]
    sid = apply(owner, option).json()["id"]
    path = f"{BASE}/personal-schedule"
    member = as_user(JORDAN)
    inherited = member.get(path).json()
    # Replace a shared set with a personal break, recording the source and new IDs.
    old = inherited[0]
    replacement = item(sid, item_type="break")
    result = member.patch(path, json={"items": [replacement], "copied_item_ids": {old["id"]: replacement["id"]}})
    assert result.status_code == 200, result.text
    history = member.get(path + "/history").json()
    assert history[0]["changes"][0]["before"]["item_type"] == "performance"
    assert history[0]["changes"][0]["after"]["item_type"] == "break"
    assert apply(as_user(ALEX), option).json()["id"] == sid
    assert as_user(JORDAN).get(path).json() == result.json()
    assert as_user(SAM).get(path).json()  # still inherits on the re-applied plan

    fresh = options_by_type(as_user(ALEX))["max_together"]
    assert apply(as_user(ALEX), fresh).json()["id"] != sid
    assert as_user(JORDAN).get(path).json()[0]["item_type"] == "performance"
    assert as_user(JORDAN).get(path + "/history").json() == history
    as_user(ALEX).patch(f"{BASE}/schedules/{sid}", json={"is_active": True}).raise_for_status()
    assert as_user(JORDAN).get(path).json() == result.json()


def test_removing_an_inherited_break_persists(as_user, db_path):
    schedule, _ = applied(as_user, "max_together")
    sid = schedule["id"]
    with transaction(db_path) as db:
        db.execute("INSERT INTO schedule_items (id, schedule_id, performance_id, user_id, item_type, start_time, end_time) VALUES (?,?,NULL,NULL,'break',?,?)",
                   (str(uuid4()), sid, "2026-11-13T04:00:00Z", "2026-11-13T05:00:00Z"))
    path = f"{BASE}/personal-schedule"
    client = as_user(JORDAN)
    before = client.get(path).json()
    assert any(row["item_type"] == "break" for row in before)
    kept = [{**row, "id": str(uuid4())} for row in before if row["item_type"] != "break"]
    client.patch(path, json={"items": kept}).raise_for_status()
    assert all(row["item_type"] != "break" for row in client.get(path).json())
    assert any(row["item_type"] == "break" for row in as_user(SAM).get(path).json())


def test_revision_insert_failure_rolls_back_snapshot(as_user, db_path):
    import sqlite3

    schedule, _ = applied(as_user, "max_together")
    path = f"{BASE}/personal-schedule"
    client = as_user(JORDAN)
    inherited = client.get(path).json()
    with transaction(db_path) as db:
        db.execute("""CREATE TRIGGER fail_revision BEFORE INSERT ON personal_schedule_revisions
                      BEGIN SELECT RAISE(ABORT, 'test revision failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="test revision failure"):
        client.patch(path, json={"items": [item(schedule["id"], ECHO_SET)]})
    assert client.get(path).json() == inherited
    assert client.get(path + "/history").json() == []
    assert rows(db_path, "SELECT * FROM personal_schedule_snapshots") == []
    assert rows(db_path, "SELECT * FROM schedule_items WHERE user_id=?", (JORDAN,)) == []


def test_replacements_involving_a_performance_must_overlap(as_user):
    schedule, _ = applied(as_user, "max_together")
    client = as_user(JORDAN)
    path = f"{BASE}/personal-schedule"
    inherited = client.get(path).json()
    nova = next(row for row in inherited if row["performance_id"] == NOVA_SET)
    later = item(schedule["id"], LUMEN_SET, start="15:00", end="16:00")
    response = client.patch(path, json={"items": [later], "copied_item_ids": {nova["id"]: later["id"]}})
    assert response.status_code == 422 and "overlap the original" in response.json()["message"]
    assert client.get(path).json() == inherited
    assert client.get(path + "/history").json() == []

    # A separate removal and addition can move attendance to a later slot.
    client.patch(path, json={"items": [later]}).raise_for_status()
    distant_break = item(schedule["id"], item_type="break", start="18:00", end="18:30", item_id=later["id"])
    assert client.patch(path, json={"items": [distant_break]}).status_code == 422
    client.patch(path, json={"items": [{**distant_break, "id": str(uuid4())}]}).raise_for_status()
    saved_break = client.get(path).json()[0]
    rescheduled_break = {**saved_break, "start_time": "2026-11-12T19:00:00Z", "end_time": "2026-11-12T19:30:00Z"}
    client.patch(path, json={"items": [rescheduled_break]}).raise_for_status()
    assert client.patch(path, json={"items": [{**later, "id": saved_break["id"]}]}).status_code == 422
    assert client.get(path).json()[0]["start_time"] == rescheduled_break["start_time"]


def test_break_with_split_attendance_preserves_published_group_set(as_user, db_path):
    schedule, _ = applied(as_user, "max_together")
    path = f"{BASE}/personal-schedule"
    jordan = as_user(JORDAN)
    original = jordan.get(path).json()
    nova = next(row for row in original if row["performance_id"] == NOVA_SET)
    sid = schedule["id"]
    early = item(sid, NOVA_SET, start="14:00", end="14:20")
    rest = item(sid, item_type="break", start="14:20", end="14:35")
    late = item(sid, NOVA_SET, start="14:35", end="15:00")
    retained = [{**row, "id": str(uuid4())} for row in original if row["id"] != nova["id"]]
    response = jordan.patch(path, json={"items": retained + [early, rest, late],
                                        "copied_item_ids": {nova["id"]: early["id"]}})
    response.raise_for_status()
    saved = jordan.get(path).json()
    assert saved == response.json()
    assert [row["id"] for row in saved[:3]] == [early["id"], rest["id"], late["id"]]
    revision = jordan.get(path + "/history").json()[0]
    assert len(revision["changes"]) == 3
    changed = next(change for change in revision["changes"] if change["before"])
    assert changed["before"]["end_time"] == "2026-11-12T15:00:00Z"
    assert changed["after"]["end_time"] == "2026-11-12T14:20:00Z"
    assert as_user(SAM).get(path).json() == original
    assert rows(db_path, "SELECT end_time FROM performances WHERE id=?", (NOVA_SET,))[0]["end_time"].startswith("2026-11-12T15:00:00")


def test_break_name_and_free_text_location_persist_and_record_metadata_edits(as_user):
    schedule, _ = applied(as_user, "max_together")
    path = f"{BASE}/personal-schedule"
    client = as_user(JORDAN)
    rest = item(schedule["id"], item_type="break", start="18:00", end="18:30")
    rest.update(break_name=" Bathroom break ", break_location=" East bathrooms ")
    saved = client.patch(path, json={"items": [rest]}).raise_for_status().json()[0]
    assert client.get(path).json() == [saved]
    assert (saved["break_name"], saved["break_location"]) == ("Bathroom break", "East bathrooms")

    edited = {**saved, "break_name": "Water break", "break_location": "Blue tent near entrance"}
    client.patch(path, json={"items": [edited]}).raise_for_status()
    assert client.get(path).json() == [edited]
    changes = client.get(path + "/history").json()[0]["changes"]
    assert len(changes) == 1
    change = changes[0]
    assert (change["before"]["label"], change["before"]["location"]) == ("Bathroom break", "East bathrooms")
    assert (change["after"]["label"], change["after"]["location"]) == ("Water break", "Blue tent near entrance")
    assert change["after"]["stage"] is None
    metadata_on_set = {**item(schedule["id"], ECHO_SET), "break_location": "Wrong item type"}
    assert client.patch(path, json={"items": [metadata_on_set]}).status_code == 422
    assert client.get(path).json() == [edited]


def agenda_item(stored):
    fields = ("id", "item_type", "performance_id", "start_time", "end_time", "break_name", "break_location", "marker")
    return {key: stored[key] for key in fields if key in stored}


def empty_schedule(client):
    schedule = client.post(f"{BASE}/schedules", json={"name": "Manual"}).json()
    path = f"{BASE}/schedules/{schedule['id']}"
    return path, client.patch(path, json={"is_active": True}).json()


def patch_agenda(client, path, revision, items, **options):
    return client.patch(path + "/agenda", json={
        "expected_revision": revision, "items": [agenda_item(row) for row in items], **options,
    })


def test_group_permissions_history_and_stale_revision(as_user, db_path):
    admin = as_user(ALEX)
    path, schedule = empty_schedule(admin)
    initial = item(schedule["id"], ECHO_SET)
    assert patch_agenda(as_user(SAM), path, schedule["revision"], [initial]).status_code == 403
    foreign_path = path.replace(GROUP, OTHER_GROUP)
    assert patch_agenda(as_user(EVE), foreign_path, schedule["revision"], [initial]).status_code == 404
    assert as_user(EVE).get(path + "/history").status_code == 403

    admin = as_user(ALEX)
    for injected in ({"user_id": SAM}, {"schedule_id": schedule["id"]}, {"copied_item_ids": {}}):
        response = admin.patch(path + "/agenda", json={
            "expected_revision": schedule["revision"], "items": [{**agenda_item(initial), **injected}],
        })
        assert response.status_code == 422
    saved = patch_agenda(admin, path, schedule["revision"], [initial])
    assert saved.status_code == 200, saved.text
    saved = saved.json()
    assert saved["revision"] == schedule["revision"] + 1
    assert patch_agenda(admin, path, schedule["revision"], []).status_code == 409
    assert patch_agenda(admin, path, saved["revision"], [initial]).json() == saved
    assert as_user(SAM).get(path).json() == saved
    history = as_user(SAM).get(path + "/history").json()
    assert len(history) == 1 and history[0]["user_id"] == ALEX and history[0]["saved_at"]
    assert history[0]["group_id"] == GROUP
    assert history[0]["changes"][0]["after"]["performance_id"] == ECHO_SET
    assert rows(db_path, "SELECT COUNT(*) AS count FROM group_schedule_revisions") == [{"count": 1}]

    admin = as_user(ALEX)
    admin.patch(path, json={"is_active": False}).raise_for_status()
    admin.patch(path, json={"is_active": True}).raise_for_status()
    assert patch_agenda(admin, path, saved["revision"], []).status_code == 409


def test_group_changes_leave_personal_snapshots_and_meetups_intact(as_user):
    admin = as_user(ALEX)
    path, schedule = empty_schedule(admin)
    performance = item(schedule["id"], ECHO_SET)
    dinner = {**item(schedule["id"], item_type="break", start="16:00", end="16:30"), "break_name": "Dinner"}
    saved = patch_agenda(admin, path, schedule["revision"], [performance, dinner])
    assert saved.status_code == 200, saved.text
    saved = saved.json()
    mine_path = BASE + "/personal-schedule"
    custom = item(schedule["id"], ECHO_SET, start="14:15", end="14:20")
    personal = as_user(JORDAN).patch(mine_path, json={"items": [custom]}).json()
    admin_snapshot = as_user(ALEX).patch(mine_path, json={"items": [item(schedule["id"], ECHO_SET)]}).json()
    as_user(SAM).patch(mine_path, json={"items": []}).raise_for_status()
    meetup = as_user(JORDAN).post(BASE + "/meetups", json={"location": "Gate", "meetup_time": NOW}).json()
    as_user(DANIEL).post(BASE + f"/meetups/{meetup['id']}/respond", json={"response": "yes"}).raise_for_status()
    admin = as_user(ALEX)
    assert patch_agenda(admin, path, saved["revision"], [custom]).status_code == 422
    distant = item(schedule["id"], LUMEN_SET, start="15:10", end="15:15", item_id=performance["id"])
    rejected = patch_agenda(admin, path, saved["revision"], [distant, dinner], allow_walking_conflicts=True)
    assert rejected.status_code == 422 and "overlap the original event" in rejected.json()["message"]
    # Rejected edits leave the agenda alone; attendance moved with the personal saves above.
    current = admin.get(path).json()
    assert {**current, "attendance": None} == {**saved, "attendance": None}

    replacement = item(schedule["id"], NOVA_SET, start="14:10", end="14:15", item_id=performance["id"])
    changed_break = {**dinner, "break_name": "Refill", "break_location": "Gate"}
    edited = patch_agenda(admin, path, saved["revision"], [replacement, changed_break])
    assert edited.status_code == 200, edited.text
    edited = edited.json()
    assert as_user(JORDAN).get(mine_path).json() == personal
    assert as_user(JORDAN).get(mine_path + "/history").json()
    assert as_user(ALEX).get(mine_path).json() == admin_snapshot
    assert as_user(SAM).get(mine_path).json() == []
    inherited = as_user(DANIEL).get(mine_path).json()
    assert [(row["performance_id"], row["break_name"]) for row in inherited] == [(NOVA_SET, None), (None, "Refill")]
    assert inherited[0]["start_time"] == "2026-11-12T14:10:00Z"
    assert len(edited["items"]) == 2
    admin = as_user(ALEX)
    cleared = patch_agenda(admin, path, edited["revision"], [])
    assert cleared.status_code == 200 and cleared.json()["items"] == []
    assert as_user(DANIEL).get(mine_path).json() == []
    meetup_after = as_user(DANIEL).get(BASE + "/meetups").json()[0]
    assert meetup_after == {**meetup, "my_response": "yes", "accepted_count": 1, "member_responses": {DANIEL: "yes"}}
    assert as_user(JORDAN).get(mine_path).json() == personal


def test_meetup_rsvp_roster_shares_replies_with_current_group_members(as_user):
    path = BASE + "/meetups"
    meetup = as_user(ALEX).post(path, json={"location": "Gate", "meetup_time": NOW}).json()
    for user_id, reply in [(ALEX, "yes"), (SAM, "maybe"), (JORDAN, "no")]:
        as_user(user_id).post(f"{path}/{meetup['id']}/respond", json={"response": reply}).raise_for_status()
    member_meetup = as_user(DANIEL).get(path).json()[0]
    assert member_meetup["member_responses"] == {ALEX: "yes", SAM: "maybe", JORDAN: "no"}
    assert member_meetup["my_response"] is None
    assert member_meetup["accepted_count"] == 1
    assert as_user(EVE).get(path).status_code == 403


def test_group_split_rows_are_retained_and_cannot_be_edited_individually(as_user, db_path):
    admin = as_user(ALEX)
    path, schedule = empty_schedule(admin)
    sid = schedule["id"]
    split = [item(sid, ECHO_SET, user_id=user) for user in (SAM, JORDAN)]
    with transaction(db_path) as db:
        db.executemany(
            """INSERT INTO schedule_items (id, schedule_id, performance_id, user_id, item_type, start_time, end_time)
               VALUES (:id, :schedule_id, :performance_id, :user_id, :item_type, :start_time, :end_time)""", split,
        )
    inherited = as_user(JORDAN).get(BASE + "/personal-schedule").json()
    assert inherited[0]["is_inherited"] is True
    as_user(JORDAN).patch(BASE + "/personal-schedule", json={
        "items": [{**inherited[0], "id": str(uuid4())}],
    }).raise_for_status()
    admin = as_user(ALEX)
    assert patch_agenda(admin, path, schedule["revision"], split[:1]).status_code == 422
    added = item(sid, item_type="break", start="16:00", end="16:30")
    saved = patch_agenda(admin, path, schedule["revision"], [*split, added])
    assert saved.status_code == 200, saved.text
    saved = saved.json()
    owners = {row["id"]: row["user_id"] for row in saved["items"] if row["performance_id"] == ECHO_SET}
    assert owners == {row["id"]: row["user_id"] for row in split}
    updated = [{**row, "end_time": "2026-11-12T14:10:00Z"} for row in split]
    assert patch_agenda(admin, path, saved["revision"], [*updated, added]).status_code == 200
    assert as_user(JORDAN).get(BASE + "/personal-schedule").json()[0]["end_time"] == inherited[0]["end_time"]
    assert as_user(SAM).get(BASE + "/personal-schedule").json()[0]["end_time"] == "2026-11-12T14:10:00Z"


def test_group_actual_windows_and_walking_override(as_user, db_path):
    admin = as_user(ALEX)
    path, schedule = empty_schedule(admin)
    sid = schedule["id"]
    first = item(sid, ECHO_SET, end="14:55")
    second = item(sid, LUMEN_SET, start="15:00", end="15:05")
    foreign = item(sid, FOREIGN_SET, start="20:00", end="21:00")
    assert patch_agenda(admin, path, schedule["revision"], [foreign]).status_code == 422
    short_walk = patch_agenda(admin, path, schedule["revision"], [first, second])
    assert short_walk.status_code == 422 and "Walking time warning" in short_walk.json()["message"]
    overlapping = item(sid, item_type="break", start="14:50", end="15:05")
    collision = patch_agenda(admin, path, schedule["revision"], [first, second, overlapping], allow_walking_conflicts=True)
    assert collision.status_code == 422 and "overlap" in collision.json()["message"]
    saved = patch_agenda(admin, path, schedule["revision"], [first, second], allow_walking_conflicts=True)
    assert saved.status_code == 200, saved.text
    assert saved.json()["items"][1]["end_time"] == "2026-11-12T15:05:00Z"
    assert rows(db_path, "SELECT end_time FROM performances WHERE id=?", (LUMEN_SET,))[0]["end_time"].startswith("2026-11-12T16:00")


def test_group_break_markers_revision_and_rollback(as_user, db_path):
    from backend.tests.test_festival_maps import image_bytes, pin
    import sqlite3

    admin = as_user(ALEX)
    path, schedule = empty_schedule(admin)
    sid = schedule["id"]
    map_path = f"/api/v1/festivals/{uid(10)}/map"
    with transaction(db_path) as db:
        db.execute("UPDATE festivals SET created_by=? WHERE id IN (?,?)", (ALEX, uid(10), uid(11)))
    other_map = admin.put(f"/api/v1/festivals/{uid(11)}/map", content=image_bytes()).json()["id"]
    initial_map = admin.put(map_path, content=image_bytes()).json()["id"]
    refresh = {**item(sid, item_type="break", start="16:00", end="16:30"), "break_name": "Water"}
    for invalid in ({"map_id": initial_map, "x": 0.5}, pin(initial_map, 1.5), pin(other_map)):
        assert patch_agenda(admin, path, schedule["revision"], [{**refresh, "marker": invalid}]).status_code == 422
    marked = {**refresh, "marker": pin(initial_map)}
    saved = patch_agenda(admin, path, schedule["revision"], [marked])
    assert saved.status_code == 200, saved.text
    saved = saved.json()
    mine_path = BASE + "/personal-schedule"
    private = as_user(SAM).patch(mine_path, json={"items": [{**marked, "id": str(uuid4())}]}).json()
    admin = as_user(ALEX)
    latest_map = admin.put(map_path, content=image_bytes()).json()["id"]
    assert patch_agenda(admin, path, saved["revision"], [marked]).json() == saved
    nonfinite = {**agenda_item(marked), "marker": pin(latest_map, float("nan"))}
    response = admin.patch(path + "/agenda", content=json.dumps({
        "expected_revision": saved["revision"], "items": [nonfinite],
    }), headers={"content-type": "application/json"})
    assert response.status_code == 422
    stale = {**marked, "marker": pin(initial_map, 0.5)}
    assert patch_agenda(admin, path, saved["revision"], [stale]).status_code == 422
    moved = {**marked, "marker": pin(latest_map, 0.5)}
    updated = patch_agenda(admin, path, saved["revision"], [moved]).json()
    assert updated["items"][0]["marker"] == moved["marker"]
    history = admin.get(path + "/history").json()
    assert history[0]["changes"][0]["before"]["marker"] == marked["marker"]
    assert history[0]["changes"][0]["after"]["marker"] == moved["marker"]
    with transaction(db_path) as db:
        db.execute("""CREATE TRIGGER fail_group_revision BEFORE INSERT ON group_schedule_revisions
                      BEGIN SELECT RAISE(ABORT, 'test group revision failure'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="test group revision failure"):
        patch_agenda(admin, path, updated["revision"], [refresh])
    assert admin.get(path).json() == updated
    assert admin.get(path + "/history").json() == history
    with transaction(db_path) as db:
        db.execute("DROP TRIGGER fail_group_revision")
    cleared = patch_agenda(admin, path, updated["revision"], [refresh]).json()
    assert cleared["items"][0]["marker"] is None
    assert as_user(SAM).get(mine_path).json() == private


def test_group_break_time_is_reserved_and_hard_walking_limit_cannot_be_overridden(as_user):
    admin = as_user(ALEX)
    path, schedule = empty_schedule(admin)
    sid = schedule["id"]
    first = item(sid, ECHO_SET, end="14:45")
    rest = item(sid, item_type="break", start="14:45", end="14:55")
    second = item(sid, LUMEN_SET, start="15:00", end="15:10")
    draft = [first, rest, second]
    warning = patch_agenda(admin, path, schedule["revision"], draft, walking_minutes=5)
    assert warning.status_code == 422 and "Walking time warning" in warning.json()["message"]
    admin.post(BASE + "/constraints", json={
        "type": "max_walking_time",
        "parameters_json": json.dumps({"max_minutes": 5}),
    }).raise_for_status()
    invalid = patch_agenda(admin, path, schedule["revision"], draft, allow_walking_conflicts=True)
    assert invalid.status_code == 422 and "walking limit" in invalid.json()["message"]


def test_group_can_preserve_simultaneous_performances_in_generated_splits(as_user, db_path):
    admin = as_user(ALEX)
    path, schedule = empty_schedule(admin)
    sid = schedule["id"]
    split = [item(sid, ECHO_SET, user_id=JORDAN),
             item(sid, LUMEN_SET, user_id=SAM, start="14:30", end="15:30")]
    with transaction(db_path) as db:
        db.execute("UPDATE performances SET start_time=? WHERE id=?", (split[1]["start_time"], LUMEN_SET))
        db.executemany(
            """INSERT INTO schedule_items (id, schedule_id, performance_id, user_id, item_type, start_time, end_time)
               VALUES (:id, :schedule_id, :performance_id, :user_id, :item_type, :start_time, :end_time)""", split,
        )
    rest = item(sid, item_type="break", start="16:00", end="16:30")
    saved = patch_agenda(admin, path, schedule["revision"], [*split, rest])
    assert saved.status_code == 200, saved.text
    additions = [row for row in saved.json()["items"] if row["item_type"] == "break"]
    assert len(additions) == 1 and additions[0]["user_id"] is None


# ---------------------------------------------------------------- group attendance

def group_view(client, schedule_id):
    response = client.get(f"{BASE}/schedules/{schedule_id}")
    assert response.status_code == 200, response.text
    return response.json()


def save_personal(as_user, member, items):
    response = as_user(member).patch(f"{BASE}/personal-schedule", json={"items": items})
    assert response.status_code == 200, response.text


def test_attendance_hides_sets_nobody_attends_and_lists_only_attendees(as_user):
    schedule, _ = applied(as_user, "max_together")
    sid = schedule["id"]
    shared = group_view(as_user(ALEX), sid)["items"]
    nova = next(row for row in shared if row["performance_id"] == NOVA_SET)

    # Before anyone edits, everyone inherits the shared Nova set.
    before = next(row for row in group_view(as_user(SAM), sid)["attendance"] if row["performance_id"] == NOVA_SET)
    assert before["attendee_ids"] == [ALEX, SAM, JORDAN, DANIEL] and before["is_inherited"] is True

    for member in (ALEX, SAM):
        save_personal(as_user, member, [item(sid, NOVA_SET)])
    for member in (JORDAN, DANIEL):
        save_personal(as_user, member, [])

    view = group_view(as_user(JORDAN), sid)
    assert [row["performance_id"] for row in view["attendance"]] == [NOVA_SET]
    entry = view["attendance"][0]
    assert entry["attendee_ids"] == [ALEX, SAM]
    assert entry["id"] == nova["id"] and entry["is_inherited"] is True and entry["user_id"] is None
    # The editable shared agenda itself is untouched.
    assert view["items"] == shared

    for member in (ALEX, SAM):
        save_personal(as_user, member, [])
    view = group_view(as_user(ALEX), sid)
    assert view["attendance"] == [] and view["items"] == shared


def test_attendance_reports_a_four_way_split_with_one_attendee_each(as_user):
    schedule, _ = applied(as_user, "max_together")
    sid = schedule["id"]
    food = {**item(sid, item_type="break", start="14:00", end="14:45"), "break_name": "Food"}
    merch = {**item(sid, item_type="break", start="14:15", end="15:00"), "break_name": "Merch"}
    save_personal(as_user, ALEX, [item(sid, NOVA_SET)])
    save_personal(as_user, SAM, [item(sid, ECHO_SET)])
    save_personal(as_user, JORDAN, [food])
    save_personal(as_user, DANIEL, [merch])

    attendance = group_view(as_user(ALEX), sid)["attendance"]
    by_attendee = {tuple(row["attendee_ids"]): row for row in attendance}
    assert set(by_attendee) == {(ALEX,), (SAM,), (JORDAN,), (DANIEL,)}
    assert by_attendee[(ALEX,)]["performance_id"] == NOVA_SET
    assert by_attendee[(SAM,)]["performance_id"] == ECHO_SET
    assert by_attendee[(JORDAN,)]["break_name"] == "Food" and by_attendee[(JORDAN,)]["is_inherited"] is False
    assert by_attendee[(DANIEL,)]["break_name"] == "Merch"


def test_attendance_merges_partial_windows_of_the_same_set(as_user):
    schedule, _ = applied(as_user, "max_together")
    sid = schedule["id"]
    save_personal(as_user, ALEX, [item(sid, NOVA_SET, start="14:00", end="14:30")])
    save_personal(as_user, SAM, [item(sid, NOVA_SET, start="14:20", end="15:00")])
    for member in (JORDAN, DANIEL):
        save_personal(as_user, member, [])

    [entry] = group_view(as_user(ALEX), sid)["attendance"]
    assert entry["attendee_ids"] == [ALEX, SAM]
    assert (entry["start_time"], entry["end_time"]) == ("2026-11-12T14:00:00Z", "2026-11-12T15:00:00Z")
