"""Deterministic group schedule generation for SetSync (Agent 4).

Plain Python: no FastAPI and no database writes, so the AI module (Agent 5) and
tests can call it directly. See docs/scheduling.md for the full contract.

Public functions
----------------
generate_options(data) -> list[ScheduleOption]
    Agent 5's engine contract. `data` is the dict built by load_scheduling_data()
    (or Agent 5's load_scheduling_input()). Computes up to three options; it does
    not store them.
generate_schedule_options(group_id, constraints=None, db=None, walking_minutes=10) -> list[ScheduleOption]
    Loads the group's data (and saved constraints), adds `constraints`, and computes
    options with `walking_minutes` between two stages. Opens its own connection when
    `db` is None. Does not store options.
load_scheduling_data(db, group_id) -> dict
store_options(db, options) -> None
detect_conflicts(items, walking_minutes=10) -> list[dict]
score_schedule(assignments, performances, preferences, members=None) -> dict
suggest_replacements(data, user_id, current_performance_ids, drop_performance_id=None, limit=3) -> list[dict]

Scoring: must_see=+3, interested=+1, unrated=0, skip=-2 per member per set.
A set on another stage is only planned when the walk fits before it starts.
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone, tzinfo
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from .lineup import visible
from .models import ScheduleOption

WEIGHTS = {"must_see": 3.0, "interested": 1.0, "skip": -2.0}
UNRATED_WEIGHT = 0.0
DEFAULT_WALK_MINUTES = 10      # assumed walk between two different stages
MAX_LATE_FRACTION = 0.0        # share of a set a walk may cost; 0: the walk must fit before the set starts
MEETUP_MINUTES = 15            # length of a meetup taken from a `meetup` constraint
STAGE_BONUS = 0.5              # planning bonus for a member's preferred stage
WALK_PENALTY = 0.5             # planning penalty per stage change for "walk as little as possible"
TOGETHER_WEIGHT = 1.0          # max_together: bonus per extra member at a set
MAX_ROUNDS = 4                 # best-response rounds for the coordinated strategies
EPSILON = 1e-9

STRATEGY_ORDER = ("balanced", "max_must_sees", "max_together")
STRATEGY_LABELS = {"balanced": "Balanced", "max_must_sees": "Max must-sees", "max_together": "Max togetherness", "alternative": "Alternative"}
STRATEGY_GOALS = {
    "balanced": "Everyone mostly sees what they like, and friends stay together when it costs little.",
    "max_must_sees": "Cover as many must-sees as possible, even if the group splits up.",
    "max_together": "The whole group follows one shared path through the day.",
    "alternative": "The next best schedule: it leaves out one set of the only other option.",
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

    @property
    def minutes(self) -> float:
        return minutes_between(self.start, self.end)

    def label(self) -> str:
        return f"{self.artist_name} ({self.stage_name}, {clock(self.start, self.zone)}-{clock(self.end, self.zone)})"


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
    minutes: int
    label: str


@dataclass
class Member:
    user_id: str
    points: dict = field(default_factory=dict)         # slot id -> preference weight
    priority: dict = field(default_factory=dict)       # slot id -> must_see/interested/skip/None
    must_see_artists: set = field(default_factory=set)
    preferred_stages: set = field(default_factory=set)
    blocked: dict = field(default_factory=dict)        # slot id -> reason the member cannot attend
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
    objective: str | None = None   # the one strategy to plan with, from an `objective` constraint
    notes: list = field(default_factory=list)
    applied: list = field(default_factory=list)


def fraction(slot: Slot, late: float) -> float:
    return (slot.minutes - late) / slot.minutes


# ---------------------------------------------------------------- constraints

def _required_artist(ctx, member, params):
    artist_id = str(params["artist_id"])
    member.must_see_artists.add(artist_id)
    for slot in ctx.slots:
        if slot.artist_id == artist_id:
            member.points[slot.id] = WEIGHTS["must_see"]


def _excluded_artist(ctx, member, params):
    artist_id = str(params["artist_id"])
    member.must_see_artists.discard(artist_id)
    for slot in ctx.slots:
        if slot.artist_id == artist_id:
            member.blocked.setdefault(slot.id, "excluded artist")


def _preferred_stage(ctx, member, params):
    member.preferred_stages.add(str(params["stage_id"]))


def _break(ctx, member, params):
    start, end = parse_time(params["start"]), parse_time(params["end"])
    minutes = int(params["duration_minutes"])
    if minutes <= 0 or minutes_between(start, end) < minutes:
        raise ValueError("break does not fit its window")
    member.breaks.append(BreakRule(start, end, minutes, params.get("label") or "break"))


def _time_window(ctx, member, params):
    start = parse_time(params["start"]) if params.get("start") else None
    end = parse_time(params["end"]) if params.get("end") else None
    if start is None and end is None:
        raise ValueError("empty time window")
    span = f"{clock(start, ctx.zone) if start else '...'}-{clock(end, ctx.zone) if end else '...'}"
    for slot in ctx.slots:
        if (start and slot.start < start) or (end and slot.end > end):
            member.blocked.setdefault(slot.id, f"outside time window {span}")


def _max_walking(ctx, member, params):
    limit = params.get("max_minutes")
    if limit is None:
        member.fewer_walks = True
    else:
        limit = float(limit)
        member.max_walk = limit if member.max_walk is None else min(member.max_walk, limit)


def _meetup(ctx, member, params):
    start = parse_time(params["time"])
    end = start + timedelta(minutes=MEETUP_MINUTES)
    location = str(params["location"])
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
    "objective": None,
}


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
        ctx.notes.append("Ignored a constraint with unreadable parameters")
        return
    kind, owner, params = constraint["type"], constraint["user_id"], constraint["parameters"]
    if kind not in CONSTRAINT_HANDLERS:
        ctx.notes.append(f"Ignored unknown constraint type '{kind}'")
        return
    targets = ctx.members if owner is None else [m for m in ctx.members if m.user_id == owner]
    if not targets:
        ctx.notes.append(f"Ignored {kind} constraint for {owner}: not a group member")
        return
    try:
        if kind == "togetherness":
            ctx.together_requested = True
        elif kind == "objective":
            if params["strategy"] not in STRATEGY_ORDER:
                raise ValueError("unknown strategy")
            ctx.objective = params["strategy"]
        else:
            for member in targets:
                CONSTRAINT_HANDLERS[kind](ctx, member, params)
    except (KeyError, ValueError, TypeError) as error:
        ctx.notes.append(f"Ignored {kind} constraint: invalid parameters ({error})")
        return
    ctx.applied.append(constraint)


def build_context(data: dict) -> Context:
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
    for constraint in data.get("constraints") or []:
        apply_constraint(ctx, constraint)
    return ctx


# ---------------------------------------------------------------- path search

def transition_late(prev: Slot, nxt: Slot, walk: float, max_walk: float | None):
    """Minutes late to `nxt` after staying for all of `prev`; None if not feasible."""
    if prev.end > nxt.start:
        return None
    distance = 0.0 if prev.stage_id == nxt.stage_id else walk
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
        candidate = (gain(slot, 0.0), None, 0.0)
        for j in range(i):
            if best[j] is None:
                continue
            prev = slots[j]
            late = transition_late(prev, slot, walk, max_walk)
            if late is None:
                continue
            total = best[j][0] + gain(slot, late) - (change_penalty if prev.stage_id != slot.stage_id else 0.0)
            if total > candidate[0] + EPSILON:
                candidate = (total, j, late)
        best[i] = candidate
    end, top = None, EPSILON
    for i, entry in enumerate(best):
        if entry is not None and entry[0] > top + EPSILON:
            end, top = i, entry[0]
    path = []
    while end is not None:
        path.append((slots[end], best[end][2]))
        end = best[end][1]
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


def busy_intervals(member: Member, visits, walk):
    busy = []
    for index, (slot, late) in enumerate(visits):
        busy.append((slot.start + timedelta(minutes=late), slot.end))
        if index + 1 < len(visits) and visits[index + 1][0].stage_id != slot.stage_id:
            busy.append((slot.end, slot.end + timedelta(minutes=walk)))
    busy.extend((start, end) for start, end, _ in member.meetups)
    return sorted(busy)


def find_gap(busy, rule: BreakRule):
    cursor = rule.start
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


def finalize(ctx: Context, member: Member, slots) -> dict:
    """Time a member's sets, then drop their least valuable sets until every break fits."""
    visits = rebuild([s for s in slots if s.id not in member.blocked], ctx.walk_minutes, member.max_walk)
    dropped = []
    while True:
        busy = busy_intervals(member, visits, ctx.walk_minutes)
        placements, missing = [], None
        for rule in member.breaks:
            start = find_gap(busy, rule)
            if start is None:
                missing = rule
                break
            placements.append((rule, start))
            busy = sorted(busy + [(start, start + timedelta(minutes=rule.minutes))])
        inside = [] if missing is None else [v for v in visits if v[0].start < missing.end and missing.start < v[0].end]
        if missing is None or not inside:
            unplaced = [] if missing is None else [r for r in member.breaks if r not in {p[0] for p in placements}]
            return {"visits": visits, "breaks": placements, "dropped": dropped, "unplaced": unplaced}
        victim = min(inside, key=lambda v: (member.value(v[0]) * fraction(*v), v[0].start, v[0].id))
        dropped.append((victim[0], missing.label))
        visits = rebuild([v[0] for v in visits if v is not victim], ctx.walk_minutes, member.max_walk)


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
            key = ("performance", slot.id, slot.start + timedelta(minutes=late), slot.end, slot.label(), slot.stage_id)
            shared.setdefault(key, set()).add(user_id)
        for rule, start in plan["breaks"]:
            key = ("break", None, start, start + timedelta(minutes=rule.minutes), rule.label, None)
            shared.setdefault(key, set()).add(user_id)
        for start, end, location in members[user_id].meetups:
            key = ("meetup", None, start, end, f"Meetup at {location}", None)
            shared.setdefault(key, set()).add(user_id)
    everyone = set(members)
    rows = []
    for (kind, performance_id, start, end, label, stage_id), users in shared.items():
        owners = [None] if users == everyone else sorted(users)
        for owner in owners:
            rows.append((start, kind, owner or "", performance_id or "", {
                "item_type": kind, "performance_id": performance_id, "user_id": owner,
                "start_time": iso(start), "end_time": iso(end), "label": label, "stage_id": stage_id,
            }))
    return [row[-1] for row in sorted(rows, key=lambda r: r[:4])]


