"""Hard feasibility and rest placement for generated schedule rows."""
from dataclasses import replace
from datetime import timedelta

import pytest

from backend import scheduling_engine as engine
from backend.tests.test_scheduling_engine import A, B, data, perf


def constraint(kind, user_id=A, **parameters):
    return {"type": kind, "user_id": user_id, "parameters": parameters}


def timestamp(clock):
    return f"2026-11-12T{clock}:00Z"


def required_break(start, end, minutes, user_id=A, label="rest"):
    return constraint("break", user_id, start=timestamp(start), end=timestamp(end), duration_minutes=minutes, label=label)


def required(artist, user_id=A):
    return constraint("required_artist", user_id, artist_id=artist)


def located_fixture(minutes=20, walk=10):
    performances = [perf("p1", "nova", "grove", "14:00", "15:00"),
                    perf("p2", "echo", "canopy", "15:30", "16:30")]
    rules = [required("nova"), required("echo"), required_break("15:00", "15:30", minutes)]
    return engine.build_context(data(performances, [], [A], rules, walking_minutes=walk))


@pytest.mark.parametrize(("minutes", "walk", "expected"), [(20, 10, True), (21, 10, False), (21, 9, True)])
def test_fixed_attendance_rest_reserves_walking(minutes, walk, expected):
    ctx = located_fixture(minutes, walk)
    member = ctx.members[0]
    plan = engine.plan_for_visits(ctx, member, [(slot, 0) for slot in ctx.slots])
    rows = engine.plan_items(ctx, {A: plan})
    issues = engine.validate_items(ctx, rows)
    assert bool(plan["breaks"]) is expected
    if expected:
        assert issues == []
        assert engine.parse_time(rows[1]["end_time"]) - engine.parse_time(rows[1]["start_time"]) == timedelta(minutes=minutes)
    else:
        assert {issue["code"] for issue in issues} == {"required_break"}


def test_validator_does_not_double_count_rest_as_walk():
    ctx = located_fixture(30)
    member = ctx.members[0]
    rule = member.breaks[0]
    plan = {"visits": [(slot, 0) for slot in ctx.slots], "breaks": [(rule, rule.start)]}
    issues = engine.validate_items(ctx, engine.plan_items(ctx, {A: plan}))
    assert [issue["code"] for issue in issues] == ["walking"]
    assert "separate from rest" in issues[0]["message"]


def test_overlapping_rest_windows_need_backtracking():
    # Both rules can first start at 15:00. The long one must go first even though
    # the short break has the earlier deadline.
    rules = [required_break("15:00", "15:55", 10, label="snack"),
             required_break("15:00", "16:00", 30, label="rest"),
             constraint("meetup", location="Gate", time=timestamp("15:30"))]
    ctx = engine.build_context(data([], [], [A], rules))
    plan = engine.plan_for_visits(ctx, ctx.members[0], [])
    assert [(rule.label, engine.clock(start, ctx.zone)) for rule, start in plan["breaks"]] == [
        ("rest", "15:00"), ("snack", "15:45")]
    assert engine.validate_items(ctx, engine.plan_items(ctx, {A: plan})) == []


def test_validator_handles_member_scope_partial_attendance_and_same_stage():
    performances = [perf("p1", "nova", "grove", "14:00", "15:00"),
                    perf("p2", "echo", "grove", "14:45", "15:30"),
                    perf("p3", "vale", "canopy", "14:00", "15:00")]
    ctx = engine.build_context(data(performances, [], [A, B], [
        required("nova"), required("echo"), required("vale", B),
        constraint("excluded_artist", B, artist_id="nova"),
        required_break("15:00", "15:30", 30, B),
    ]))
    first, last, split = (ctx.by_id[id] for id in ("p1", "p2", "p3"))
    first = replace(first, end=last.start, official_end=first.end)
    plans = {
        A: engine.plan_for_visits(ctx, ctx.members[0], [(first, 0), (last, 0)]),
        B: engine.plan_for_visits(ctx, ctx.members[1], [(split, 0)]),
    }
    rows = engine.plan_items(ctx, plans)
    assert engine.validate_items(ctx, rows) == []
    rows[0]["end_time"] = timestamp("14:20")
    assert "attendance_window" in {issue["code"] for issue in engine.validate_items(ctx, rows)}


