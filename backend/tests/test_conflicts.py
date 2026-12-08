"""Conflict detection and validated recommendations (Trello #27), through the real endpoint.

A controlled lineup in UTC with a 10-minute walk between stages:

    Grove   Nova  14:00-15:00   Lumen 15:00-16:00
    Canopy  Echo  14:30-15:30   Kite  15:05-16:05   Echo (again) 16:00-17:00
    Meadow  Vale  15:40-16:40
"""
import json
from uuid import uuid4

import pytest

from backend.database import transaction
from backend.main import app
from backend.dependencies import current_user
from backend.scheduling_engine import parse_time
from backend.seed import seed, uid

GROUP = uid(50)
ALEX, SAM, OUTSIDER = uid(1), uid(2), uid(99)
GROVE, CANOPY, MEADOW = uid(20), uid(21), uid(22)
NOVA, ECHO, ECHO2, LUMEN, VALE, KITE = uid(240), uid(241), uid(242), uid(243), uid(244), uid(245)
ARTISTS = {"Nova": uid(230), "Echo": uid(231), "Lumen": uid(232), "Vale": uid(233), "Kite": uid(234)}
LINEUP = [
    (NOVA, "Nova", GROVE, "14:00", "15:00"), (ECHO, "Echo", CANOPY, "14:30", "15:30"),
    (ECHO2, "Echo", CANOPY, "16:00", "17:00"), (LUMEN, "Lumen", GROVE, "15:00", "16:00"),
    (VALE, "Vale", MEADOW, "15:40", "16:40"), (KITE, "Kite", CANOPY, "15:05", "16:05"),
]
BASE = f"/api/v1/groups/{GROUP}"
EXPLAIN = BASE + "/ai/explain-conflict"


def at(clock, day=12):
    return f"2026-11-{day}T{clock}:00+00:00"


@pytest.fixture
def api(client, db_path):
    seed(db_path)
    with transaction(db_path) as db:
        db.execute("UPDATE festivals SET timezone='UTC' WHERE id=?", (uid(10),))
        db.execute("DELETE FROM artist_preferences WHERE group_id=?", (GROUP,))
        db.execute("DELETE FROM performances WHERE festival_id=?", (uid(10),))
        db.execute("INSERT INTO stages(id,festival_id,name,location) VALUES (?,?,?,?)", (MEADOW, uid(10), "Meadow", "Demo"))
        for name, artist_id in ARTISTS.items():
            db.execute("INSERT INTO artists VALUES (?,?,?)", (artist_id, name, None))
        for pid, name, stage, start, end in LINEUP:
            db.execute("INSERT INTO performances(id,festival_id,artist_id,stage_id,start_time,end_time) VALUES (?,?,?,?,?,?)",
                       (pid, uid(10), ARTISTS[name], stage, at(start), at(end)))

    def login(user_id):
        app.dependency_overrides[current_user] = lambda: {"id": user_id}
        return client

    login(ALEX)
    yield login, db_path
    app.dependency_overrides.clear()


def item(pid, start=None, end=None, day=12, **extra):
    _, _, _, set_start, set_end = next(p for p in LINEUP if p[0] == pid)
    return {"item_type": "performance", "performance_id": pid, "start_time": at(start or set_start, day),
            "end_time": at(end or set_end, day), **extra}


def rest(start, end, name="Dinner"):
    return {"item_type": "break", "break_name": name, "start_time": at(start), "end_time": at(end)}


def explain(client, items, focus=(), **extra):
    response = client.post(EXPLAIN, json={"performance_ids": list(focus), "items": items, "walking_minutes": 10, **extra})
    assert response.status_code == 200, response.text
    return response.json()


def constrain(db_path, kind, params, user=ALEX):
    with transaction(db_path) as db:
        db.execute("INSERT INTO scheduling_constraints VALUES (?,?,?,?,?)", (str(uuid4()), GROUP, user, kind, json.dumps(params)))


def kinds(conflict):
    return [(r["kind"], [c["performance_id"] for c in r["changes"]]) for r in conflict["recommendations"]]


# ---------------------------------------------------------------- detection

def test_overlap_uses_attendance_times_and_names_the_sets(api):
    client = api[0](ALEX)
    body = explain(client, [item(NOVA), item(ECHO)])
    conflict, = body["conflicts"]
    assert conflict["type"] == "overlap" and conflict["overlap_minutes"] == 30
    assert conflict["performance_ids"] == [NOVA, ECHO]
    assert conflict["message"] == "Nova at Grove (14:00-15:00) and Echo at Canopy (14:30-15:30) overlap for 30 min."
    assert body["schedule_source"] == "unsaved_edits"