def member_items(plan_rows, user_id):
    return [i for i in plan_rows if i["user_id"] in (None, user_id)]


def describe(ctx: Context, key: str, plans: dict) -> tuple[dict, float]:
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
        ideal = solo_ideal(ctx, member)
        satisfaction = 1.0 if ideal <= EPSILON else max(0.0, min(1.0, points / ideal))
        changes = sum(1 for a, b in zip(visits, visits[1:]) if a[0].stage_id != b[0].stage_id)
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
        for slot, late in visits:
            if member.priority[slot.id] == "skip":
                tradeoffs.append(f"Sits through {slot.label()}, marked skip, to stay with friends")
            if late > EPSILON:
                tradeoffs.append(f"Arrives {round(late)} min late to {slot.label()} after walking from another stage")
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

    rows = plan_items(ctx, plans)
    problems = []
    for member in ctx.members:
        for conflict in detect_conflicts(member_items(rows, member.user_id), walking_minutes=0):
            problems.append(f"{member.user_id}: {conflict['message']}")
        for slot, _ in plans[member.user_id]["visits"]:
            if slot.id in member.blocked:
                problems.append(f"{member.user_id}: attends blocked set {slot.label()}")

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
        checks.append("Every requested break has a free slot" if not any(p["unplaced"] for p in plans.values())
                      else "Some breaks could not be placed (see member tradeoffs)")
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
            "total_score": round(total, 2),
            "must_sees_covered": covered,
            "must_sees_total": must_total,
            "shared_ratio": round(shared_ratio, 3),
            "fairness": round(fairness, 3),
            "stage_changes": stage_changes,
        },
        "items": rows,
        "feasibility": {"feasible": not problems, "checks": checks, "problems": problems, "notes": list(ctx.notes)},
        "assumptions": {
            "weights": {**WEIGHTS, "unrated": UNRATED_WEIGHT},
            "walking_minutes_between_stages": ctx.walk_minutes,
            "max_late_fraction": MAX_LATE_FRACTION,
            "meetup_minutes": MEETUP_MINUTES,
        },
        "constraints_applied": ctx.applied,
        "same_as": [],
    }
    return details, round(total, 2)


