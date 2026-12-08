"""Deterministic group schedule generation for SetSync (Agent 4).

Plain Python: no FastAPI and no database writes, so the AI module (Agent 5) and
tests can call it directly. See docs/scheduling.md for the full contract.

Public functions
----------------
generate_options_result(data) -> GenerationResult
    Generates ranked options and explains an empty or limited result.
generate_options(data) -> list[ScheduleOption]
    Agent 5's engine contract. `data` is the dict built by load_scheduling_data()
    (or Agent 5's load_scheduling_input()). Computes up to three options; it does
    not store them.
generate_schedule_options(group_id, constraints=None, db=None) -> list[ScheduleOption]
    Loads the group's data (and saved constraints), adds `constraints`, and computes
    options. Opens its own connection when `db` is None. Does not store options.
load_scheduling_data(db, group_id) -> dict
store_options(db, options) -> None
detect_conflicts(items, walking_minutes=10) -> list[dict]
score_schedule(assignments, performances, preferences, members=None) -> dict
suggest_replacements(data, user_id, current_performance_ids, drop_performance_id=None, limit=3) -> list[dict]

Scoring: must_see=+3, interested=+1, unrated=0, skip=-2 per member per set,
scaled by the share of the set a member actually sees (after walking).
"""
from __future__ import annotations

import json
import math
from collections import Counter
from itertools import combinations, product
from dataclasses import dataclass, field, replace
from datetime import datetime, time, timedelta, timezone, tzinfo
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from .lineup import visible
from .models import ScheduleDiagnostic, ScheduleOption

WEIGHTS = {"must_see": 3.0, "interested": 1.0, "skip": -2.0}
UNRATED_WEIGHT = 0.0
DEFAULT_WALK_MINUTES = 10      # assumed walk between two different stages
MAX_LATE_FRACTION = 0.5        # a set is only planned if you see at least half of it
MEETUP_MINUTES = 15            # length of a meetup taken from a `meetup` constraint
STAGE_BONUS = 0.5              # planning bonus for a member's preferred stage
WALK_PENALTY = 0.5             # planning penalty per stage change for "walk as little as possible"
TOGETHER_WEIGHT = 1.0          # max_together: bonus per extra member at a set
MAX_ROUNDS = 4                 # best-response rounds for the coordinated strategies
EPSILON = 1e-9

STRATEGY_ORDER = ("balanced", "max_must_sees", "max_together")
STRATEGY_LABELS = {"balanced": "Balanced", "max_must_sees": "Max must-sees", "max_together": "Max togetherness"}
STRATEGY_GOALS = {
    "balanced": "Everyone mostly sees what they like, and friends stay together when it costs little.",
    "max_must_sees": "Cover as many must-sees as possible, even if the group splits up.",
    "max_together": "Prioritize a shared path through the festival.",
}
ITEM_TYPES = ("performance", "break", "meetup")


# ---------------------------------------------------------------- time helpers

def parse_time(value) -> datetime:
    """Parse an ISO-8601 timestamp (or datetime) into an aware UTC datetime."""
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError(f"Timestamp {value!r} has no timezone")
    return moment.astimezone(timezone.utc)


def iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def festival_zone(name) -> tzinfo:
    """The festival's timezone (an IANA name such as "America/Detroit"); UTC if missing or unknown."""
    try:
        return ZoneInfo(name or "UTC")
    except (KeyError, ValueError):
        return timezone.utc


def clock(moment: datetime, zone: tzinfo) -> str:
    """Wall-clock time at the festival, e.g. "18:00"."""
    return moment.astimezone(zone).strftime("%H:%M")


def minutes_between(start: datetime, end: datetime) -> float:
    return (end - start).total_seconds() / 60


# ---------------------------------------------------------------- data model

@dataclass(frozen=True)
class Slot:
    """One performance."""
    id: str
    artist_id: str
    artist_name: str
    stage_id: str
    stage_name: str
    start: datetime
    end: datetime
    zone: tzinfo = timezone.utc  # festival timezone, used only to display clock times
    official_end: datetime | None = None

    @property
    def minutes(self) -> float:
        return minutes_between(self.start, self.official_end or self.end)

    def label(self) -> str:
        return f"{self.artist_name} ({self.stage_name}, {clock(self.start, self.zone)}-{clock(self.official_end or self.end, self.zone)})"


def slot_order(slot: Slot):
    return (slot.start, slot.end, slot.stage_name, slot.id)


def load_slots(performances, zone: tzinfo = timezone.utc) -> list[Slot]:
    slots = []
    for row in performances or []:
        start, end = parse_time(row["start_time"]), parse_time(row["end_time"])
        if end <= start:
            continue
        slots.append(Slot(
            id=str(row["id"]),
            artist_id=str(row["artist_id"]),
            artist_name=row.get("artist_name") or str(row["artist_id"]),
            stage_id=str(row["stage_id"]),
            stage_name=row.get("stage_name") or str(row["stage_id"]),
            start=start,
            end=end,
            zone=zone,
        ))
    return sorted(slots, key=slot_order)


@dataclass(frozen=True)
class BreakRule:
    start: datetime
    end: datetime
    minutes: float
    label: str
    stage_id: str | None = None
    location: str | None = None


@dataclass
class Member:
    user_id: str
    points: dict = field(default_factory=dict)         # slot id -> preference weight
    priority: dict = field(default_factory=dict)       # slot id -> must_see/interested/skip/None
    must_see_artists: set = field(default_factory=set)
    required_artists: set = field(default_factory=set)
    preferred_stages: set = field(default_factory=set)
    blocked: dict = field(default_factory=dict)        # slot id -> reason the member cannot attend
    hard_blocked: dict = field(default_factory=dict)   # exclusions and wholly unavailable sets
    available_from: datetime | None = None
    available_until: datetime | None = None
    max_walk: float | None = None
    fewer_walks: bool = False
    breaks: list = field(default_factory=list)         # BreakRule
    meetups: list = field(default_factory=list)        # (start, end, location)

    def value(self, slot: Slot) -> float:
        """Planning value: preference weight plus preferred-stage bonus."""
        return self.points[slot.id] + (STAGE_BONUS if slot.stage_id in self.preferred_stages else 0.0)


@dataclass
class Context:
    group_id: str
    slots: list
    by_id: dict
    members: list
    walk_minutes: float
    zone: tzinfo = timezone.utc
    together_requested: bool = False
    notes: list = field(default_factory=list)
    applied: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    stages: dict = field(default_factory=dict)


def fraction(slot: Slot, late: float) -> float:
    return (minutes_between(slot.start, slot.end) - late) / slot.minutes


# ---------------------------------------------------------------- constraints

def _required_artist(ctx, member, params):
    artist_id = str(params["artist_id"])
    member.required_artists.add(artist_id)
    member.must_see_artists.add(artist_id)


def _excluded_artist(ctx, member, params):
    artist_id = str(params["artist_id"])
    member.must_see_artists.discard(artist_id)
    for slot in ctx.slots:
        if slot.artist_id == artist_id:
            member.blocked.setdefault(slot.id, "excluded artist")
            member.hard_blocked[slot.id] = "excluded artist"


def _preferred_stage(ctx, member, params):
    member.preferred_stages.add(str(params["stage_id"]))


def _break(ctx, member, params):
    start, end = parse_time(params["start"]), parse_time(params["end"])
    minutes = float(params["duration_minutes"])
    if not math.isfinite(minutes) or minutes <= 0 or minutes_between(start, end) < minutes:
        raise ValueError("break does not fit its window")
    stage_id = params.get("stage_id")
    location = params.get("location")
    if stage_id is not None:
        stage_id = str(stage_id)
        if stage_id not in ctx.stages:
            raise ValueError("break stage is no longer available")
        location = location or ctx.stages[stage_id]
    elif location is not None:
        location = str(location)
        stage_id = meetup_stage(ctx, location)
    member.breaks.append(BreakRule(start, end, minutes, params.get("label") or "break", stage_id, location))


def _time_window(ctx, member, params):
    start = parse_time(params["start"]) if params.get("start") else None
    end = parse_time(params["end"]) if params.get("end") else None
    if start is None and end is None:
        raise ValueError("empty time window")
    if start and end and start >= end:
        raise ValueError("schedule starts at or after its end")
    if start:
        member.available_from = max(start, member.available_from or start)
    if end:
        member.available_until = min(end, member.available_until or end)
    span = f"{clock(start, ctx.zone) if start else '...'}-{clock(end, ctx.zone) if end else '...'}"
    for slot in ctx.slots:
        if (start and slot.start < start) or (end and slot.end > end):
            reason = f"outside time window {span}"
            member.blocked.setdefault(slot.id, reason)


