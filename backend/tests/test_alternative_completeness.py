"""Alternative search compared against an exhaustive reference (Trello #25).

The reference enumerates every subset of sets and every attendance window and break start on
a 10-minute grid. With every time, duration and the walking allowance a multiple of 10 minutes,
earliest-start schedules lie on that grid, so the reference finds every distinct plan in the
supported model: the set of performances attended plus the position of a required break
between them. These tests establish that, on such inputs, the engine returns two options
whenever the reference finds two plans, reports a single option as proven unique only when
it is, and never returns an invalid or duplicate plan. They do not cover multi-member groups
(members validate independently, see member_alternatives), located breaks or meetups.
"""
import json
import random
import time
from datetime import datetime, timedelta, timezone
from itertools import combinations, product

import pytest

from backend import scheduling_engine as engine
from backend.tests.test_scheduling_engine import A, data, perf, prefs

WALK = 10
DAY = datetime(2026, 11, 12, tzinfo=timezone.utc)


def at(minutes):
    return (DAY + timedelta(minutes=minutes)).strftime("%H:%M")


def moment(text):
    return engine.parse_time(text)


def reference_patterns(fixture):
    ctx = engine.build_context(fixture)
    member = ctx.members[0]
    eligible = [s for s in ctx.slots if s.id not in member.hard_blocked]
    rule = member.breaks[0] if member.breaks else None
    patterns = set()
    for size in range(len(eligible) + 1):
        for chosen in combinations(eligible, size):
            if not member.required_artists <= {s.artist_id for s in chosen}:
                continue
            windows = []
            for slot in chosen:
                half = slot.minutes / 2
                options = []
                for start in range(0, int(slot.minutes) + 1, 10):
                    for end in range(start + 10, int(slot.minutes) + 1, 10):
                        if end - start >= half:
                            options.append((slot.start + timedelta(minutes=start), slot.start + timedelta(minutes=end), slot.stage_id))
                windows.append(options)
            breaks = [None]
            if rule:
                span = int(engine.minutes_between(rule.start, rule.end) - rule.minutes)
                breaks = [(rule.start + timedelta(minutes=offset), rule.start + timedelta(minutes=offset + rule.minutes))
                          for offset in range(0, span + 1, 10)]
            for visits in product(*windows):
                ordered = sorted(visits)
                if any(a[1] > b[0] for a, b in zip(ordered, ordered[1:])):
                    continue
                for rest in breaks:
                    if rest and any(v[0] < rest[1] and rest[0] < v[1] for v in visits):
                        continue
                    if not walks_fit(ordered, rest):
                        continue
                    gap = sum(v[1] <= rest[0] for v in visits) if rest else None
                    if chosen or rest:
                        patterns.add((frozenset(s.id for s in chosen), gap))
    return patterns


def walks_fit(ordered, rest):
    for first, second in zip(ordered, ordered[1:]):
        if first[2] == second[2]:
            continue
        free = [(first[1], second[0])]
        if rest:
            free = [(a, min(b, rest[0])) for a, b in free] + [(max(a, rest[1]), b) for a, b in free]
        if not any(engine.minutes_between(a, b) >= WALK for a, b in free):
            return False
    return True


def option_pattern(option):
    detail = json.loads(option.details_json)
    visits = [i for i in detail["items"] if i["item_type"] == "performance"]
    rest = [i for i in detail["items"] if i["item_type"] == "break"]
    gap = sum(moment(v["end_time"]) <= moment(rest[0]["start_time"]) for v in visits) if rest else None
    return frozenset(v["performance_id"] for v in visits), gap


def random_fixture(rng, count):
    artists = ["nova", "echo", "vale", "lumen"]
    lineup = []
    for index in range(count):
        start = rng.randrange(0, 19) * 10 + 12 * 60
        length = rng.choice([40, 60])
        artist = artists[index] if rng.random() > 0.25 or index == 0 else artists[index - 1]
        lineup.append(perf(f"p{index}", artist, rng.choice(["grove", "canopy"]), at(start), at(start + length)))
    used = sorted({p["artist_id"] for p in lineup})
    ratings = {a: rng.choice(["must_see", "interested", "skip", None]) for a in used}
    constraints = []
    if rng.random() < 0.4:
        constraints.append({"user_id": A, "type": "required_artist", "parameters": {"artist_id": rng.choice(used)}})
    if rng.random() < 0.2:
        constraints.append({"user_id": A, "type": "excluded_artist", "parameters": {"artist_id": rng.choice(used)}})
    if rng.random() < 0.5:
        start = rng.randrange(0, 19) * 10 + 12 * 60
        constraints.append({"user_id": A, "type": "break", "parameters": {
            "start": f"2026-11-12T{at(start)}:00+00:00", "end": f"2026-11-12T{at(start + rng.choice([30, 60, 90]))}:00+00:00",
            "duration_minutes": rng.choice([20, 30]), "label": "rest"}})
    return data(lineup, prefs({A: {a: p for a, p in ratings.items() if p}}), [A], constraints, walking_minutes=WALK)