# ---------------------------------------------------------------- public API

def rank(option):
    """Sort key: preference score, highest first; equal scores put fewer stage changes first."""
    key, details, score = option
    return (-score, details["metrics"]["stage_changes"])


def loses_required(ctx: Context, details: dict) -> bool:
    """True when a member of this plan misses an artist they are required to see: their own constraint, or the whole group's (no owner)."""
    for constraint in ctx.applied:
        for member in details["members"]:
            mine = constraint["type"] == "required_artist" and constraint["user_id"] in (None, member["user_id"])
            if mine and str(constraint["parameters"]["artist_id"]) in member["missed_must_see_artist_ids"]:
                return True
    return False


def alternative(ctx: Context, only: dict) -> list:
    """A second option when only one schedule is left: plan again without one of its sets."""
    found = []
    for skipped in only["selected_performance_ids"]:
        fewer = replace(ctx, slots=[s for s in ctx.slots if s.id != skipped])
        raw = raw_strategies(fewer)[only["strategy"]]
        plans = {m.user_id: finalize(ctx, m, raw[m.user_id]) for m in ctx.members}
        details, score = describe(ctx, "alternative", plans)
        # Keep it only if somebody still sees a set, nothing clashes, and no required artist is lost.
        if details["selected_performance_ids"] and details["feasibility"]["feasible"] and not loses_required(ctx, details):
            found.append(("alternative", details, score))
    return sorted(found, key=rank)[:1]