def restrict_availability(ctx, member):
    start, end = member.available_from, member.available_until
    if start is None and end is None:
        return
    if start and end and start >= end:
        ctx.problems.append({"code": "time_window", "user_id": member.user_id,
                             "message": "The requested arrival and departure times leave no scheduling window."})
        return
    for slot in ctx.slots:
        inside_start, inside_end = max(start or slot.start, slot.start), min(end or slot.end, slot.end)
        if minutes_between(inside_start, inside_end) < slot.minutes * (1 - MAX_LATE_FRACTION):
            member.hard_blocked.setdefault(slot.id, "outside the member's available time window")
    for index, rule in enumerate(member.breaks):
        clipped = replace(rule, start=max(start or rule.start, rule.start), end=min(end or rule.end, rule.end))
        if minutes_between(clipped.start, clipped.end) < rule.minutes:
            ctx.problems.append({"code": "required_break", "user_id": member.user_id,
                                 "message": f"The {rule.minutes:g}-minute {rule.label} break cannot fit inside the requested arrival and departure times."})
        member.breaks[index] = clipped
    for meetup_start, meetup_end, location in member.meetups:
        if (start and meetup_start < start) or (end and meetup_end > end):
            ctx.problems.append({"code": "meetup", "user_id": member.user_id,
                                 "message": f"The meetup at {location} falls outside the requested arrival and departure times."})


def _max_walking(ctx, member, params):
    limit = params.get("max_minutes")
    if limit is None:
        member.fewer_walks = True
    else:
        limit = float(limit)
        if not math.isfinite(limit) or limit < 0:
            raise ValueError("walking limit must be a nonnegative number")
        member.max_walk = limit if member.max_walk is None else min(member.max_walk, limit)


def _meetup(ctx, member, params):
    start = parse_time(params["time"])
    end = start + timedelta(minutes=MEETUP_MINUTES)
    location = str(params["location"])
    if (start, end, location) not in member.meetups:
        member.meetups.append((start, end, location))
    for slot in ctx.slots:
        if slot.start < end and start < slot.end:
            member.blocked.setdefault(slot.id, f"meetup at {location} {clock(start, ctx.zone)}")


CONSTRAINT_HANDLERS = {
    "required_artist": _required_artist,
    "excluded_artist": _excluded_artist,
    "preferred_stage": _preferred_stage,
    "break": _break,
    "time_window": _time_window,
    "max_walking_time": _max_walking,
    "meetup": _meetup,
    "togetherness": None,
}

HARD_CONSTRAINTS = {"required_artist", "excluded_artist", "break", "time_window", "max_walking_time", "meetup"}


def normalize_constraint(constraint) -> dict:
    """Accept {user_id, type, parameters}, {..., parameters_json} or a model with parameters_json."""
    if not isinstance(constraint, dict):
        constraint = {
            "user_id": getattr(constraint, "user_id", None),
            "type": getattr(constraint, "type"),
            "parameters_json": getattr(constraint, "parameters_json", None),
        }
    params = constraint.get("parameters")
    if params is None and constraint.get("parameters_json") is not None:
        params = json.loads(constraint["parameters_json"])
    owner = constraint.get("user_id")
    return {"user_id": str(owner) if owner is not None else None, "type": constraint.get("type"), "parameters": params or {}}


def apply_constraint(ctx: Context, constraint) -> None:
    try:
        constraint = normalize_constraint(constraint)
    except (ValueError, TypeError, AttributeError):
        kind = constraint.get("type") if isinstance(constraint, dict) else getattr(constraint, "type", None)
        if isinstance(kind, str) and kind in HARD_CONSTRAINTS:
            ctx.problems.append({"code": kind, "user_id": None,
                                 "message": f"The {kind.replace('_', ' ')} requirement has unreadable parameters."})
        else:
            ctx.notes.append("Ignored a constraint with unreadable parameters")
        return
    kind, owner, params = constraint["type"], constraint["user_id"], constraint["parameters"]
    if not isinstance(kind, str) or kind not in CONSTRAINT_HANDLERS:
        ctx.notes.append(f"Ignored unknown constraint type '{kind}'")
        return
    targets = ctx.members if owner is None else [m for m in ctx.members if m.user_id == owner]
    if not targets:
        ctx.notes.append(f"Ignored {kind} constraint for {owner}: not a group member")
        return
    try:
        if kind == "togetherness":
            ctx.together_requested = True
        else:
            for member in targets:
                CONSTRAINT_HANDLERS[kind](ctx, member, params)
    except (KeyError, ValueError, TypeError) as error:
        if kind in HARD_CONSTRAINTS:
            ctx.problems.append({"code": kind, "user_id": owner, "message": f"Invalid {kind.replace('_', ' ')} requirement: {error}."})
        else:
            ctx.notes.append(f"Ignored {kind} constraint: invalid parameters ({error})")
        return
    ctx.applied.append(constraint)


def build_context(data: dict, *, apply_availability: bool = True) -> Context:
    zone = festival_zone(data.get("timezone"))
    slots = load_slots(data.get("performances"), zone)
    walk = float(data.get("walking_minutes", DEFAULT_WALK_MINUTES))
    member_ids = sorted({str(m) for m in data.get("members") or []})
    priorities = {(str(p["user_id"]), str(p["artist_id"])): p["priority"] for p in data.get("preferences") or []} # turns list of artist preferences into a lookup table
    members = []
    for user_id in member_ids:
        member = Member(user_id)
        for slot in slots:
            priority = priorities.get((user_id, slot.artist_id))
            member.priority[slot.id] = priority
            member.points[slot.id] = WEIGHTS.get(priority, UNRATED_WEIGHT)
            if priority == "must_see":
                member.must_see_artists.add(slot.artist_id)
        members.append(member)
    ctx = Context(str(data.get("group_id")), slots, {s.id: s for s in slots}, members, walk, zone)
    for slot in slots:
        ctx.stages[slot.stage_id] = slot.stage_name
    for stage in data.get("stages") or []:
        ctx.stages[str(stage["id"])] = stage["name"]
    for constraint in data.get("constraints") or []:
        apply_constraint(ctx, constraint)
    if apply_availability:
        for member in members:
            restrict_availability(ctx, member)
    return ctx


# ---------------------------------------------------------------- path search

def stage_change(first: Slot, second: Slot, late: float = 0.0) -> bool:
    arrival = second.start + timedelta(minutes=late)
    return first.stage_id != second.stage_id and arrival < overnight_resume(first.zone, first.end)


def transition_late(prev: Slot, nxt: Slot, walk: float, max_walk: float | None):
    """Minutes late to `nxt` after staying for all of `prev`; None if not feasible."""
    if prev.end > nxt.start:
        return None
    distance = walk if stage_change(prev, nxt) else 0.0
    if distance and max_walk is not None and distance > max_walk:
        return None
    late = max(0.0, distance - minutes_between(prev.end, nxt.start))
    if late > MAX_LATE_FRACTION * nxt.minutes:
        return None
    return late


def best_path(slots, gain, allowed, walk, max_walk=None, change_penalty=0.0):
    """Best non-overlapping sequence of sets for one person (or one shared group path).

    Weighted interval scheduling over a DAG: `gain(slot, late_minutes)` is the value of
    attending; walking between stages can make you late. Returns [(slot, late), ...].
    """
    best = [None] * len(slots)
    for i, slot in enumerate(slots):
        if not allowed(slot):
            continue
        candidate = (gain(slot, 0.0), 0, None, 0.0)
        for j in range(i):
            if best[j] is None:
                continue
            prev = slots[j]
            late = transition_late(prev, slot, walk, max_walk)
            if late is None:
                continue
            changed_stage = stage_change(prev, slot, late)
            total = best[j][0] + gain(slot, late) - change_penalty * changed_stage
            changes = best[j][1] + changed_stage
            if total > candidate[0] + EPSILON or (abs(total - candidate[0]) <= EPSILON and changes < candidate[1]):
                candidate = (total, changes, j, late)
        best[i] = candidate
    end = None
    for i, entry in enumerate(best):
        if entry is None or entry[0] <= EPSILON:
            continue
        if end is None or entry[0] > best[end][0] + EPSILON or (
            abs(entry[0] - best[end][0]) <= EPSILON and entry[1] < best[end][1]
        ):
            end = i
    path = []
    while end is not None:
        path.append((slots[end], best[end][3]))
        end = best[end][2]
    return path[::-1]


def rebuild(slots, walk, max_walk=None):
    """Re-time a person's sets in order, dropping any that no longer fit."""
    visits = []
    for slot in sorted(slots, key=slot_order):
        if not visits:
            visits.append((slot, 0.0))
            continue
        late = transition_late(visits[-1][0], slot, walk, max_walk)
        if late is not None:
            visits.append((slot, late))
    return visits


FESTIVAL_DAY_START = time(6)


def overnight_resume(zone: tzinfo, end: datetime) -> datetime:
    """Earliest reset after a night off. Sets around midnight stay on the festival's prior day."""
    local_end = end.astimezone(zone)
    date = local_end.date() + timedelta(days=local_end.time() >= FESTIVAL_DAY_START)
    morning = datetime.combine(date, FESTIVAL_DAY_START, zone).astimezone(timezone.utc)
    return max(morning, end + timedelta(hours=6))


def overnight_gap(ctx: Context, end: datetime, start: datetime) -> bool:
    return start >= overnight_resume(ctx.zone, end)


def travel_minutes(ctx: Context, first_stage, second_stage) -> float:
    return ctx.walk_minutes if first_stage and second_stage and first_stage != second_stage else 0.0


def meetup_stage(ctx: Context, location) -> str | None:
    if not location:
        return None
    if location in ctx.stages:
        return location
    matches = [id for id, name in ctx.stages.items() if name.casefold() == str(location).strip().casefold()]
    return matches[0] if len(matches) == 1 else None


@dataclass(frozen=True)
class TimelineItem:
    kind: str
    start: datetime
    end: datetime
    label: str
    stage_id: str | None = None
    slot: Slot | None = None


