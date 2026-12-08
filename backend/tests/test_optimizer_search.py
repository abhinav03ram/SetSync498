"""Regression coverage for deterministic scoring and alternative search."""
from datetime import datetime, timedelta, timezone
import json

from backend import scheduling_engine as engine
from backend.tests.test_scheduling_engine import A, B, data, perf, prefs, split_data


def details(option):
    return json.loads(option.details_json)


def rank(option):
    return (-option.score, details(option)["metrics"]["stage_changes"])


def required(artist, user=A):
    return {"user_id": user, "type": "required_artist", "parameters": {"artist_id": artist}}


def rest(start, end, minutes, stage=None):
    return {"user_id": A, "type": "break", "parameters": {
        "start": f"2026-11-12T{start}:00Z", "end": f"2026-11-12T{end}:00Z",
        "duration_minutes": minutes, "label": "rest", "stage_id": stage,
    }}


def test_identical_strategies_search_for_a_distinct_set():
    lineup = [
        perf("p1", "nova", "grove", "14:00", "15:00"),
        perf("p2", "echo", "canopy", "14:00", "15:00"),
    ]
    fixture = data(lineup, prefs({A: {"nova": "must_see", "echo": "interested"}}), [A])
    result = engine.generate_options_result(fixture)
    assert not result.diagnostics
    assert [details(o)["assignments"][A] for o in result.options] == [["p1"], ["p2"]]
    assert [o.score for o in result.options] == [3, 1]
    assert details(result.options[0])["same_as"] == ["max_must_sees", "max_together"]
    assert [details(o) for o in engine.generate_options(fixture)] == [details(o) for o in result.options]


def test_rank_ties_use_stage_changes_before_deterministic_schedule_content(monkeypatch):
    lineup = [
        perf("base", "nova", "grove", "12:00", "13:00"),
        perf("change", "echo", "canopy", "14:00", "15:00"),
        perf("same", "lumen", "grove", "14:00", "15:00"),
        perf("low", "vale", "grove", "14:00", "15:00"),
    ]

    def strategies(ctx):
        return {
            "balanced": {A: [ctx.by_id["base"], ctx.by_id["change"]]},
            "max_must_sees": {A: [ctx.by_id["base"], ctx.by_id["same"]]},
            "max_together": {A: [ctx.by_id["base"], ctx.by_id["low"]]},
        }

    monkeypatch.setattr(engine, "raw_strategies", strategies)
    fixture = data(lineup, prefs({A: {"nova": "must_see", "echo": "interested", "lumen": "interested"}}), [A])
    result = engine.generate_options_result(fixture)
    assert [rank(o) for o in result.options] == [(-4, 0), (-4, 1), (-3, 0)]
    assert [o.option_type for o in result.options] == ["max_must_sees", "balanced", "max_together"]


def test_selected_objective_preserves_its_strategy_and_rank():
    default = engine.generate_options(split_data())
    together = engine.generate_options(split_data(objective="max_together"))
    must = engine.generate_options(split_data(objective="max_must_sees"))
    assert len(default) == 3
    assert {o.option_type for o in together} == {"max_together", "max_must_sees"}
    assert {o.option_type for o in must} == {"balanced", "max_must_sees"}
    assert [rank(o) for o in together] == sorted(rank(o) for o in together)


def test_exact_search_finds_partial_attendance_with_required_rest():
    lineup = [
        perf("p1", "nova", "grove", "14:00", "15:00"),
        perf("p2", "echo", "canopy", "14:50", "15:50"),
    ]
    result = engine.generate_options_result(data(
        lineup, [], [A], constraints=[required("nova"), required("echo"), rest("14:30", "14:50", 20, "grove")],
    ))
    assert len(result.options) == 1
    option = details(result.options[0])
    assert option["assignments"] == {A: ["p1", "p2"]}
    assert [(row["item_type"], row["start_time"][11:16], row["end_time"][11:16]) for row in option["items"]] == [
        ("performance", "14:00", "14:30"), ("break", "14:30", "14:50"), ("performance", "15:00", "15:30"),
    ]
    assert [d.code for d in result.diagnostics] == ["no_distinct_alternative"]