def generate_options(data: dict) -> list[ScheduleOption]:
    """Agent 5 contract: compute up to three distinct, feasible options. Does not store them.

    data keys: group_id, members, performances (id, artist_id, stage_id, start_time, end_time,
    optional artist_name/stage_name), preferences (user_id, artist_id, priority),
    constraints ({user_id, type, parameters}), optional walking_minutes, optional timezone (the
    festival's IANA zone, used for clock times in tradeoff text; default UTC). Other keys are ignored.
    Options come back ranked by score, highest first; equal scores put fewer stage changes first.
    An `objective` constraint ({"strategy": one of STRATEGY_ORDER}) plans with that strategy only.
    A strategy that loses a required artist is left out when another keeps it. When one schedule is left,
    an `alternative` option is added if another feasible schedule exists (one that still has every
    required artist). Returns [] when there is nothing to plan.
    """
    ctx = build_context(data)
    if not ctx.members or not ctx.slots:
        return []
    raw = raw_strategies(ctx)
    kept: list = []
    signatures: dict = {}
    for key in STRATEGY_ORDER:
        # A selected objective plans with that strategy only; the alternative below is then the second option.
        if ctx.objective and key != ctx.objective:
            continue
        plans = {m.user_id: finalize(ctx, m, raw[key][m.user_id]) for m in ctx.members}
        if not any(plan["visits"] for plan in plans.values()): # skip if nobody has any sets
            continue
        signature = tuple((uid, tuple(s.id for s, _ in plans[uid]["visits"])) for uid in sorted(plans)) # fingerprint of the member to the sets they are seeing in sorted order of the user id
        if signature in signatures: # if a duplicate plan already exists
            signatures[signature]["same_as"].append(key) # remove duplicate plan by merging, part of details "same_as" (ex: same as: max_together)
            continue
        details, score = describe(ctx, key, plans)
        if not details["feasibility"]["feasible"]:
            continue
        signatures[signature] = details
        kept.append((key, details, score))
    # An option that loses a required artist is left out, unless every option does: the caller then explains why.
    valid = [option for option in kept if not loses_required(ctx, option[1])]
    if valid:
        kept = valid
    if len(kept) == 1:
        kept += alternative(ctx, kept[0][1])
    kept.sort(key=rank)
    if len(kept) == 1:
        kept[0][1]["summary"] += " Only one option: no other feasible schedule was found."
    group_id = UUID(str(data["group_id"]))
    return [
        ScheduleOption(id=uuid4(), group_id=group_id, schedule_id=None, option_type=key, score=score, details_json=json.dumps(details))
        for key, details, score in kept
    ]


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
    preferences = [dict(r) for r in db.execute(
        "SELECT user_id, artist_id, priority FROM artist_preferences WHERE group_id=? ORDER BY user_id, artist_id", (group["id"],))]
    constraints = []
    for row in db.execute("SELECT user_id, type, parameters_json FROM scheduling_constraints WHERE group_id=? ORDER BY rowid", (group["id"],)):
        constraints.append(normalize_constraint(dict(row)))
    return {"group_id": group["id"], "timezone": group["timezone"], "members": members, "performances": performances,
            "preferences": preferences, "constraints": constraints}


def generate_schedule_options(group_id, constraints=None, db=None, walking_minutes=DEFAULT_WALK_MINUTES) -> list[ScheduleOption]:
    """Load a group's data plus extra `constraints` and compute options (not stored)."""
    if db is None:
        from .database import transaction
        with transaction() as connection:
            return generate_schedule_options(group_id, constraints, connection, walking_minutes)
    data = load_scheduling_data(db, group_id)
    data["walking_minutes"] = walking_minutes
    data["constraints"].extend(normalize_constraint(c) for c in constraints or [])
    return generate_options(data)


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