def meetup_items(ctx, member):
    return [TimelineItem("meetup", start, end, f"Meetup at {location}", meetup_stage(ctx, location))
            for start, end, location in member.meetups]


def visit_items(visits):
    return [TimelineItem("performance", slot.start + timedelta(minutes=late), slot.end,
                         slot.label(), slot.stage_id, slot) for slot, late in visits]


def travel_jobs(ctx, member, fixed):
    located = [item for item in fixed if item.stage_id]
    walks, failures = [], []
    for first, second in zip(located, located[1:]):
        duration = travel_minutes(ctx, first.stage_id, second.stage_id)
        if not duration or overnight_gap(ctx, first.end, second.start):
            continue
        label = f"walk from {ctx.stages.get(first.stage_id, first.stage_id)} to {ctx.stages.get(second.stage_id, second.stage_id)}"
        if member.max_walk is not None and duration > member.max_walk:
            failures.append(f"The {duration:g}-minute {label} exceeds the {member.max_walk:g}-minute walking limit.")
        else:
            walks.append(BreakRule(first.end, second.start, duration, label))
    return walks, failures


def find_gap(busy, rule: BreakRule, after=None):
    cursor = max(rule.start, after) if after is not None else rule.start
    for start, end in busy:
        if end <= cursor:
            continue
        if start >= rule.end:
            break
        if minutes_between(cursor, min(start, rule.end)) >= rule.minutes:
            return cursor
        cursor = max(cursor, end)
    if minutes_between(cursor, rule.end) >= rule.minutes:
        return cursor
    return None


def place_jobs(fixed, rules):
    """Schedule flexible jobs at their earliest starts for each possible order.

    Left-shifting jobs in a fixed order cannot make a later job infeasible. Memoizing
    failed time/remaining-job states avoids revisiting equivalent permutations.
    """
    busy = [(item.start, item.end) for item in fixed]
    failed = set()

    def search(remaining, cursor=None):
        if not remaining:
            return []
        state = (remaining, cursor)
        if state in failed:
            return None
        choices = [(find_gap(busy, rules[i], cursor), i) for i in remaining]
        if all(start is not None for start, _ in choices):
            for start, i in sorted(choices, key=lambda pair: (pair[0], rules[pair[1]].end, pair[1])):
                end = start + timedelta(minutes=rules[i].minutes)
                future = search(tuple(j for j in remaining if i != j), end)
                if future is not None:
                    return [(i, start), *future]
        failed.add(state)
        return None

    return search(tuple(range(len(rules))))


def plan_for_visits(ctx: Context, member: Member, visits) -> dict:
    """Place rest and reserve travel between a member's fixed attendance intervals."""
    fixed = sorted(visit_items(visits) + meetup_items(ctx, member), key=lambda item: (item.start, item.end))
    result = {"visits": visits, "breaks": [], "dropped": [], "unplaced": list(member.breaks)}
    if any(rule.stage_id for rule in member.breaks):
        placements = place_located_breaks(ctx, member, fixed)
        if placements is not None:
            result.update(breaks=placements, unplaced=[])
        return result

    walks, failures = travel_jobs(ctx, member, fixed)
    if failures:
        return result
    busy = [(item.start, item.end) for item in fixed]
    if any(find_gap(busy, walk) is None for walk in walks):
        return result
    # A walk outside every rest window is already feasible and cannot affect rest.
    shared_walks = [walk for walk in walks if any(walk.start < rest.end and rest.start < walk.end
                                                  for rest in member.breaks)]
    rules = member.breaks + shared_walks
    scheduled = place_jobs(fixed, rules)
    if scheduled is None:
        return result
    placements = [(rules[i], start) for i, start in scheduled if i < len(member.breaks)]
    result.update(breaks=placements, unplaced=[])
    return result


def place_located_breaks(ctx, member, fixed):
    """Merge breaks into the fixed itinerary using the same travel search as alternatives."""
    appointments = tuple(PlanningEvent(item.start, item.end, item.end - item.start, item.stage_id) for item in fixed)
    rests = tuple(PlanningEvent(rule.start, rule.end, timedelta(minutes=rule.minutes), rule.stage_id, break_rule=rule)
                  for rule in sorted(member.breaks, key=lambda r: (r.end, r.start, r.label)))
    budget = SearchBudget()

    def search(index, remaining, cursor, last, pending, placed):
        if not budget.visit() or any(event.earliest_end(cursor) > event.end for event in remaining):
            return None
        if index == len(appointments) and not remaining:
            return [(event.break_rule, start) for event, start in placed + pending if event.break_rule is not None]
        choices = appointments[index:index + 1] + remaining
        for event in choices:
            start, resolved = event_start(ctx, member, event, last, pending, cursor)
            end = start + event.duration
            if end > event.end:
                continue
            if event.stage_id:
                next_last, next_pending = (event.stage_id, end), ()
                next_placed = placed + resolved + ((event, start),)
            else:
                next_last, next_pending = last, resolved + ((event, start),)
                next_placed = placed
            next_index = index + (event.break_rule is None)
            result = search(next_index, tuple(r for r in remaining if r is not event), end,
                            next_last, next_pending, next_placed)
            if result is not None or budget.exhausted:
                return result
        return None

    earliest = min(event.start for event in appointments + rests)
    return search(0, rests, earliest, None, (), ())


def finalize(ctx: Context, member: Member, slots) -> dict:
    """Try the strategy's path and repair rest conflicts by dropping optional sets."""
    visits = rebuild([s for s in slots if s.id not in member.blocked], ctx.walk_minutes, member.max_walk)
    dropped = []
    while True:
        plan = plan_for_visits(ctx, member, visits)
        if not plan["unplaced"]:
            return {**plan, "dropped": dropped}
        missing = plan["unplaced"][0]
        covered = Counter(slot.artist_id for slot, _ in visits)
        optional = [v for v in visits
                    if v[0].artist_id not in member.required_artists or covered[v[0].artist_id] > 1]
        if not optional:
            return {**plan, "dropped": dropped}
        # A set outside the break window can still block it by requiring a walk through the gap.
        victim = min(optional, key=lambda v: (
            not (v[0].start < missing.end and missing.start < v[0].end),
            member.value(v[0]) * fraction(*v), v[0].start, v[0].id))
        dropped.append((victim[0], missing.label))
        visits = rebuild([v[0] for v in visits if v is not victim], ctx.walk_minutes, member.max_walk)


def validate_items(ctx: Context, rows) -> list[dict]:
    """Validate generated or stored option rows against the current scheduling context."""
    problems = list(ctx.problems)
    per_member = {member.user_id: [] for member in ctx.members}

    def report(code, message, user_id=None, **details):
        problems.append({"code": code, "user_id": user_id, "message": message, **details})

    for row in rows:
        if not isinstance(row, dict):
            report("invalid_item", "Schedule item has an invalid format.")
            continue
        owner = row.get("user_id")
        if owner is not None:
            owner = str(owner)
            if owner not in per_member:
                report("unknown_member", f"Schedule item is assigned to former or unknown member {owner}.", owner)
                continue
        kind = row.get("item_type")
        try:
            start, end = parse_time(row["start_time"]), parse_time(row["end_time"])
            if end <= start or kind not in ITEM_TYPES:
                raise ValueError("invalid item type or duration")
        except (KeyError, ValueError, TypeError):
            report("invalid_item", "Schedule item has an invalid type or time interval.", owner)
            continue
        slot = None
        stage_id = row.get("stage_id")
        label = row.get("label") or kind
        if not isinstance(label, str):
            report("invalid_item", "Schedule item has an invalid label.", owner)
            continue
        if kind == "performance":
            performance_id = str(row.get("performance_id"))
            slot = ctx.by_id.get(performance_id)
            if slot is None:
                report("unknown_performance", f"Performance {label} is no longer available.", owner,
                       performance_id=performance_id)
                continue
            stage_id, label = slot.stage_id, slot.label()
            if (start < slot.start or end > slot.end
                    or minutes_between(start, end) + EPSILON < slot.minutes * (1 - MAX_LATE_FRACTION)):
                report("attendance_window", f"Attendance for {label} must be inside the set and cover at least half of it.",
                       owner, performance_id=performance_id)
        elif stage_id is not None:
            stage_id = str(stage_id)
            if stage_id not in ctx.stages:
                report("unknown_stage", f"The location for {label} is no longer available.", owner)
                continue
        item = TimelineItem(kind, start, end, label, stage_id, slot)
        for user_id in per_member if owner is None else [owner]:
            per_member[user_id].append(item)

    names = {slot.artist_id: slot.artist_name for slot in ctx.slots}
    for member in ctx.members:
        user_id = member.user_id
        fixed = sorted(per_member[user_id], key=lambda item: (item.start, item.end, item.label))
        seen = set()
        for index, item in enumerate(fixed):
            if ((member.available_from and item.start < member.available_from)
                    or (member.available_until and item.end > member.available_until)):
                report("time_window", f"{item.label} falls outside the requested arrival and departure times.",
                       user_id, start=iso(item.start), end=iso(item.end))
            for later in fixed[index + 1:]:
                if later.start >= item.end:
                    break
                report("overlap", f"{item.label} overlaps {later.label}.", user_id)
            if item.slot is None:
                continue
            seen.add(item.slot.artist_id)
            reason = member.hard_blocked.get(item.slot.id)
            if reason:
                report("blocked_performance", f"Cannot attend {item.label}: {reason}.", user_id,
                       performance_id=item.slot.id)
        for artist_id in sorted(member.required_artists - seen):
            blocked_reasons = sorted({member.hard_blocked[slot.id] for slot in ctx.slots
                                      if slot.artist_id == artist_id and slot.id in member.hard_blocked})
            available = any(slot.artist_id == artist_id for slot in ctx.slots)
            reason = (", ".join(blocked_reasons) if blocked_reasons
                      else "the set conflicts with the proposed itinerary" if available
                      else "no performance in this lineup")
            report("required_artist", f"Required artist {names.get(artist_id, artist_id)} is missing: {reason}.",
                   user_id, artist_id=artist_id)

        required_meetups = meetup_items(ctx, member)
        for meetup in required_meetups:
            if meetup not in fixed:
                report("meetup", f"{meetup.label} at {clock(meetup.start, ctx.zone)} is required.", user_id)

        rest = [item for item in fixed if item.kind == "break"]
        matched = {}

        def match(rule_index, visited):
            rule = member.breaks[rule_index]
            for index, item in enumerate(rest):
                if (index in visited or item.label != rule.label or item.stage_id != rule.stage_id
                        or item.start < rule.start or item.end > rule.end
                        or minutes_between(item.start, item.end) < rule.minutes):
                    continue
                visited.add(index)
                if index not in matched or match(matched[index], visited):
                    matched[index] = rule_index
                    return True
            return False

        for index, rule in enumerate(member.breaks):
            if not match(index, set()):
                report("required_break", f"No room for the {rule.minutes:g}-minute {rule.label} break between "
                       f"{clock(rule.start, ctx.zone)} and {clock(rule.end, ctx.zone)} around attendance, "
                       "walking and other required activities.", user_id,
                       start=iso(rule.start), end=iso(rule.end), duration_minutes=rule.minutes)
        walks, failures = travel_jobs(ctx, member, fixed)
        for failure in failures:
            report("walking_limit", failure, user_id)
        for walk in walks:
            if find_gap([(item.start, item.end) for item in fixed], walk) is None:
                report("walking", f"Needs {walk.minutes:g} uninterrupted minutes to {walk.label} between "
                       f"{clock(walk.start, ctx.zone)} and {clock(walk.end, ctx.zone)}, separate from rest and meetups.",
                       user_id, start=iso(walk.start), end=iso(walk.end))
    return problems


