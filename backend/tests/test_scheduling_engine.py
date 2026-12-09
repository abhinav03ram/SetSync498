"""Unit tests for the pure scheduling engine (no HTTP)."""
import json
from uuid import UUID

import pytest

from backend import scheduling, scheduling_engine as engine
from backend.database import transaction
from backend.models import ScheduleOption
from backend.schemas import ConstraintCreateRequest
from backend.seed import seed, uid

GROUP = uid(50)
A, B, C, D = "a", "b", "c", "d"


def perf(pid, artist, stage, start, end):
    return {"id": pid, "artist_id": artist, "artist_name": artist.title(), "stage_id": stage,
            "stage_name": stage.title(), "start_time": f"2026-11-12T{start}:00+00:00", "end_time": f"2026-11-12T{end}:00+00:00"}


def prefs(table):
    return [{"user_id": u, "artist_id": a, "priority": p} for u, row in table.items() for a, p in row.items()]


def data(performances, preferences, members, constraints=(), **extra):
    return {"group_id": str(UUID(int=7)), "members": list(members), "performances": performances,
            "preferences": preferences, "constraints": list(constraints), **extra}


def details(options):
    return {o.option_type: json.loads(o.details_json) for o in options}


def member(d, user_id):
    return next(m for m in d["members"] if m["user_id"] == user_id)


# Three members want to stay together; C has a must-see that clashes with the group.
SPLIT_FESTIVAL = [
    perf("p1", "nova", "grove", "14:00", "15:00"),
    perf("p2", "echo", "canopy", "14:00", "15:00"),
    perf("p3", "lumen", "grove", "15:00", "16:00"),
    perf("p4", "vale", "canopy", "15:00", "16:00"),
]
SPLIT_PREFS = prefs({
    A: {"nova": "must_see", "lumen": "skip", "vale": "interested"},
    B: {"nova": "interested", "lumen": "interested"},
    C: {"nova": "interested", "echo": "must_see", "lumen": "interested"},
    D: {"nova": "interested", "lumen": "interested"},
})


def split_data(**extra):
    return data(SPLIT_FESTIVAL, SPLIT_PREFS, [A, B, C, D], **extra)


def test_three_distinct_strategies():
    options = engine.generate_options(split_data())
    assert sorted(o.option_type for o in options) == ["balanced", "max_must_sees", "max_together"]
    assert [o.score for o in options] == sorted((o.score for o in options), reverse=True)  # ranked by preference score
    plans = details(options)
    assignments = [json.dumps(d["assignments"], sort_keys=True) for d in plans.values()]
    assert len(set(assignments)) == 3
    together = plans["max_together"]
    assert len({tuple(ids) for ids in together["assignments"].values()}) == 1
    assert together["metrics"]["shared_ratio"] == 1.0
    assert plans["max_must_sees"]["metrics"]["must_sees_covered"] == 2
    assert plans["max_must_sees"]["assignments"][C][0] == "p2"
    assert plans["balanced"]["assignments"][A] == ["p1"]  # not Lumen (marked skip), not Vale (no time to walk there)
    assert any("Misses must-see Echo" in t for t in member(together, C)["tradeoffs"])
    assert any("marked skip" in t for t in member(together, A)["tradeoffs"])


def test_option_shape_and_scores():
    for option in engine.generate_options(split_data()):
        assert isinstance(option, ScheduleOption) and option.schedule_id is None
        d = json.loads(option.details_json)
        for key in ("strategy", "label", "summary", "selected_performance_ids", "together_performance_ids",
                    "assignments", "members", "metrics", "items", "feasibility", "assumptions"):
            assert key in d
        assert d["feasibility"]["feasible"] and d["feasibility"]["problems"] == []
        assert option.score == d["metrics"]["total_score"]
        assert option.score == pytest.approx(sum(m["score"] for m in d["members"]), abs=0.02)
        assert d["assumptions"]["weights"] == {"must_see": 3.0, "interested": 1.0, "skip": -2.0, "unrated": 0.0}
        # Items everyone shares are stored once with user_id None.
        shared = [i for i in d["items"] if i["user_id"] is None]
        assert {i["performance_id"] for i in shared} == set(d["together_performance_ids"])


def test_deterministic():
    first = details(engine.generate_options(split_data()))
    second = details(engine.generate_options(split_data()))
    assert first == second


def test_score_schedule_weights():
    result = engine.score_schedule({A: ["p1", "p3", "p4"], C: ["p2"]}, SPLIT_FESTIVAL, SPLIT_PREFS)
    assert result["members"][A]["points"] == 3 - 2 + 1
    assert result["members"][A]["skips_attended"] == ["p3"]
    assert result["members"][C]["points"] == 3 and result["members"][C]["missed_must_see_artist_ids"] == []
    assert result["total"] == 5
    everyone = engine.score_schedule(["p2"], SPLIT_FESTIVAL, SPLIT_PREFS, members=[A, B])
    assert everyone["members"][A]["points"] == 0  # unrated
    assert everyone["members"][A]["missed_must_see_artist_ids"] == ["nova"]