def test_required_and_excluded_artist_conflict_regardless_of_constraint_order():
    performances = [perf("p1", "nova", "grove", "14:00", "15:00")]
    rules = [required("nova"), constraint("excluded_artist", artist_id="nova")]
    for order in [rules, rules[::-1]]:
        ctx = engine.build_context(data(performances, [], [A], order))
        issues = engine.validate_items(ctx, [])
        assert [issue["code"] for issue in issues] == ["required_artist"]
        assert "excluded artist" in issues[0]["message"]


def test_known_meetup_location_requires_travel_across_midnight():
    performances = [perf("p1", "nova", "grove", "23:00", "23:55")]
    rules = [constraint("meetup", location="Canopy", time="2026-11-13T00:04:00Z")]
    ctx = engine.build_context(data(performances, [], [A], rules, stages=[{"id": "canopy", "name": "Canopy"}]))
    plan = engine.plan_for_visits(ctx, ctx.members[0], [(ctx.slots[0], 0)])
    rows = engine.plan_items(ctx, {A: plan})
    assert [issue["code"] for issue in engine.validate_items(ctx, rows)] == ["walking"]
    rows[0]["end_time"] = timestamp("23:54")
    assert engine.validate_items(ctx, rows) == []


def test_located_break_moves_to_allow_travel():
    performances = [perf("p1", "nova", "grove", "14:00", "15:00"),
                    perf("p2", "echo", "canopy", "16:00", "17:00")]
    rule = required_break("15:00", "16:00", 30)
    rule["parameters"]["stage_id"] = "canopy"
    ctx = engine.build_context(data(performances, [], [A], [rule]))
    plan = engine.plan_for_visits(ctx, ctx.members[0], [(slot, 0) for slot in ctx.slots])
    assert [(rule.stage_id, start) for rule, start in plan["breaks"]] == [
        ("canopy", engine.parse_time(timestamp("15:10")))]
    assert engine.validate_items(ctx, engine.plan_items(ctx, {A: plan})) == []


def test_time_window_limits_actual_attendance_and_required_rest():
    performances = [perf("p1", "nova", "grove", "14:00", "15:00")]
    window = constraint("time_window", end=timestamp("14:40"))
    ctx = engine.build_context(data(performances, [], [A], [required("nova"), window]))
    first = ctx.slots[0]
    full = {"visits": [(first, 0)], "breaks": []}
    assert [issue["code"] for issue in engine.validate_items(ctx, engine.plan_items(ctx, {A: full}))] == ["time_window"]
    partial = {"visits": [(replace(first, end=engine.parse_time(timestamp("14:40")), official_end=first.end), 0)],
               "breaks": []}
    assert engine.validate_items(ctx, engine.plan_items(ctx, {A: partial})) == []

    ctx = engine.build_context(data(performances, [], [A], [window, required_break("14:30", "15:00", 20)]))
    assert "cannot fit inside the requested arrival and departure times" in engine.validate_items(ctx, [])[0]["message"]


def test_invalid_hard_break_parameters_are_reported():
    ctx = engine.build_context(data([], [], [A], [
        required_break("15:00", "15:29", 30),
    ]))
    assert "break does not fit its window" in engine.validate_items(ctx, [])[0]["message"]

    rule = required_break("15:00", "15:30", 30)
    rule["parameters"]["stage_id"] = "deleted"
    ctx = engine.build_context(data([], [], [A], [rule]))
    assert "break stage is no longer available" in engine.validate_items(ctx, [])[0]["message"]