def test_nonconsecutive_overlap_is_found():
    # Covered at engine level: a long attendance overlapping two later items.
    from backend.ai_explain import find_conflicts
    from backend.scheduling_engine import build_context
    performances = [{"id": "a", "artist_id": "a", "stage_id": "g", "start_time": at("14:00"), "end_time": at("16:00")},
                    {"id": "b", "artist_id": "b", "stage_id": "g", "start_time": at("14:30"), "end_time": at("14:50")},
                    {"id": "c", "artist_id": "c", "stage_id": "g", "start_time": at("15:00"), "end_time": at("15:30")}]
    ctx = build_context({"group_id": "1", "members": ["m"], "performances": performances, "preferences": [], "constraints": []})

    def entry(slot):
        return {"id": slot.id, "item_type": "performance", "slot": slot, "start": slot.start, "end": slot.end,
                "stage": slot.stage_id, "label": slot.artist_name, "break_name": None, "break_location": None, "synthetic": False}
    pairs = {(c["first"]["slot"].id, c["second"]["slot"].id) for c in find_conflicts(ctx, [entry(s) for s in ctx.slots])}
    assert pairs == {("a", "b"), ("a", "c")}


def test_valid_partial_attendance_is_not_a_conflict(api):
    # The official sets overlap, but leaving Nova at 14:20 leaves the 10-minute walk to Echo at 14:30.
    assert explain(api[0](ALEX), [item(NOVA, end="14:20"), item(ECHO)])["conflicts"] == []


@pytest.mark.parametrize("arrive,short", [("15:05", 5), ("15:10", None), ("15:15", None)])
def test_walking_shortfall_and_exact_boundary(api, arrive, short):
    body = explain(api[0](ALEX), [item(NOVA), item(KITE, start=arrive)])
    if short is None:
        assert body["conflicts"] == []
        return
    conflict, = body["conflicts"]
    assert conflict["type"] == "walking"
    assert (conflict["available_minutes"], conflict["required_walk_minutes"], conflict["shortfall_minutes"]) == (5, 10, 5)
    assert conflict["message"] == ("You leave Nova at Grove at 15:00, and Kite at Canopy starts at 15:05. "
                                   "That leaves 5 min to walk, but the walk takes 10 min (5 min short).")


def test_same_stage_back_to_back_needs_no_walk(api):
    assert explain(api[0](ALEX), [item(NOVA), item(LUMEN)])["conflicts"] == []


def test_break_inside_the_gap_counts_against_walking(api):
    # 20 minutes between sets, but a 15-minute rest leaves only 5 contiguous minutes to walk.
    body = explain(api[0](ALEX), [item(NOVA, end="14:45"), rest("14:47", "15:02"), item(KITE)])
    conflict, = body["conflicts"]
    assert conflict["type"] == "walking" and conflict["available_minutes"] == 3
    assert "Other plans take up part of that gap." in conflict["message"]


def test_members_at_simultaneous_sets_have_no_personal_conflict(api):
    login, db_path = api
    client = login(ALEX)
    schedule = client.post(BASE + "/schedules", json={"name": "Split"}).json()
    client.patch(f"{BASE}/schedules/{schedule['id']}", json={"is_active": True}).raise_for_status()
    with transaction(db_path) as db:
        db.executemany(
            "INSERT INTO schedule_items (id, schedule_id, performance_id, user_id, item_type, start_time, end_time) VALUES (?,?,?,?,?,?,?)",
            [(uid(700), schedule["id"], NOVA, ALEX, "performance", at("14:00"), at("15:00")),
             (uid(701), schedule["id"], ECHO, SAM, "performance", at("14:30"), at("15:30"))])
    for user in (ALEX, SAM):
        body = login(user).post(EXPLAIN, json={"performance_ids": []}).json()
        assert body["schedule_source"] == "saved_plan" and body["conflicts"] == []