def test_score_fairness():
    plans = details(engine.generate_options(split_data()))
    for d in plans.values():
        for m in d["members"]:
            assert 0.0 <= m["satisfaction"] <= 1.0
            assert m["score"] <= m["ideal_score"] + 1e-6
        assert d["metrics"]["fairness"] == min(m["satisfaction"] for m in d["members"])
    # Forcing everyone together costs C their must-see; the balanced plan is fairer.
    assert plans["balanced"]["metrics"]["fairness"] >= plans["max_together"]["metrics"]["fairness"]
    assert plans["balanced"]["metrics"]["total_score"] > plans["max_together"]["metrics"]["total_score"]


def test_no_member_double_booked():
    festival = [perf(f"s{h}{st}", f"artist{h}{st}", st, f"{h}:00", f"{h}:45") for h in range(12, 20) for st in ("grove", "canopy", "meadow")]
    table = {m: {p["artist_id"]: ["must_see", "interested", "skip", "interested"][(i + j) % 4] for j, p in enumerate(festival)}
             for i, m in enumerate([A, B, C, D])}
    for option in engine.generate_options(data(festival, prefs(table), [A, B, C, D])):
        d = json.loads(option.details_json)
        for m in [A, B, C, D]:
            mine = engine.member_items(d["items"], m)
            assert engine.detect_conflicts(mine, walking_minutes=0) == []


def test_a_set_is_only_planned_when_the_walk_fits():
    festival = [perf("p1", "nova", "grove", "14:00", "15:00"), perf("p2", "echo", "canopy", "15:00", "16:00")]
    table = prefs({A: {"nova": "must_see", "echo": "must_see"}})
    # Echo starts the minute Nova ends and Canopy is a 10-minute walk, so only one of the two is planned.
    d = details(engine.generate_options(data(festival, table, [A])))["balanced"]
    assert d["assignments"][A] == ["p1"]
    assert any("Misses must-see Echo" in t for t in member(d, A)["tradeoffs"])
    # With no walk between the stages both fit, and nobody arrives late.
    d = details(engine.generate_options(data(festival, table, [A], walking_minutes=0)))["balanced"]
    assert d["assignments"][A] == ["p1", "p2"]
    assert member(d, A)["tradeoffs"] == []


def test_second_option_when_a_strategy_loses_a_required_artist():
    echo = [{"user_id": C, "type": "required_artist", "parameters": {"artist_id": "echo"}}]
    options = engine.generate_options(split_data(constraints=echo))
    # Only Max Must-Sees gives C Echo. The other strategies are left out and an alternative takes their place.
    assert [o.option_type for o in options] == ["max_must_sees", "alternative"]
    for d in details(options).values():
        assert "p2" in d["assignments"][C]
    # Nova plays during Echo. When no strategy can give C both, the options stay, for the caller to explain.
    both = echo + [{"user_id": C, "type": "required_artist", "parameters": {"artist_id": "nova"}}]
    assert len(engine.generate_options(split_data(constraints=both))) >= 1


def test_objective_plans_with_the_selected_strategy_only():
    together = [{"user_id": None, "type": "objective", "parameters": {"strategy": "max_together"}}]
    options = engine.generate_options(split_data(constraints=together))
    # The selected strategy and the next best schedule of the same strategy, still ranked by score.
    assert sorted(o.option_type for o in options) == ["alternative", "max_together"]
    assert [o.score for o in options] == sorted((o.score for o in options), reverse=True)
    for d in details(options).values():
        assert len({tuple(ids) for ids in d["assignments"].values()}) == 1  # one shared path
    # An unknown strategy is ignored with a note.
    unknown = [{"user_id": None, "type": "objective", "parameters": {"strategy": "fastest"}}]
    d = details(engine.generate_options(split_data(constraints=unknown)))["balanced"]
    assert any("objective" in note for note in d["feasibility"]["notes"])


def test_long_walk_or_walking_limit_prevents_stage_change():
    festival = [perf("p1", "nova", "grove", "14:00", "15:00"), perf("p2", "echo", "canopy", "15:00", "16:00")]
    table = prefs({A: {"nova": "must_see", "echo": "interested"}})
    far = details(engine.generate_options(data(festival, table, [A], walking_minutes=40)))
    assert far["balanced"]["assignments"][A] == ["p1"]
    assert all(len(d["assignments"][A]) == 1 for d in far.values())  # no option plans both sets
    limit = [{"user_id": A, "type": "max_walking_time", "parameters": {"max_minutes": 5}}]
    capped = details(engine.generate_options(data(festival, table, [A], constraints=limit)))
    assert capped["balanced"]["assignments"][A] == ["p1"]
    assert all(len(d["assignments"][A]) == 1 for d in capped.values())