def test_exact_search_proves_no_alternative_or_reports_limit(monkeypatch):
    # Echo overlaps all of Nova. Even attending half of each set leaves only 20 minutes of Echo
    # after the walk, so proving that no alternative exists needs the exact timing search.
    fixture = data([perf("p1", "nova", "grove", "14:00", "15:00"), perf("p2", "echo", "canopy", "14:00", "15:00")],
                   [], [A], constraints=[required("nova")])
    result = engine.generate_options_result(fixture)
    assert len(result.options) == 1
    assert [d.code for d in result.diagnostics] == ["no_distinct_alternative"]

    monkeypatch.setattr(engine, "SearchBudget", lambda: budget_type(remaining=0))
    limited = engine.generate_options_result(fixture)
    assert len(limited.options) == 1
    assert [d.code for d in limited.diagnostics] == ["search_limit"]


budget_type = engine.SearchBudget


def test_overnight_stage_reset_and_midnight_adjacency():
    lineup = [
        perf("p1", "nova", "grove", "23:00", "23:45"),
        perf("p2", "echo", "canopy", "00:00", "01:00"),
        perf("p3", "vale", "grove", "16:00", "17:00"),
    ]
    for slot in lineup[1:]:
        slot["start_time"] = slot["start_time"].replace("11-12", "11-13")
        slot["end_time"] = slot["end_time"].replace("11-12", "11-13")
    # Required sets force the cross-midnight transition but permit the afternoon reset.
    fixture = data(lineup, [], [A], constraints=[required("nova"), required("echo"), required("vale")])
    result = engine.generate_options_result(fixture)
    assert len(result.options) == 1
    assert details(result.options[0])["metrics"]["stage_changes"] == 1


def test_realistic_lineup_search_is_deterministic_and_valid():
    start = datetime(2026, 11, 12, 12, tzinfo=timezone.utc)
    lineup = []
    for index in range(120):
        at = start + timedelta(minutes=40 * (index // 6))
        lineup.append({
            "id": f"p{index}", "artist_id": f"a{index}", "stage_id": f"s{index % 6}",
            "start_time": at.isoformat(), "end_time": (at + timedelta(minutes=35)).isoformat(),
        })
    users = [A, B, "c", "d", "e", "f"]
    preferences = prefs({uid: {p["artist_id"]: "interested" for p in lineup if p["stage_id"] == "s0"} for uid in users})
    fixture = data(lineup, preferences, users)
    ctx = engine.build_context(fixture)
    options = engine.generate_options(fixture)
    assert len(options) >= 2
    rows = [details(o)["items"] for o in options]
    assert len({engine.canonical_items(row) for row in rows}) == len(options)
    assert all(not engine.validate_items(ctx, row) for row in rows)


def test_alternative_can_place_rest_on_opposite_side_of_the_same_set():
    lineup = [perf("p1", "nova", "grove", "14:00", "15:00")]
    fixture = data(lineup, prefs({A: {"nova": "must_see"}}), [A],
                   constraints=[required("nova"), rest("14:00", "15:00", 30)])
    result = engine.generate_options_result(fixture)
    assert not result.diagnostics
    assert len(result.options) == 2
    assert {tuple(row["item_type"] for row in details(o)["items"]) for o in result.options} == {
        ("performance", "break"), ("break", "performance"),
    }
    assert all(o.score == 1.5 for o in result.options)


def test_small_rest_and_walk_cases_match_exhaustive_reference():
    # Minutes are measured from 14:00. Each 20-minute set must be attended for at least 10 minutes.
    lineup = [
        perf("p1", "nova", "grove", "14:00", "14:20"),
        perf("p2", "echo", "canopy", "14:20", "14:40"),
    ]
    for duration in (5, 10, 11, 15, 25):
        for walk in (0, 5, 10, 11, 21):
            patterns = set()
            for first_start in range(11):
                for second_start in range(20, 31):
                    between_start, between_end = first_start + 10, second_start
                    for break_start in range(40 - duration + 1):
                        break_end = break_start + duration
                        if break_end <= first_start and between_end - between_start >= walk:
                            patterns.add("before")
                        if break_start >= between_end + 10 and between_end - between_start >= walk:
                            patterns.add("after")
                        if break_start >= between_start and break_end <= between_end and max(
                            break_start - between_start, between_end - break_end,
                        ) >= walk:
                            patterns.add("between")

            result = engine.generate_options_result(data(
                lineup, [], [A],
                constraints=[required("nova"), required("echo"), rest("14:00", "14:40", duration)],
                walking_minutes=walk,
            ))
            assert len(result.options) == min(2, len(patterns)), (duration, walk, patterns)