def test_overnight_sets_use_dates_and_the_morning_reset(api):
    login, db_path = api
    with transaction(db_path) as db:
        db.executemany("INSERT INTO performances(id,festival_id,artist_id,stage_id,start_time,end_time) VALUES (?,?,?,?,?,?)", [
            (uid(250), uid(10), ARTISTS["Vale"], GROVE, at("23:30"), at("00:30", 13)),
            (uid(251), uid(10), ARTISTS["Kite"], CANOPY, at("00:35", 13), at("01:30", 13)),
            (uid(252), uid(10), ARTISTS["Lumen"], CANOPY, at("12:00", 13), at("13:00", 13)),
        ])
    late = {"item_type": "performance", "performance_id": uid(250), "start_time": at("23:30"), "end_time": at("00:30", 13)}
    after = {"item_type": "performance", "performance_id": uid(251), "start_time": at("00:35", 13), "end_time": at("01:30", 13)}
    conflict, = explain(login(ALEX), [late, after])["conflicts"]
    # A multi-day lineup shows the weekday: the set crosses midnight into Friday.
    assert conflict["message"].startswith("You leave Vale at Grove at Fri 00:30, and Kite at Canopy starts at Fri 00:35.")
    # The next afternoon on another stage is after a night off: no walk is required.
    morning = {"item_type": "performance", "performance_id": uid(252), "start_time": at("12:00", 13), "end_time": at("13:00", 13)}
    assert explain(login(ALEX), [late, morning])["conflicts"] == []


# ---------------------------------------------------------------- recommendations

def test_recommendations_keep_both_sets_or_use_another_set_by_the_artist(api):
    conflict, = explain(api[0](ALEX), [item(NOVA), item(ECHO)])["conflicts"]
    found = kinds(conflict)
    # Neither set alone can give up enough time, but both together can (each keeps at least half).
    assert ("shorten_both", [NOVA, ECHO]) in found
    both = next(r for r in conflict["recommendations"] if r["kind"] == "shorten_both")
    assert both["message"] == "Leave Nova at 14:50 and arrive at Echo at 15:00, with 10 minutes to walk between them."
    windows = [(parse_time(c["start_time"]), parse_time(c["end_time"])) for c in both["changes"]]
    assert windows == [(parse_time(at("14:00")), parse_time(at("14:50"))), (parse_time(at("15:00")), parse_time(at("15:30")))]
    assert ("other_set_same_artist", [ECHO2]) in found
    assert all(c["performance_id"] in {p[0] for p in LINEUP} for r in conflict["recommendations"] for c in r["changes"])
    # A proposed plan is the complete plan with the change applied.
    later = next(r for r in conflict["recommendations"] if r["kind"] == "other_set_same_artist")
    assert sorted(p["performance_id"] for p in later["proposed_items"]) == sorted([NOVA, ECHO2])


def test_partial_attendance_resolves_a_short_walk(api):
    conflict, = explain(api[0](ALEX), [item(NOVA), item(KITE)])["conflicts"]
    leave = next(r for r in conflict["recommendations"] if r["kind"] == "leave_earlier")
    assert leave["message"] == "Leave Nova at 14:55 instead of 15:00. That leaves the 10-minute walk to Canopy for Kite at 15:05."
    assert leave["resolves_all_conflicts"] is True
    assert leave["preference_change"] == 0  # unrated sets carry no points


def test_replacement_that_collides_with_a_third_set_is_rejected(api):
    # Vale at 15:40 blocks Echo's later set (16:00) and Lumen (15:00-16:00, too close to walk to Meadow).
    conflict = next(c for c in explain(api[0](ALEX), [item(NOVA), item(ECHO), item(VALE)])["conflicts"] if c["type"] == "overlap")
    swapped_in = {c["performance_id"] for r in conflict["recommendations"] for c in r["changes"] if c["action"] == "replace"}
    assert ECHO2 not in swapped_in and LUMEN not in swapped_in


def test_replacement_that_makes_the_next_set_unreachable_is_rejected(api):
    # Lumen ends at 16:00 at Grove; Vale starts at 15:40 at Meadow. Even a later Vale arrival at 16:05
    # leaves only 5 minutes after Lumen, so Lumen is not a valid stand-in for Echo.
    conflict = next(c for c in explain(api[0](ALEX), [item(NOVA), item(ECHO), item(VALE, start="16:05")])["conflicts"])
    swapped_in = {c["performance_id"] for r in conflict["recommendations"] for c in r["changes"] if c["action"] == "replace"}
    assert LUMEN not in swapped_in


def test_recommendation_must_leave_room_for_a_required_break(api):
    login, db_path = api
    constrain(db_path, "break", {"start": at("15:00"), "end": at("16:00"), "duration_minutes": 30, "label": "Dinner"})
    conflict, = explain(login(ALEX), [item(NOVA), item(ECHO)])["conflicts"]
    swapped_in = {c["performance_id"] for r in conflict["recommendations"] for c in r["changes"] if c["action"] == "replace"}
    # Lumen or Kite would fill the dinner window; Echo's later set leaves it free.
    assert LUMEN not in swapped_in and KITE not in swapped_in
    assert ECHO2 in swapped_in