def test_break_is_respected():
    festival = [perf("p1", "nova", "grove", "14:00", "15:00"), perf("p2", "echo", "grove", "15:00", "16:00"),
                perf("p3", "lumen", "grove", "16:00", "17:00")]
    table = prefs({A: {"nova": "must_see", "echo": "interested", "lumen": "must_see"}})
    dinner = [{"user_id": A, "type": "break", "parameters": {"start": "2026-11-12T15:00:00Z", "end": "2026-11-12T16:00:00Z",
                                                             "duration_minutes": 30, "label": "dinner"}}]
    d = details(engine.generate_options(data(festival, table, [A], constraints=dinner)))["balanced"]
    assert d["assignments"][A] == ["p1", "p3"]
    breaks = [i for i in d["items"] if i["item_type"] == "break"]
    assert len(breaks) == 1 and breaks[0]["start_time"] == "2026-11-12T15:00:00+00:00"
    assert breaks[0]["end_time"] == "2026-11-12T15:30:00+00:00"
    tradeoffs = member(d, A)["tradeoffs"]
    assert any("Skips Echo" in t and "dinner" in t for t in tradeoffs)
    assert engine.detect_conflicts(d["items"], walking_minutes=0) == []


def test_time_window_excluded_artist_and_meetup():
    festival = [perf("p1", "nova", "grove", "14:00", "15:00"), perf("p2", "echo", "grove", "15:00", "16:00"),
                perf("p3", "lumen", "grove", "16:00", "17:00"), perf("p4", "vale", "grove", "17:00", "18:00")]
    table = prefs({A: {"nova": "interested", "echo": "interested", "lumen": "interested", "vale": "interested"},
                   B: {"nova": "interested", "echo": "interested", "lumen": "interested", "vale": "interested"}})
    constraints = [
        {"user_id": A, "type": "time_window", "parameters": {"start": None, "end": "2026-11-12T17:00:00Z"}},
        {"user_id": B, "type": "excluded_artist", "parameters": {"artist_id": "echo"}},
        {"user_id": None, "type": "meetup", "parameters": {"location": "Gate", "time": "2026-11-12T16:30:00Z"}},
        {"user_id": None, "type": "teleport", "parameters": {}},
    ]
    for d in details(engine.generate_options(data(festival, table, [A, B], constraints=constraints))).values():
        assert "p4" not in d["assignments"][A]
        assert "p2" not in d["assignments"][B]
        assert all("p3" not in ids for ids in d["assignments"].values())  # meetup at 16:30 blocks Lumen
        meetups = [i for i in d["items"] if i["item_type"] == "meetup"]
        assert len(meetups) == 1 and meetups[0]["user_id"] is None
        assert any("teleport" in n for n in d["feasibility"]["notes"])


def test_required_and_preferred_stage():
    festival = [perf("p1", "nova", "grove", "14:00", "15:00"), perf("p2", "echo", "canopy", "14:00", "15:00")]
    table = prefs({A: {"nova": "interested", "echo": "interested"}})
    required = [{"user_id": A, "type": "required_artist", "parameters_json": json.dumps({"artist_id": "echo"})}]
    assert details(engine.generate_options(data(festival, table, [A], constraints=required)))["balanced"]["assignments"][A] == ["p2"]
    stage = [{"user_id": A, "type": "preferred_stage", "parameters": {"stage_id": "canopy"}}]
    assert details(engine.generate_options(data(festival, table, [A], constraints=stage)))["balanced"]["assignments"][A] == ["p2"]


def test_identical_strategies_collapse():
    festival = [perf("p1", "nova", "grove", "14:00", "15:00")]
    options = engine.generate_options(data(festival, prefs({A: {"nova": "must_see"}}), [A]))
    assert [o.option_type for o in options] == ["balanced"]
    only = json.loads(options[0].details_json)
    assert only["same_as"] == ["max_must_sees", "max_together"]
    assert "Only one option" in only["summary"]  # fewer than two options: the summary explains why