# ---------------------------------------------------------------- strategies

def plan_together(ctx: Context) -> dict:
    """One shared path; members only sit out sets they cannot attend."""
    def attendees(slot):
        return [m for m in ctx.members if slot.id not in m.blocked]

    def gain(slot, late):
        group = attendees(slot)
        return (sum(m.value(slot) for m in group) + TOGETHER_WEIGHT * (len(group) - 1)) * fraction(slot, late)

    limits = [m.max_walk for m in ctx.members if m.max_walk is not None]
    penalty = WALK_PENALTY * sum(m.fewer_walks for m in ctx.members)
    path = best_path(ctx.slots, gain, lambda s: bool(attendees(s)), ctx.walk_minutes, min(limits) if limits else None, penalty)     # lambda function returns True if at least one member is able to attend the slot
    return {m.user_id: [s for s, _ in path if s.id not in m.blocked] for m in ctx.members}


def plan_coordinated(ctx: Context, together_bonus: float, must_bonus: float, start: dict) -> dict:
    """Best response: each member picks their best path given where the others are.

    The togetherness bonus never applies to sets a member values below zero, so nobody
    is planned into a set they marked skip just to follow friends.
    """
    assignment = {m.user_id: list(start.get(m.user_id, [])) for m in ctx.members} # Each member gets a starting list of sets taken from start
    for _ in range(MAX_ROUNDS):
        changed = False
        for member in ctx.members: # each round recalculates the best path for each member based on where the others are 
            others = Counter(s.id for o in ctx.members if o is not member for s in assignment[o.user_id]) # counts wehre the others are

            def gain(slot, late, member=member, others=others):
                value = member.value(slot)
                bonus = must_bonus if slot.artist_id in member.must_see_artists else 0.0
                friends = together_bonus * others[slot.id] if value >= 0 else 0.0
                return (value + bonus + friends) * fraction(slot, late)

            path = [s for s, _ in best_path(
                ctx.slots, gain, lambda s, member=member: s.id not in member.blocked, # lambda function checkes if the member is allowed to attend taht slot
                ctx.walk_minutes, member.max_walk, WALK_PENALTY if member.fewer_walks else 0.0)]
            if [s.id for s in path] != [s.id for s in assignment[member.user_id]]:
                assignment[member.user_id] = path
                changed = True
        if not changed:
            break
    return assignment


def raw_strategies(ctx: Context) -> dict:
    together = plan_together(ctx)
    balanced_bonus = 2.0 if ctx.together_requested else 1.0
    return {
        "balanced": plan_coordinated(ctx, together_bonus=balanced_bonus, must_bonus=0.0, start=together),
        "max_must_sees": plan_coordinated(ctx, together_bonus=0.25, must_bonus=10.0, start={}),
        "max_together": together,
    }


# ---------------------------------------------------------------- description

def solo_ideal(ctx: Context, member: Member) -> float:
    path = best_path(ctx.slots, lambda s, late: member.points[s.id] * fraction(s, late),
                     lambda s: s.id not in member.blocked, ctx.walk_minutes, member.max_walk)
    return sum(member.points[s.id] * fraction(s, late) for s, late in path)


def plan_items(ctx: Context, plans: dict) -> list[dict]:
    """The schedule_items an option persists. Items everyone shares get user_id None."""
    members = {m.user_id: m for m in ctx.members}
    shared: dict = {}
    for user_id, plan in plans.items():
        for slot, late in plan["visits"]:
            key = ("performance", slot.id, slot.start + timedelta(minutes=late), slot.end,
                   slot.label(), slot.stage_id, None)
            shared.setdefault(key, set()).add(user_id)
        for rule, start in plan["breaks"]:
            key = ("break", None, start, start + timedelta(minutes=rule.minutes), rule.label,
                   rule.stage_id, rule.location)
            shared.setdefault(key, set()).add(user_id)
        for start, end, location in members[user_id].meetups:
            key = ("meetup", None, start, end, f"Meetup at {location}", meetup_stage(ctx, location), location)
            shared.setdefault(key, set()).add(user_id)
    everyone = set(members)
    rows = []
    for (kind, performance_id, start, end, label, stage_id, location), users in shared.items():
        owners = [None] if users == everyone else sorted(users)
        for owner in owners:
            rows.append((start, kind, owner or "", performance_id or "", {
                "item_type": kind, "performance_id": performance_id, "user_id": owner,
                "start_time": iso(start), "end_time": iso(end), "label": label, "stage_id": stage_id,
                "location": location,
            }))
    return [row[-1] for row in sorted(rows, key=lambda r: r[:4])]


def member_items(plan_rows, user_id):
    return [i for i in plan_rows if i["user_id"] in (None, user_id)]