def test_recommendations_respect_hard_artist_constraints(api):
    login, db_path = api
    constrain(db_path, "required_artist", {"artist_id": ARTISTS["Echo"]})
    constrain(db_path, "excluded_artist", {"artist_id": ARTISTS["Kite"]})
    conflict, = explain(login(ALEX), [item(NOVA), item(ECHO)])["conflicts"]
    for recommendation in conflict["recommendations"]:
        kept = {p["performance_id"] for p in recommendation["proposed_items"]}
        assert kept & {ECHO, ECHO2}, "the required artist is never dropped"
        assert KITE not in kept


def test_recommendation_cannot_take_the_time_of_a_required_meetup(api):
    login, db_path = api
    constrain(db_path, "meetup", {"location": "Meadow", "time": at("16:15")})
    conflict, = explain(login(ALEX), [item(NOVA), item(ECHO)])["conflicts"]
    swapped_in = {c["performance_id"] for r in conflict["recommendations"] for c in r["changes"]}
    assert ECHO2 not in swapped_in  # 16:00-17:00 would cover the 16:15 meetup
    # The meetup is part of the member's day but not returned as an item to save.
    assert all(p["item_type"] != "meetup" for r in conflict["recommendations"] for p in r["proposed_items"])


def test_no_alternative_is_stated_clearly(api):
    login, db_path = api
    with transaction(db_path) as db:
        db.execute("DELETE FROM performances WHERE id IN (?,?,?)", (ECHO2, LUMEN, KITE))
        db.execute("UPDATE performances SET start_time=?, end_time=? WHERE id=?", (at("14:00"), at("15:00"), ECHO))
    conflict, = explain(login(ALEX), [item(NOVA), {**item(ECHO), "start_time": at("14:00"), "end_time": at("15:00")}])["conflicts"]
    assert conflict["recommendations"] == []
    assert conflict["no_alternative_reason"].startswith("No suitable alternative")


def test_unrelated_conflicts_are_not_described_as_resolved(api):
    # Lumen and Vale overlap too; recommendations for Nova/Echo cannot claim the plan is now clear.
    body = explain(api[0](ALEX), [item(NOVA), item(ECHO), item(LUMEN, start="15:30"), item(VALE)], focus=[NOVA])
    conflict, = body["conflicts"]
    assert conflict["performance_ids"] == [NOVA, ECHO]
    assert conflict["recommendations"]
    assert all(r["resolves_all_conflicts"] is False for r in conflict["recommendations"])


def test_other_members_plans_and_foreign_sets_are_rejected(api):
    login, _ = api
    client = login(ALEX)
    assert client.post(EXPLAIN, json={"items": [{**item(NOVA), "user_id": SAM}]}).status_code == 403
    foreign = {"item_type": "performance", "performance_id": uid(1040), "start_time": "2027-06-01T20:00:00+00:00",
               "end_time": "2027-06-01T21:00:00+00:00"}
    assert client.post(EXPLAIN, json={"items": [foreign]}).status_code == 422
    assert client.post(EXPLAIN, json={"items": [item(NOVA, start="13:00")]}).status_code == 422
    assert login(OUTSIDER).post(EXPLAIN, json={"performance_ids": [NOVA]}).status_code == 403


def test_saved_plan_recommendation_can_be_saved_and_clears_the_conflict(api):
    login, db_path = api
    client = login(ALEX)
    schedule = client.post(BASE + "/schedules", json={"name": "Mine"}).json()
    client.patch(f"{BASE}/schedules/{schedule['id']}", json={"is_active": True}).raise_for_status()
    saved = client.patch(BASE + "/personal-schedule", json={"schedule_id": schedule["id"], "items": [
        {"id": str(uuid4()), "schedule_id": schedule["id"], **item(NOVA)},
        {"id": str(uuid4()), "schedule_id": schedule["id"], **item(KITE)},
    ]})
    assert saved.status_code == 200, saved.text
    body = client.post(EXPLAIN, json={"performance_ids": [], "walking_minutes": 10}).json()
    assert body["schedule_source"] == "saved_plan"
    conflict, = body["conflicts"]
    leave = next(r for r in conflict["recommendations"] if r["kind"] == "leave_earlier")
    # Explaining is read-only; the member saves the proposed plan explicitly.
    assert client.get(BASE + "/personal-schedule").json() == saved.json()
    plan = [{**p, "id": p["id"] or str(uuid4()), "schedule_id": schedule["id"]} for p in leave["proposed_items"]]
    assert client.patch(BASE + "/personal-schedule", json={"schedule_id": schedule["id"], "items": plan}).status_code == 200
    assert client.post(EXPLAIN, json={"performance_ids": [], "walking_minutes": 10}).json()["conflicts"] == []