def test_alternative_option_when_strategies_agree():
    # One member, two sets at the same time, liked equally: both schedules are feasible, so both are offered.
    festival = [perf("p1", "nova", "grove", "14:00", "15:00"), perf("p2", "echo", "canopy", "14:00", "15:00")]
    options = engine.generate_options(data(festival, prefs({A: {"nova": "interested", "echo": "interested"}}), [A]))
    assert [o.option_type for o in options] == ["balanced", "alternative"]
    assert [d["assignments"][A] for d in details(options).values()] == [["p2"], ["p1"]]
    # A must-see is a preference, so the schedule without it is still feasible and is ranked second.
    table = prefs({A: {"nova": "must_see", "echo": "interested"}})
    options = engine.generate_options(data(festival, table, [A]))
    assert [o.option_type for o in options] == ["balanced", "alternative"]
    # A required artist is a constraint: the alternative never gives it up, so here there is still only one option.
    required = [{"user_id": A, "type": "required_artist", "parameters": {"artist_id": "nova"}}]
    options = engine.generate_options(data(festival, table, [A], constraints=required))
    assert [o.option_type for o in options] == ["balanced"]


def test_equal_scores_rank_fewer_stage_changes_first():
    festival = [perf("p1", "nova", "grove", "14:00", "15:00"), perf("p2", "echo", "canopy", "15:30", "16:30"),
                perf("p3", "lumen", "grove", "15:30", "16:30")]
    options = engine.generate_options(data(festival, prefs({B: {"echo": "must_see"}}), [A, B]))
    ranked = [(o.option_type, o.score, json.loads(o.details_json)["metrics"]["stage_changes"]) for o in options]
    assert ranked == [("max_must_sees", 3.0, 0), ("balanced", 3.0, 2)]


def test_nothing_to_plan():
    assert engine.generate_options(data([], [], [A])) == []
    assert engine.generate_options(data(SPLIT_FESTIVAL, [], [])) == []
    everyone_skips = prefs({A: {"nova": "skip", "echo": "skip", "lumen": "skip", "vale": "skip"}})
    assert engine.generate_options(data(SPLIT_FESTIVAL, everyone_skips, [A])) == []


def test_detect_conflicts():
    items = [
        {"id": "x", "label": "Nova", "start_time": "2026-11-12T14:00:00Z", "end_time": "2026-11-12T15:00:00Z", "stage_id": "g", "stage_name": "Grove"},
        {"id": "y", "label": "Echo", "start_time": "2026-11-12T14:30:00Z", "end_time": "2026-11-12T15:30:00Z", "stage_id": "g"},
        {"id": "z", "label": "Vale", "start_time": "2026-11-12T15:35:00Z", "end_time": "2026-11-12T16:00:00Z", "stage_id": "c", "stage_name": "Canopy"},
    ]
    conflicts = engine.detect_conflicts(items)
    assert conflicts[0] == {"type": "overlap", "items": ["x", "y"], "minutes": 30, "message": "Nova and Echo overlap by 30 min"}
    assert conflicts[1]["type"] == "walking" and conflicts[1]["items"] == ["y", "z"] and conflicts[1]["minutes"] == 5
    assert [c["type"] for c in engine.detect_conflicts(items, walking_minutes=0)] == ["overlap"]


def test_suggest_replacements():
    festival = SPLIT_FESTIVAL + [perf("p5", "kestrel", "meadow", "14:30", "15:30")]
    table = SPLIT_PREFS + prefs({C: {"kestrel": "interested"}})
    suggestions = engine.suggest_replacements(data(festival, table, [A, B, C, D]), C, ["p2", "p3"], drop_performance_id="p2")
    assert [s["performance_id"] for s in suggestions] == ["p1"]  # Kestrel would overlap Lumen
    assert suggestions[0]["priority"] == "interested" and suggestions[0]["points"] == 1.0
    free_time = engine.suggest_replacements(data(festival, table, [A, B, C, D]), C, ["p2"], limit=5)
    assert [s["performance_id"] for s in free_time] == ["p4"]  # Vale is on Echo's stage; Lumen would need a walk
    with pytest.raises(ValueError):
        engine.suggest_replacements(data(festival, table, [A]), "nobody", [])


def test_agent5_contract_and_injected_db(tmp_path):
    assert scheduling.generate_options is engine.generate_options
    path = tmp_path / "engine.db"
    seed(path)
    with transaction(path) as db:
        loaded = engine.load_scheduling_data(db, GROUP)
        assert len(loaded["members"]) == 4 and len(loaded["performances"]) == 7 and len(loaded["preferences"]) == 28
        loaded["active_schedule"] = None  # Agent 5's loader adds this key; the engine ignores it
        options = scheduling.generate_options(loaded)
        assert options and all(str(o.group_id) == GROUP for o in options)
        extra = [ConstraintCreateRequest(user_id=uid(3), type="excluded_artist", parameters_json=json.dumps({"artist_id": uid(31)}))]
        constrained = details(engine.generate_schedule_options(GROUP, constraints=extra, db=db))
        assert all(uid(41) not in d["assignments"][uid(3)] for d in constrained.values())  # Jordan skips Echo's set
        with pytest.raises(LookupError):
            engine.load_scheduling_data(db, uid(999))