def describe(ctx: Context, key: str, plans: dict, rows: list[dict], ideals: dict) -> tuple[dict, float]:
    attendance = Counter(s.id for plan in plans.values() for s, _ in plan["visits"])
    member_count = len(ctx.members)
    entries, total, shared_visits, all_visits, stage_changes = [], 0.0, 0, 0, 0
    performing = {s.artist_id for s in ctx.slots}
    names = {s.artist_id: s.artist_name for s in ctx.slots}
    for member in ctx.members:
        plan = plans[member.user_id]
        visits = plan["visits"]
        points = sum(member.points[s.id] * fraction(s, late) for s, late in visits)
        total += points
        attended_artists = {s.artist_id for s, _ in visits}
        must = member.must_see_artists & performing
        missed = sorted(must - attended_artists, key=lambda a: names[a])
        ideal = ideals[member.user_id]
        satisfaction = 1.0 if ideal <= EPSILON else max(0.0, min(1.0, points / ideal))
        route = sorted(
            visit_items(visits) + meetup_items(ctx, member) + [
                TimelineItem("break", start, start + timedelta(minutes=rule.minutes), rule.label, rule.stage_id)
                for rule, start in plan["breaks"] if rule.stage_id
            ],
            key=lambda item: (item.start, item.end),
        )
        located = [item for item in route if item.stage_id]
        changes = sum(
            a.stage_id != b.stage_id and not overnight_gap(ctx, a.end, b.start)
            for a, b in zip(located, located[1:])
        )
        stage_changes += changes
        all_visits += len(visits)
        shared_visits += sum(1 for s, _ in visits if attendance[s.id] > 1)

        tradeoffs = []
        for artist_id in missed:
            sets = [s for s in ctx.slots if s.artist_id == artist_id]
            reason = next((member.blocked[s.id] for s in sets if s.id in member.blocked), None)
            clash = [v[0] for v in visits if any(v[0].start < s.end and s.start < v[0].end for s in sets)]
            if reason:
                tradeoffs.append(f"Misses must-see {sets[0].label()}: {reason}")
            elif clash:
                tradeoffs.append(f"Misses must-see {sets[0].label()} to see {clash[0].artist_name} instead")
            else:
                tradeoffs.append(f"Misses must-see {sets[0].label()}")
        for index, (slot, late) in enumerate(visits):
            if member.priority[slot.id] == "skip":
                tradeoffs.append(f"Attends {slot.label()}, which this member marked skip")
            if late > EPSILON:
                reason = ""
                if index:
                    previous = visits[index - 1][0]
                    walking = travel_minutes(ctx, previous.stage_id, slot.stage_id)
                    walking_delay = walking - minutes_between(previous.end, slot.start)
                    if walking and abs(late - walking_delay) <= EPSILON:
                        reason = " after walking from another stage"
                tradeoffs.append(f"Arrives {round(late)} min late to {slot.label()}{reason}")
            early = minutes_between(slot.end, slot.official_end or slot.end)
            if early > EPSILON:
                tradeoffs.append(f"Leaves {slot.label()} {round(early)} min early")
        for slot, label in plan["dropped"]:
            tradeoffs.append(f"Skips {slot.label()} to fit the {label} break")
        for rule, start in plan["breaks"]:
            tradeoffs.append(f"Takes {rule.label} break {clock(start, ctx.zone)}-{clock(start + timedelta(minutes=rule.minutes), ctx.zone)}")
        for rule in plan["unplaced"]:
            tradeoffs.append(f"No room for {rule.label} break between {clock(rule.start, ctx.zone)} and {clock(rule.end, ctx.zone)}")
        for slot in ctx.slots:
            if slot.id in member.blocked and attendance[slot.id] >= 2:
                tradeoffs.append(f"Sits out {slot.label()} while friends go: {member.blocked[slot.id]}")

        entries.append({
            "user_id": member.user_id,
            "score": round(points, 2),
            "ideal_score": round(ideal, 2),
            "satisfaction": round(satisfaction, 3),
            "must_sees_covered": len(must) - len(missed),
            "must_sees_total": len(must),
            "missed_must_see_artist_ids": missed,
            "performance_ids": [s.id for s, _ in visits],
            "stage_changes": changes,
            "tradeoffs": tradeoffs,
        })

    together_ids = [s.id for s in ctx.slots if attendance[s.id] == member_count]
    selected = [s.id for s in ctx.slots if attendance[s.id]]
    covered = sum(e["must_sees_covered"] for e in entries)
    must_total = sum(e["must_sees_total"] for e in entries)
    shared_ratio = 1.0 if all_visits == 0 else shared_visits / all_visits
    fairness = min(e["satisfaction"] for e in entries) if entries else 1.0
    label = STRATEGY_LABELS[key]
    summary = (f"{label}: {covered} of {must_total} must-sees covered, {round(shared_ratio * 100)}% of sets shared with friends, "
               f"{len(together_ids)} set(s) with the whole group, {round(total, 2)} preference points.")
    checks = [
        "No member is booked into overlapping sets, breaks or meetups",
        f"Changing stages takes {ctx.walk_minutes:g} min; a set is only planned if at least {round((1 - MAX_LATE_FRACTION) * 100)}% of it can be seen",
        "Excluded artists, time windows, walking limits and meetups are respected",
    ]
    if any(m.breaks for m in ctx.members):
        checks.append("Every required break has a free slot separate from walking")
    details = {
        "strategy": key,
        "label": label,
        "goal": STRATEGY_GOALS[key],
        "summary": summary,
        "selected_performance_ids": selected,
        "together_performance_ids": together_ids,
        "assignments": {e["user_id"]: e["performance_ids"] for e in entries},
        "members": entries,
        "metrics": {
            "total_score": round(total, 9),
            "must_sees_covered": covered,
            "must_sees_total": must_total,
            "shared_ratio": round(shared_ratio, 3),
            "fairness": round(fairness, 3),
            "stage_changes": stage_changes,
        },
        "items": rows,
        "feasibility": {"feasible": True, "checks": checks, "problems": [], "notes": list(ctx.notes)},
        "assumptions": {
            "weights": {**WEIGHTS, "unrated": UNRATED_WEIGHT},
            "walking_minutes_between_stages": ctx.walk_minutes,
            "max_late_fraction": MAX_LATE_FRACTION,
            "meetup_minutes": MEETUP_MINUTES,
        },
        "constraints_applied": ctx.applied,
        "same_as": [],
    }
    return details, details["metrics"]["total_score"]


# ---------------------------------------------------------------- alternative search

SEARCH_NODE_LIMIT = 30_000


@dataclass
class SearchBudget:
    remaining: int = SEARCH_NODE_LIMIT
    exhausted: bool = False

    def visit(self) -> bool:
        if self.remaining <= 0:
            self.exhausted = True
            return False
        self.remaining -= 1
        return True


@dataclass(frozen=True)
class PlanningEvent:
    start: datetime
    end: datetime
    duration: timedelta
    stage_id: str | None
    slot: Slot | None = None
    break_rule: BreakRule | None = None

    def earliest_end(self, cursor: datetime) -> datetime:
        return max(self.start, cursor) + self.duration


def event_start(ctx, member, event, last, pending, cursor):
    """Choose the earliest attainable start for the next located event."""
    start = max(event.start, cursor)
    if event.stage_id is None or last is None:
        return start, pending
    stage, end = last
    duration = travel_minutes(ctx, stage, event.stage_id)
    if duration == 0:
        return start, pending

    earliest = max(start, overnight_resume(ctx.zone, end))
    placements = pending
    if member.max_walk is not None and duration > member.max_walk:
        return earliest, placements

    walk = timedelta(minutes=duration)
    # Walking is one contiguous job, which may go before or after each unlocated event.
    prefix_end = end
    for position in range(len(pending) + 1):
        candidate = prefix_end + walk
        shifted = list(pending[:position])
        for rest, _ in pending[position:]:
            rest_start = max(rest.start, candidate)
            candidate = rest_start + rest.duration
            if candidate > rest.end:
                break
            shifted.append((rest, rest_start))
        else:
            if max(event.start, candidate) < earliest:
                earliest, placements = max(event.start, candidate), tuple(shifted)
        if position < len(pending):
            rest, rest_start = pending[position]
            prefix_end = rest_start + rest.duration
    return earliest, placements


def visit_ids(plan: dict) -> tuple[str, ...]:
    return tuple(slot.id for slot, _ in plan["visits"])


def attendance_pattern(ctx: Context, member: Member, plan: dict) -> tuple:
    """Identify meaningful timing changes by the activities surrounding attendance."""
    visits = visit_items(plan["visits"])
    rest = [
        TimelineItem("break", start, start + timedelta(minutes=rule.minutes), rule.label, rule.stage_id)
        for rule, start in plan["breaks"]
    ]
    other = rest + meetup_items(ctx, member)
    return tuple(
        (visit.slot.id, tuple(sorted(
            (item.kind, item.label, item.stage_id or "", item.end - item.start,
             "before" if item.end <= visit.start else "after")
            for item in other
        )))
        for visit in sorted(visits, key=lambda item: (item.start, item.end))
    )


def member_search(ctx: Context, member: Member, budget: SearchBudget,
                  different_from: tuple | None = None,
                  require_visit: bool = False) -> dict | None:
    """Search chronological event orders using minimum attendance durations.

    An earlier completion dominates a later completion for a fixed order. Required
    breaks and meetups are scheduled alongside performances, and walking is inserted
    into every possible position since the last located event.
    """
    visits = sorted(
        (slot for slot in ctx.slots if slot.id not in member.hard_blocked),
        key=lambda slot: (-int(slot.artist_id in member.required_artists), -member.value(slot), slot_order(slot)),
    )
    optional = tuple(
        PlanningEvent(max(slot.start, member.available_from or slot.start),
                      min(slot.end, member.available_until or slot.end),
                      timedelta(minutes=slot.minutes * (1 - MAX_LATE_FRACTION)), slot.stage_id, slot)
        for slot in visits
    )
    required = tuple(sorted(
        [PlanningEvent(rule.start, rule.end, timedelta(minutes=rule.minutes), rule.stage_id, break_rule=rule) for rule in member.breaks]
        + [PlanningEvent(start, end, end - start, meetup_stage(ctx, location)) for start, end, location in member.meetups],
        key=lambda e: (e.end, e.start, e.stage_id or ""),
    ))

    member_context = replace(ctx, members=[member])

    def search(cursor, last, pending, missing, mandatory, unused, chosen, placed):
        if len(placed) + len(pending) >= 450:
            budget.exhausted = True
            return None
        if not budget.visit():
            return None
        if any(e.earliest_end(cursor) > e.end for e in mandatory):
            return None
        unused = tuple(e for e in unused if e.earliest_end(cursor) <= e.end)
        if not missing.issubset(e.slot.artist_id for e in unused):
            return None
        if not missing and not mandatory and (chosen or not require_visit):
            ids = tuple(slot.id for slot, _ in chosen)
            breaks = [(event.break_rule, start) for event, start in placed + pending if event.break_rule is not None]
            witness = {"visits": chosen, "breaks": breaks, "unplaced": [], "dropped": []}
            if attendance_pattern(ctx, member, witness) != different_from:
                full = finalize(ctx, member, [ctx.by_id[slot_id] for slot_id in ids])
                if visit_ids(full) == ids and attendance_pattern(ctx, member, full) != different_from:
                    if not validate_items(member_context, plan_items(member_context, {member.user_id: full})):
                        return full
                if not validate_items(member_context, plan_items(member_context, {member.user_id: witness})):
                    return witness

        choices = mandatory + unused
        for event in choices:
            start, resolved = event_start(ctx, member, event, last, pending, cursor)
            end = start + event.duration
            if end > event.end:
                continue
            if event.stage_id is None:
                next_last, next_pending, next_placed = last, pending + ((event, start),), placed
            else:
                next_last, next_pending = (event.stage_id, end), ()
                next_placed = placed + resolved + ((event, start),)
            if event.slot is None:
                result = search(end, next_last, next_pending, missing,
                                tuple(e for e in mandatory if e is not event), unused, chosen, next_placed)
            else:
                slot = event.slot
                visit = (replace(slot, end=end, official_end=slot.end), minutes_between(slot.start, start))
                result = search(end, next_last, next_pending, missing - {slot.artist_id},
                                mandatory, tuple(e for e in unused if e is not event), chosen + [visit], next_placed)
            if result is not None or budget.exhausted:
                return result
        return None

    earliest = min((e.start for e in required + optional), default=datetime.min.replace(tzinfo=timezone.utc))
    return search(earliest, None, (), member.required_artists, required, optional, [], ())