def check(fixture):
    expected = reference_patterns(fixture)
    result = engine.generate_options_result(fixture)
    codes = [d.code for d in result.diagnostics]
    assert "search_limit" not in codes, "small fixtures must be decided, not cut off"
    found = [option_pattern(option) for option in result.options]
    assert len(set(found)) == len(found), "duplicate plans"
    assert set(found) <= expected, "every option must be a feasible plan"
    if len(expected) >= 2:
        assert len(found) >= 2, (expected, found, codes)
    elif len(expected) == 1:
        assert len(found) == 1 and "no_distinct_alternative" in codes
    else:
        assert not found
    scores = [option.score for option in result.options]
    assert scores == sorted(scores, reverse=True)


@pytest.mark.parametrize("seed", range(40))
def test_matches_exhaustive_reference_on_random_small_festivals(seed):
    rng = random.Random(seed)
    check(random_fixture(rng, rng.choice([2, 3, 3, 4])))


def test_alternative_needs_partial_attendance():
    # Nova (required) and Echo overlap by 30 minutes on different stages. Full attendance cannot
    # include both, so the second plan exists only by leaving Nova early and arriving late to Echo.
    lineup = [perf("p1", "nova", "grove", "14:00", "15:00"), perf("p2", "echo", "canopy", "14:30", "15:40")]
    fixture = data(lineup, prefs({A: {"echo": "skip"}}), [A],
                   [{"user_id": A, "type": "required_artist", "parameters": {"artist_id": "nova"}}], walking_minutes=WALK)
    check(fixture)
    result = engine.generate_options_result(fixture)
    assert {frozenset(json.loads(o.details_json)["assignments"][A]) for o in result.options} == {
        frozenset({"p1"}), frozenset({"p1", "p2"})}


def test_alternative_moves_only_the_required_break():
    # One required set, nothing optional: the only other plan moves the break to after the set.
    lineup = [perf("p1", "nova", "grove", "14:00", "15:00")]
    fixture = data(lineup, [], [A], [
        {"user_id": A, "type": "required_artist", "parameters": {"artist_id": "nova"}},
        {"user_id": A, "type": "break", "parameters": {"start": "2026-11-12T13:00:00+00:00",
                                                       "end": "2026-11-12T16:00:00+00:00", "duration_minutes": 30, "label": "rest"}},
    ], walking_minutes=WALK)
    check(fixture)
    gaps = {option_pattern(option)[1] for option in engine.generate_options_result(fixture).options}
    assert gaps == {0, 1}


def test_required_sets_swap_together():
    # Each required artist has two sets, paired across stages so that Nova then Echo works in
    # either hour order, but mixing one set of each from the same hour cannot. Adding or
    # swapping a single set always collides, so the second plan needs both swaps at once.
    lineup = [
        perf("x1", "nova", "grove", "14:00", "15:00"), perf("y2", "echo", "canopy", "14:00", "15:00"),
        perf("y1", "echo", "canopy", "15:00", "16:00"), perf("x2", "nova", "grove", "15:00", "16:00"),
    ]
    fixture = data(lineup, [], [A], [
        {"user_id": A, "type": "required_artist", "parameters": {"artist_id": "nova"}},
        {"user_id": A, "type": "required_artist", "parameters": {"artist_id": "echo"}},
    ], walking_minutes=WALK)
    assert {p for p, _ in reference_patterns(fixture)} == {frozenset({"x1", "y1"}), frozenset({"y2", "x2"})}
    check(fixture)


def test_realistic_festival_stays_fast():
    # Six members and 48 sets over a day on four stages with a dinner break: the whole
    # generation, including the alternative search, stays well inside an interactive budget.
    rng = random.Random(7)
    stages = ["grove", "canopy", "meadow", "ridge"]
    lineup = [perf(f"p{i}", f"artist{i}", stages[i % 4], at(12 * 60 + (i // 4) * 50), at(12 * 60 + (i // 4) * 50 + 45))
              for i in range(48)]
    members = [f"m{i}" for i in range(6)]
    table = {m: {f"artist{i}": rng.choice(["must_see", "interested", "skip"]) for i in range(48) if rng.random() < 0.5} for m in members}
    constraints = [{"user_id": None, "type": "break", "parameters": {
        "start": "2026-11-12T18:00:00+00:00", "end": "2026-11-12T20:00:00+00:00", "duration_minutes": 30, "label": "dinner"}}]
    began = time.perf_counter()
    result = engine.generate_options_result(data(lineup, prefs(table), members, constraints, walking_minutes=WALK))
    assert time.perf_counter() - began < 20
    assert len(result.options) >= 2