def plan_is_valid(ctx: Context, member: Member, plan: dict) -> bool:
    single = replace(ctx, members=[member], problems=[])
    return not validate_items(single, plan_items(single, {member.user_id: plan}))


def timed_plan(ctx: Context, member: Member, slots, budget: SearchBudget, gaps: dict | None = None) -> dict | None:
    """A validated plan in which `member` attends exactly `slots`, or None if none exists.

    Full attendance with late arrival is tried first. Otherwise this searches every order of
    the sets, required breaks and meetups using each set's minimum attendance and the earliest
    start for each event, which is the same dominance argument member_search uses. `gaps` maps
    a break index to the number of sets that must precede it, so the caller can ask for a
    specific break position. A None result is only a proof when `budget.exhausted` is false.
    """
    slots = sorted(slots, key=slot_order)
    if gaps is None:
        visits = rebuild(slots, ctx.walk_minutes, member.max_walk)
        if len(visits) == len(slots):
            plan = plan_for_visits(ctx, member, visits)
            if not plan["unplaced"] and plan_is_valid(ctx, member, plan):
                return plan
    rule_index = {id(rule): index for index, rule in enumerate(member.breaks)}
    events = tuple(
        PlanningEvent(max(slot.start, member.available_from or slot.start),
                      min(slot.end, member.available_until or slot.end),
                      timedelta(minutes=slot.minutes * (1 - MAX_LATE_FRACTION)), slot.stage_id, slot)
        for slot in slots
    ) + tuple(sorted(
        [PlanningEvent(rule.start, rule.end, timedelta(minutes=rule.minutes), rule.stage_id, break_rule=rule)
         for rule in member.breaks]
        + [PlanningEvent(start, end, end - start, meetup_stage(ctx, location)) for start, end, location in member.meetups],
        key=lambda e: (e.end, e.start, e.stage_id or ""),
    ))

    def allowed(event, chosen_count):
        if gaps is None or event.break_rule is None:
            return True
        return gaps.get(rule_index[id(event.break_rule)], chosen_count) == chosen_count

    def search(cursor, last, pending, remaining, chosen, placed):
        if not budget.visit():
            return None
        if any(e.earliest_end(cursor) > e.end for e in remaining):
            return None
        if gaps is not None and any(e.break_rule is not None and gaps.get(rule_index[id(e.break_rule)], 0) < len(chosen)
                                    for e in remaining):
            return None
        if not remaining:
            breaks = [(event.break_rule, start) for event, start in placed + pending if event.break_rule is not None]
            witness = {"visits": chosen, "breaks": breaks, "unplaced": [], "dropped": []}
            return witness if plan_is_valid(ctx, member, witness) else None
        for event in remaining:
            if not allowed(event, len(chosen)):
                continue
            start, resolved = event_start(ctx, member, event, last, pending, cursor)
            end = start + event.duration
            if end > event.end:
                continue
            if event.stage_id is None:
                next_last, next_pending, next_placed = last, pending + ((event, start),), placed
            else:
                next_last, next_pending = (event.stage_id, end), ()
                next_placed = placed + resolved + ((event, start),)
            rest = tuple(e for e in remaining if e is not event)
            next_chosen = chosen
            if event.slot is not None:
                slot = event.slot
                next_chosen = chosen + [(replace(slot, end=end, official_end=slot.end), minutes_between(slot.start, start))]
            result = search(end, next_last, next_pending, rest, next_chosen, next_placed)
            if result is not None or budget.exhausted:
                return result
        return None

    earliest = min((e.start for e in events), default=datetime.min.replace(tzinfo=timezone.utc))
    return search(earliest, None, (), events, [], ())


def break_gaps(plan: dict, member: Member) -> dict:
    """For each required break, how many of the member's sets come before it."""
    ends = sorted(slot.end for slot, _ in plan["visits"])
    gaps = {}
    for rule, start in plan["breaks"]:
        index = next((i for i, candidate in enumerate(member.breaks) if candidate == rule and i not in gaps), None)
        if index is None:  # a clipped copy of the rule
            index = next(i for i, candidate in enumerate(member.breaks)
                         if candidate.label == rule.label and candidate.minutes == rule.minutes and i not in gaps)
        gaps[index] = sum(end <= start for end in ends)
    return gaps


COMBINATION_LIMIT = 256


def member_alternatives(ctx: Context, member: Member, plan: dict, budget: SearchBudget):
    """Yield feasible plans for one member whose attended sets or break positions differ from `plan`.

    Supported model: a member's plan is the set of performances they attend (each for at least
    half its length), plus, for each required break, which pair of sets it falls between. Feasible
    plans are closed under removing a set that no requirement needs, because removing a set only
    frees time and widens walking gaps under the single walking duration. So if any other feasible
    plan exists, one of these is feasible:
      1. the current plan minus one optional set (same timings);
      2. the current plan plus one set, or with one set swapped for another;
      3. another choice of one set per required artist;
      4. the same sets with the required breaks in different gaps.
    Steps 2-4 are only reached when the plan has no optional set, so they search small inputs
    with timed_plan. Each candidate is validated by the caller.
    """
    current = [slot for slot, _ in plan["visits"]]
    ids = {slot.id for slot in current}
    covered = Counter(slot.artist_id for slot in current)
    optional = [(slot, late) for slot, late in plan["visits"]
                if slot.artist_id not in member.required_artists or covered[slot.artist_id] > 1]
    for slot, late in sorted(optional, key=lambda v: (member.value(v[0]) * fraction(*v), slot_order(v[0]))):
        visits = [v for v in plan["visits"] if v[0].id != slot.id]
        yield plan_for_visits(ctx, member, visits)

    eligible = [slot for slot in ctx.slots if slot.id not in member.hard_blocked]
    by_value = sorted(eligible, key=lambda s: (-member.value(s), slot_order(s)))
    originals = [ctx.by_id[slot.id] for slot in current]
    for slot in by_value:
        if slot.id not in ids and not budget.exhausted:
            yield timed_plan(ctx, member, originals + [slot], budget)
    for old in originals:
        for slot in by_value:
            if slot.id not in ids and not budget.exhausted:
                yield timed_plan(ctx, member, [s for s in originals if s.id != old.id] + [slot], budget)

    choices = [[s for s in eligible if s.artist_id == artist] for artist in sorted(member.required_artists)]
    combos = 0
    for combo in product(*choices):
        if {s.id for s in combo} == ids or len({s.id for s in combo}) < len(combo):
            continue
        combos += 1
        if combos > COMBINATION_LIMIT or budget.exhausted:
            budget.exhausted = True
            return
        yield timed_plan(ctx, member, list(combo), budget)

    if member.breaks:
        baseline_gaps = break_gaps(plan, member)
        for assignment in product(range(len(current) + 1), repeat=len(member.breaks)):
            gaps = dict(enumerate(assignment))
            if gaps == baseline_gaps:
                continue
            combos += 1
            if combos > COMBINATION_LIMIT or budget.exhausted:
                budget.exhausted = True
                return
            yield timed_plan(ctx, member, originals, budget, gaps)


SUGGESTIONS = {
    "required_artist": "Change the artist to a Must See preference, or remove the exclusion or requirement it conflicts with.",
    "required_break": "Widen the break's time window or shorten the break.",
    "walking": "Allow more walking time between these sets, or skip one of them.",
    "walking_limit": "Raise the maximum walking time, or plan sets on the same stage.",
    "time_window": "Widen the arrival and departure times.",
    "meetup": "Move the meetup or widen the arrival and departure times.",
    "blocked_performance": "Remove the exclusion or time limit, or choose a different set.",
    "requirement_conflict": "Make one of these a Must See preference instead of a requirement, or remove one of them.",
    "break_conflict": "Widen the break's time window, shorten it, or make the artist a Must See instead of required.",
    "meetup_conflict": "Move the meetup, or make the artist a Must See instead of required.",
    "search_limit": "Generate again with fewer requirements. The search stopped before it could finish, so this is not proof that no schedule exists.",
    "no_feasible_schedule": "Review required artists, rest windows, walking limits and meetups, then generate again.",
}


def requirement_conflicts(ctx: Context) -> list[dict]:
    """Pairs of confirmed hard requirements that no plan can satisfy together, for one member each.

    Each pair is checked on its own with the exact timing search, so a reported pair is a proof
    (budget permitting) and the user can see which requests to revise.
    """
    found = []
    for member in ctx.members:
        budget = SearchBudget()
        sets = {artist: [s for s in ctx.slots if s.artist_id == artist and s.id not in member.hard_blocked]
                for artist in sorted(member.required_artists)}

        def fits(required=(), breaks=(), meetups=()):
            probe = replace(member, required_artists=set(required), breaks=list(breaks), meetups=list(meetups))
            choices = [sets[a] for a in required]
            return any(timed_plan(ctx, probe, list(combo), budget) is not None
                       for combo in product(*choices) if len({s.id for s in combo}) == len(combo))

        def labels(artist):
            return " or ".join(s.label() for s in sets[artist])

        for first, second in combinations(sets, 2):
            if sets[first] and sets[second] and not fits((first, second)):
                found.append({"code": "requirement_conflict", "user_id": member.user_id, "artist_id": first,
                              "related_artist_id": second,
                              "message": f"Required artists {labels(first)} and {labels(second)} "
                                         f"cannot both be attended: the sets overlap or leave too little time to walk."})
        for artist in sets:
            if not sets[artist]:
                continue
            for rule in member.breaks:
                if not fits((artist,), breaks=(rule,)):
                    found.append({"code": "break_conflict", "user_id": member.user_id, "artist_id": artist,
                                  "start": iso(rule.start), "end": iso(rule.end), "duration_minutes": rule.minutes,
                                  "message": f"The {rule.minutes:g}-minute {rule.label} break between {clock(rule.start, ctx.zone)} "
                                             f"and {clock(rule.end, ctx.zone)} cannot fit around required artist {labels(artist)}."})
            for meetup in member.meetups:
                if not fits((artist,), meetups=(meetup,)):
                    found.append({"code": "meetup_conflict", "user_id": member.user_id, "artist_id": artist,
                                  "message": f"The meetup at {meetup[2]} at {clock(meetup[0], ctx.zone)} conflicts with "
                                             f"required artist {labels(artist)}."})
    return found


def canonical_items(rows: list[dict]) -> tuple:
    """Include schedule content and scope, excluding generated identifiers and metadata."""
    return tuple(sorted(
        (row["item_type"], row.get("user_id") or "", row.get("performance_id") or "",
         iso(parse_time(row["start_time"])), iso(parse_time(row["end_time"])),
         row.get("stage_id") or "", row["label"] if row["item_type"] != "performance" else "")
        for row in rows
    ))


# ---------------------------------------------------------------- public API

@dataclass
class GenerationResult:
    options: list[ScheduleOption]
    diagnostics: list[ScheduleDiagnostic]


def generate_options_result(data: dict) -> GenerationResult:
    """Compute and validate distinct options without storing them."""
    ctx = build_context(data)
    diagnostics: dict[tuple, ScheduleDiagnostic] = {}

    def diagnose(problem):
        diagnostic = ScheduleDiagnostic(**{"suggestion": SUGGESTIONS.get(problem.get("code")), **problem})
        key = (diagnostic.code, diagnostic.user_id, diagnostic.performance_id, diagnostic.message)
        diagnostics.setdefault(key, diagnostic)

    if not ctx.members:
        return GenerationResult([], [ScheduleDiagnostic(code="no_members", message="Add a group member to plan a schedule.")])
    if ctx.problems:
        for problem in ctx.problems:
            diagnose(problem)
        return GenerationResult([], list(diagnostics.values()))

    has_requirements = any(m.required_artists or m.breaks or m.meetups for m in ctx.members)
    if not has_requirements and not any(slot.id not in m.hard_blocked for m in ctx.members for slot in ctx.slots):
        reason = ("The festival has no performances to plan." if not ctx.slots else
                  "The current constraints rule out every performance. Review the requirements to try again.")
        return GenerationResult([], [ScheduleDiagnostic(code="no_eligible_performances", message=reason)])

    objective = data.get("objective")
    first = objective if objective in STRATEGY_ORDER else STRATEGY_ORDER[0]
    order = (first,) + tuple(key for key in STRATEGY_ORDER if key != first)
    raw = raw_strategies(ctx)
    kept = {}
    ideals = {member.user_id: solo_ideal(ctx, member) for member in ctx.members}

    def keep(key, plans, diversified=False):
        rows = plan_items(ctx, plans)
        problems = validate_items(ctx, rows)
        for problem in problems:
            diagnose(problem)
        if problems or not rows:
            return
        signature = canonical_items(rows)
        if signature in kept:
            if not diversified:
                kept[signature][1]["same_as"].append(key)
            return
        details, score = describe(ctx, key, plans, rows, ideals)
        if diversified:
            details["label"] += " alternative"
            details["goal"] = "Changes which sets group members attend while preserving their requirements."
            details["summary"] = details["summary"].replace(STRATEGY_LABELS[key], details["label"], 1)
        kept[signature] = ("alternative" if diversified else key, details, score, plans)

    for key in order:
        keep(key, {m.user_id: finalize(ctx, m, raw[key][m.user_id]) for m in ctx.members})

    def ranking(entry):
        signature, (_, details, score, _) = entry
        return (-score, details["metrics"]["stage_changes"], signature)

    budget = SearchBudget()
    if not kept:
        plans = {}
        for member in ctx.members:
            plan = member_search(ctx, member, budget)
            if plan is None:
                break
            plans[member.user_id] = plan
        if len(plans) == len(ctx.members):
            if not any(plan["visits"] or plan["breaks"] for plan in plans.values()) and not any(m.meetups for m in ctx.members):
                for member in ctx.members:
                    plan = member_search(ctx, member, budget, require_visit=True)
                    if plan is not None:
                        plans[member.user_id] = plan
                        break
            keep(first, plans)

    if len(kept) == 1:
        # Requirements validate per member, so any different group itinerary has
        # at least one member route that can be substituted independently.
        _, _, _, baseline = next(iter(kept.values()))
        # Try the least expensive changes to the existing allocation before searching.
        removals = sorted(
            (member.points[slot.id] * fraction(slot, late), member.user_id, slot.id)
            for member in ctx.members for slot, late in baseline[member.user_id]["visits"]
            if slot.artist_id not in member.required_artists
        )
        members = {m.user_id: m for m in ctx.members}
        for _, user_id, slot_id in removals[:8]:
            member = members[user_id]
            previous = baseline[user_id]["visits"]
            required = {slot.id for slot, _ in previous if slot.artist_id in member.required_artists}
            slots = [ctx.by_id[slot.id] for slot, _ in previous if slot.id != slot_id]
            alternative = finalize(ctx, member, slots)
            keep(first, {**baseline, user_id: alternative}, diversified=True)
            path = best_path(
                ctx.slots,
                lambda slot, late: (member.value(slot) + 10 * (slot.id in required)) * fraction(slot, late),
                lambda slot: slot.id != slot_id and slot.id not in member.blocked,
                ctx.walk_minutes, member.max_walk,
            )
            replanned = finalize(ctx, member, [slot for slot, _ in path])
            keep(first, {**baseline, user_id: replanned}, diversified=True)

        if len(kept) > 2:
            primary = next(iter(kept))
            best_alternative = min((entry for entry in kept.items() if entry[0] != primary), key=ranking)
            kept = {primary: kept[primary], best_alternative[0]: best_alternative[1]}

        if len(kept) == 1:
            # Complete search for the supported model (see member_alternatives). Members are
            # validated independently, so changing one member's plan is enough.
            for member in ctx.members:
                uid = member.user_id
                pattern = attendance_pattern(ctx, member, baseline[uid])
                for alternative in member_alternatives(ctx, member, baseline[uid], budget):
                    if alternative is not None and attendance_pattern(ctx, member, alternative) != pattern:
                        keep(first, {**baseline, uid: alternative}, diversified=True)
                    if len(kept) >= 2 or budget.exhausted:
                        break
                if len(kept) >= 2 or budget.exhausted:
                    break

    ranked = sorted(kept.items(), key=ranking)
    if objective in STRATEGY_ORDER and len(ranked) > 2:
        preferred = next((entry for entry in ranked if entry[1][0] == objective), None)
        selected = [preferred] if preferred is not None else []
        selected.extend(entry for entry in ranked if entry != preferred)
        ranked = sorted(selected[:2], key=ranking)
    if len(ranked) < 2:
        if budget.exhausted:
            diagnose({"code": "search_limit", "message": "The search limit was reached before another feasible schedule could be found."})
        elif ranked:
            diagnose({"code": "no_distinct_alternative", "message": "Only one schedule fits the current requirements: no other choice of sets or break times satisfies them."})
        else:
            # Lead with the pairs of confirmed requirements that cannot hold together.
            conflicts = requirement_conflicts(ctx)
            earlier = list(diagnostics.values())
            diagnostics.clear()
            for problem in conflicts:
                diagnose(problem)
            for diagnostic in earlier:
                diagnostics.setdefault((diagnostic.code, diagnostic.user_id, diagnostic.performance_id, diagnostic.message), diagnostic)
            diagnose({"code": "no_feasible_schedule", "message": "No schedule satisfies all current requirements. Review required artists, walking limits, rest windows, and meetups."})

    group_id = UUID(ctx.group_id)
    options = [
        ScheduleOption(id=uuid4(), group_id=group_id, schedule_id=None, option_type=key, score=score, details_json=json.dumps(details))
        for _, (key, details, score, _) in ranked[:3]
    ]
    if options:
        diagnostics = {k: d for k, d in diagnostics.items() if d.code in ("no_distinct_alternative", "search_limit")}
    return GenerationResult(options, list(diagnostics.values()))


def generate_options(data: dict) -> list[ScheduleOption]:
    """Compatibility wrapper for callers that consume schedule options only."""
    return generate_options_result(data).options


def load_scheduling_data(db, group_id) -> dict:
    """Read a group's members, festival performances, preferences and saved constraints."""
    group = db.execute("SELECT g.id, g.festival_id, f.timezone FROM groups g JOIN festivals f ON f.id=g.festival_id WHERE g.id=?", (str(group_id),)).fetchone()
    if group is None:
        raise LookupError(f"Group {group_id} not found")
    members = [r["user_id"] for r in db.execute("SELECT user_id FROM group_members WHERE group_id=? ORDER BY user_id", (group["id"],))]
    performances = [dict(r) for r in db.execute(
        "SELECT p.id, p.artist_id, a.name AS artist_name, p.stage_id, s.name AS stage_name, p.start_time, p.end_time "
        "FROM performances p JOIN artists a ON a.id=p.artist_id JOIN stages s ON s.id=p.stage_id "
        f"WHERE p.festival_id=? AND {visible('p')} ORDER BY p.start_time, p.id", (group["festival_id"], group["id"]))]
    stages = [dict(r) for r in db.execute(
        f"SELECT s.id, s.name FROM stages s WHERE s.festival_id=? AND {visible('s')} ORDER BY s.id",
        (group["festival_id"], group["id"]))]
    preferences = [dict(r) for r in db.execute(
        "SELECT user_id, artist_id, priority FROM artist_preferences WHERE group_id=? ORDER BY user_id, artist_id", (group["id"],))]
    constraints = []
    for row in db.execute("SELECT user_id, type, parameters_json FROM scheduling_constraints WHERE group_id=? ORDER BY rowid", (group["id"],)):
        constraints.append(normalize_constraint(dict(row)))
    return {"group_id": group["id"], "timezone": group["timezone"], "members": members, "performances": performances,
            "preferences": preferences, "constraints": constraints, "stages": stages}


def generate_schedule_options_result(group_id, constraints=None, db=None) -> GenerationResult:
    """Load a group's data plus extra constraints and compute options without storing them."""
    if db is None:
        from .database import transaction
        with transaction() as connection:
            return generate_schedule_options_result(group_id, constraints, connection)
    data = load_scheduling_data(db, group_id)
    data["constraints"].extend(normalize_constraint(c) for c in constraints or [])
    return generate_options_result(data)


def generate_schedule_options(group_id, constraints=None, db=None) -> list[ScheduleOption]:
    """Compatibility wrapper for callers that consume schedule options only."""
    return generate_schedule_options_result(group_id, constraints, db).options


def store_options(db, options) -> None:
    for option in options:
        row = option.model_dump(mode="json")
        db.execute("INSERT INTO schedule_options (id, group_id, schedule_id, option_type, score, details_json) "
                   "VALUES (:id, :group_id, :schedule_id, :option_type, :score, :details_json)", row)


def detect_conflicts(items, walking_minutes: float = DEFAULT_WALK_MINUTES) -> list[dict]:
    """Find problems in ONE person's items.

    items: dicts with start_time and end_time, optionally id, performance_id, label,
    stage_id, stage_name and item_type. Breaks reserve time inside walking gaps.
    Returns [{type, items, minutes, message}] where type is
    "overlap" (hard conflict) or "walking" (gap between stages shorter than the walk;
    the person arrives late). Pass walking_minutes=0 to check overlaps only.
    """
    entries = []
    for index, item in enumerate(items):
        ref = str(item.get("id") or item.get("performance_id") or index)
        entries.append({
            "ref": ref, "label": item.get("label") or ref,
            "start": parse_time(item["start_time"]), "end": parse_time(item["end_time"]),
            "stage_id": item.get("stage_id"), "stage_name": item.get("stage_name") or item.get("stage_id"),
            "item_type": item.get("item_type"),
        })
    entries.sort(key=lambda e: (e["start"], e["end"], e["ref"]))
    conflicts = []
    for i, first in enumerate(entries):
        for second in entries[i + 1:]:
            if second["start"] >= first["end"]:
                break
            minutes = round(minutes_between(second["start"], min(first["end"], second["end"])))
            conflicts.append({"type": "overlap", "items": [first["ref"], second["ref"]], "minutes": minutes,
                              "message": f"{first['label']} and {second['label']} overlap by {minutes} min"})
    if walking_minutes:
        staged = [e for e in entries if e["stage_id"]]
        breaks = [e for e in entries if e["item_type"] == "break"]
        for first, second in zip(staged, staged[1:]):
            if first["stage_id"] == second["stage_id"] or second["start"] < first["end"]:
                continue
            gap = minutes_between(first["end"], second["start"])
            reserved_until = first["end"]
            for rest in breaks:
                start = max(reserved_until, rest["start"])
                end = min(second["start"], rest["end"])
                if start < end:
                    gap -= minutes_between(start, end)
                    reserved_until = end
            if gap < walking_minutes:
                short = round(walking_minutes - gap)
                conflicts.append({"type": "walking", "items": [first["ref"], second["ref"]], "minutes": short,
                                  "message": f"Only {round(gap)} min to walk from {first['stage_name']} to {second['stage_name']} "
                                             f"({walking_minutes:g} min needed): {short} min late to {second['label']}"})
    return conflicts


def score_schedule(assignments, performances, preferences, members=None) -> dict:
    """Score who-sees-what with the standard weights (full attendance assumed).

    assignments: {user_id: [performance_id, ...]}, or a flat list everyone attends
    (then `members`, or everyone with preferences, is used).
    """
    slots = {s.id: s for s in load_slots(performances)}
    priorities = {(str(p["user_id"]), str(p["artist_id"])): p["priority"] for p in preferences}
    if not isinstance(assignments, dict):
        everyone = members if members is not None else sorted({u for u, _ in priorities})
        assignments = {str(m): list(assignments) for m in everyone}
    performing = {s.artist_id for s in slots.values()}
    result, total = {}, 0.0
    for user_id, performance_ids in assignments.items():
        user_id = str(user_id)
        attended = [slots[str(p)] for p in performance_ids if str(p) in slots]
        points = sum(WEIGHTS.get(priorities.get((user_id, s.artist_id)), UNRATED_WEIGHT) for s in attended)
        must = {a for (u, a), p in priorities.items() if u == user_id and p == "must_see" and a in performing}
        seen = {s.artist_id for s in attended}
        total += points
        result[user_id] = {
            "points": points,
            "must_sees_covered": len(must & seen),
            "must_sees_total": len(must),
            "missed_must_see_artist_ids": sorted(must - seen),
            "skips_attended": [s.id for s in attended if priorities.get((user_id, s.artist_id)) == "skip"],
            "unknown_performance_ids": [str(p) for p in performance_ids if str(p) not in slots],
        }
    return {"total": total, "members": result, "weights": {**WEIGHTS, "unrated": UNRATED_WEIGHT}}


def suggest_replacements(data, user_id, current_performance_ids, drop_performance_id=None, limit=3) -> list[dict]:
    """Sets one member could attend instead of `drop_performance_id` (or in free time).

    Candidates must fit with the member's other sets (no overlap, walking, limits,
    exclusions, time windows) and, when a set is dropped, overlap its time. Ranked by
    the member's preference value. Returns dicts with performance_id, artist_name,
    stage_name, start_time, end_time, priority, points, late_minutes and reason.
    """
    ctx = build_context(data)
    member = next((m for m in ctx.members if m.user_id == str(user_id)), None)
    if member is None:
        raise ValueError(f"{user_id} is not a group member")
    drop = ctx.by_id.get(str(drop_performance_id)) if drop_performance_id else None
    keep = [ctx.by_id[str(p)] for p in current_performance_ids if str(p) in ctx.by_id and (drop is None or str(p) != drop.id)]
    keep_ids = {s.id for s in keep}
    found = []
    for slot in ctx.slots:
        if slot.id in keep_ids or (drop and slot.id == drop.id) or slot.id in member.blocked:
            continue
        if drop and not (slot.start < drop.end and drop.start < slot.end):
            continue
        visits = rebuild(keep + [slot], ctx.walk_minutes, member.max_walk)
        if len(visits) != len(keep) + 1:
            continue
        late = next(l for s, l in visits if s.id == slot.id)
        value = member.value(slot) * fraction(slot, late)
        priority = member.priority[slot.id] or "unrated"
        reason = priority.replace("_", "-") + (f", arrive {round(late)} min late after walking" if late > EPSILON else "")
        found.append((-value, slot.start, slot.id, {
            "performance_id": slot.id, "artist_name": slot.artist_name, "stage_name": slot.stage_name,
            "start_time": iso(slot.start), "end_time": iso(slot.end), "priority": member.priority[slot.id],
            "points": round(member.points[slot.id] * fraction(slot, late), 2), "late_minutes": round(late), "reason": reason,
        }))
    return [entry[-1] for entry in sorted(found, key=lambda e: e[:3])[:limit]]
