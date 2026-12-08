"""Explanations built from the group's data, without the LLM.

explain_conflicts: finds overlaps and short walks in one member's complete plan (saved or an
                   unsaved draft) and recommends changes that are validated against the whole
                   plan with the engine's validate_items (route POST /ai/explain-conflict).
explain_changes:   what each generated option changes compared with the applied group plan (or an
                   earlier option), and which confirmed requirements it satisfies. Called by both
                   generation routes before options are stored, so the facts survive reloads.

Every fact here is computed from the database and the engine; nothing is decided by an LLM.
"""
import json
from dataclasses import replace
from datetime import timedelta

from fastapi import HTTPException

from .scheduling_engine import (
    DEFAULT_WALK_MINUTES, EPSILON, MAX_LATE_FRACTION, build_context, clock, find_gap, iso,
    load_scheduling_data, meetup_stage, minutes_between, overnight_gap, parse_time, validate_items,
)
from .schemas import (
    ConflictChange, ConflictDetail, ConflictExplanationResponse, ConflictPerformance, ConflictRecommendation,
    ConflictRequest, ProposedItem,
)

NO_CONFLICTS = "No conflicts found: these performances don't overlap and need no walk between stages."
ADJUSTMENTS = ("leave_earlier", "arrive_later", "shorten_both")


# ---------------------------------------------------------------- shared helpers

def time_format(ctx):
    """Clock times at the festival, with the weekday when the lineup spans several days."""
    days = {slot.start.astimezone(ctx.zone).date() for slot in ctx.slots}
    if len(days) > 1:
        return lambda moment: moment.astimezone(ctx.zone).strftime("%a %H:%M")
    return lambda moment: clock(moment, ctx.zone)


def points(member, slot, start, end):
    """Preference points for attending part of a set, as the optimizer scores it."""
    return member.points.get(slot.id, 0.0) * minutes_between(start, end) / slot.minutes


def member_context(data, user_id, walking_minutes):
    """The engine context reduced to one member, with that member's confirmed constraints."""
    data = {**data, "members": [str(user_id)]}
    if walking_minutes is not None:
        data["walking_minutes"] = walking_minutes
    ctx = build_context(data)
    if not ctx.members:
        raise HTTPException(403, "You are not a member of this group")
    return ctx, ctx.members[0]


# ---------------------------------------------------------------- the plan being explained

def plan_entries(ctx, member, rows):
    """Normalize schedule rows (dicts) into timeline entries keyed by their position."""
    entries = []
    for row in rows:
        kind = row["item_type"]
        start, end = parse_time(row["start_time"]), parse_time(row["end_time"])
        slot = ctx.by_id.get(str(row["performance_id"])) if row.get("performance_id") else None
        name = row.get("break_name")
        location = row.get("break_location")
        if kind == "performance":
            stage, label = slot.stage_id, slot.artist_name
        else:
            stage = meetup_stage(ctx, location)
            label = name or ("Meetup" if kind == "meetup" else "Break")
        entries.append({"id": row.get("id"), "item_type": kind, "slot": slot, "start": start, "end": end,
                        "stage": stage, "label": label, "break_name": name, "break_location": location,
                        "synthetic": False})
    # Meetups the member confirmed are part of their day even if the plan does not list them.
    for start, end, location in member.meetups:
        if not any(e["item_type"] == "meetup" and e["start"] == start for e in entries):
            entries.append({"id": None, "item_type": "meetup", "slot": None, "start": start, "end": end,
                            "stage": meetup_stage(ctx, location), "label": f"Meetup at {location}",
                            "break_name": None, "break_location": location, "synthetic": True})
    return entries


def ordered(entries):
    return sorted(entries, key=lambda e: (e["start"], e["end"], e["label"]))


def place(ctx, entry):
    if entry["slot"] is not None:
        return entry["slot"].stage_name
    return ctx.stages.get(entry["stage"]) or entry["break_location"] or "your location"


def key_of(entry):
    return entry["slot"].id if entry["slot"] is not None else f"{entry['item_type']}:{entry['label']}:{iso(entry['start'])}"


def longest_free(start, end, busy):
    best, cursor = 0.0, start
    for first, last in sorted(busy):
        if last <= cursor:
            continue
        if first >= end:
            break
        best = max(best, minutes_between(cursor, min(first, end)))
        cursor = max(cursor, last)
    return max(best, minutes_between(cursor, end)) if cursor < end else best


def find_conflicts(ctx, entries):
    """Overlaps (any two entries, consecutive or not) and walks shorter than the allowance.

    Uses attendance windows, so a valid partial attendance is not a conflict. Walking follows the
    engine: one walking duration between different stages, contiguous and separate from other
    activities, and none across an overnight gap. Entries without a known stage need no walk.
    """
    timeline = ordered(entries)
    conflicts = []
    for index, first in enumerate(timeline):
        for second in timeline[index + 1:]:
            if second["start"] >= first["end"]:
                break
            if first["slot"] is None and second["slot"] is None:
                continue
            minutes = minutes_between(second["start"], min(first["end"], second["end"]))
            conflicts.append({"type": "overlap", "first": first, "second": second, "overlap": minutes})
    located = [entry for entry in timeline if entry["stage"]]
    for first, second in zip(located, located[1:]):
        if (first["stage"] == second["stage"] or second["start"] < first["end"] or not ctx.walk_minutes
                or overnight_gap(ctx, first["end"], second["start"])
                or (first["slot"] is None and second["slot"] is None)):
            continue
        busy = [(e["start"], e["end"]) for e in timeline if e is not first and e is not second]
        available = longest_free(first["end"], second["start"], busy)
        if available + EPSILON < ctx.walk_minutes:
            conflicts.append({"type": "walking", "first": first, "second": second, "available": available,
                              "gap": minutes_between(first["end"], second["start"])})
    return conflicts


def conflict_key(conflict):
    return conflict["type"], key_of(conflict["first"]), key_of(conflict["second"])


def validation_rows(entries):
    return [{"item_type": e["item_type"], "performance_id": e["slot"].id if e["slot"] else None, "user_id": None,
             "start_time": iso(e["start"]), "end_time": iso(e["end"]),
             "label": e["break_name"] or e["label"], "stage_id": e["stage"] if e["slot"] is None else None}
            for e in entries]


def problem_keys(ctx, member, entries):
    """Every problem the shared validator finds in this plan, plus room for unlisted required breaks."""
    single = replace(ctx, members=[member], problems=[])
    keys = {(p["code"], p["message"]) for p in validate_items(single, validation_rows(entries))}
    busy = sorted((e["start"], e["end"]) for e in entries)
    for rule in member.breaks:
        listed = any(e["item_type"] == "break" and (e["break_name"] or "") == rule.label
                     and rule.start <= e["start"] and e["end"] <= rule.end for e in entries)
        if not listed and find_gap(busy, rule) is None:
            keys.add(("break_room", rule.label))
    return keys


def performance_view(entry):
    slot = entry["slot"]
    return ConflictPerformance(performance_id=slot.id, artist_name=slot.artist_name, stage_name=slot.stage_name,
                               start_time=entry["start"], end_time=entry["end"],
                               set_start_time=slot.start, set_end_time=slot.official_end or slot.end)


def proposed(entries):
    return [ProposedItem(id=str(e["id"]) if e["id"] else None, item_type=e["item_type"], performance_id=e["slot"].id if e["slot"] else None,
                         start_time=e["start"], end_time=e["end"], break_name=e["break_name"],
                         break_location=e["break_location"])
            for e in ordered(entries) if not e["synthetic"]]


# ---------------------------------------------------------------- recommendations

def candidates(ctx, member, entries, conflict, fmt):
    """Concrete edits that might resolve one conflict. Each is validated by the caller."""
    first, second = conflict["first"], conflict["second"]
    need = ctx.walk_minutes if (first["stage"] and second["stage"] and first["stage"] != second["stage"]
                                and not overnight_gap(ctx, first["end"], second["start"])) else 0.0
    gap = timedelta(minutes=need)

    def edited(target, **changes):
        new = {**target, **changes}
        return [new if e is target else e for e in entries], [(target, new)]

    def half(entry):
        return entry["slot"].minutes * (1 - MAX_LATE_FRACTION)

    found = []
    a_end = second["start"] - gap
    if first["slot"] and first["start"] < a_end < first["end"] and minutes_between(first["start"], a_end) + EPSILON >= half(first):
        reason = (f"That leaves the {need:g}-minute walk to {place(ctx, second)} for {second['label']} at {fmt(second['start'])}."
                  if need else f"That ends it before {second['label']} starts at {fmt(second['start'])}.")
        found.append(("leave_earlier", *edited(first, end=a_end),
                      f"Leave {first['label']} at {fmt(a_end)} instead of {fmt(first['end'])}. {reason}"))
    b_start = first["end"] + gap
    if second["slot"] and second["start"] < b_start < second["end"] and minutes_between(b_start, second["end"]) + EPSILON >= half(second):
        reason = f"after the {need:g}-minute walk from {place(ctx, first)}" if need else f"after {first['label']} ends"
        found.append(("arrive_later", *edited(second, start=b_start),
                      f"Arrive at {second['label']} at {fmt(b_start)} instead of {fmt(second['start'])}, {reason}."))
    if first["slot"] and second["slot"]:
        latest = second["end"] - timedelta(minutes=half(second)) - gap
        cut = min(first["end"], latest)
        resume = max(second["start"], cut + gap)
        if (cut < first["end"] and resume > second["start"]
                and minutes_between(first["start"], cut) + EPSILON >= half(first)):
            new_first, new_second = {**first, "end": cut}, {**second, "start": resume}
            both = [new_first if e is first else new_second if e is second else e for e in entries]
            found.append(("shorten_both", both, [(first, new_first), (second, new_second)],
                          f"Leave {first['label']} at {fmt(cut)} and arrive at {second['label']} at {fmt(resume)}"
                          + (f", with {need:g} minutes to walk between them." if need else ".")))

    in_plan = {e["slot"].id for e in entries if e["slot"]}
    for dropped in (first, second):
        if dropped["slot"] is None:
            continue
        kept = second if dropped is first else first
        for slot in ctx.slots:
            if slot.id in in_plan or slot.id in member.hard_blocked:
                continue
            same_artist = slot.artist_id == dropped["slot"].artist_id
            overlapping = slot.start < dropped["end"] and dropped["start"] < slot.end
            if not same_artist and (not overlapping or member.priority.get(slot.id) == "skip"):
                continue
            swap = {**dropped, "id": None, "slot": slot, "start": slot.start, "end": slot.end,
                    "stage": slot.stage_id, "label": slot.artist_name}
            plan = [swap if e is dropped else e for e in entries]
            when = f"{slot.stage_name}, {fmt(slot.start)}-{fmt(slot.end)}"
            if same_artist:
                found.append(("other_set_same_artist", plan, [(dropped, swap)],
                              f"See {slot.artist_name} at {when} instead, and keep {kept['label']}."))
            else:
                rating = (member.priority.get(slot.id) or "unrated").replace("_", " ")
                found.append(("replacement", plan, [(dropped, swap)],
                              f"Keep {kept['label']} and swap {dropped['label']} for {slot.artist_name} ({when}, {rating})."))
    return found


def change_views(kind, touched):
    """`touched` pairs each original entry with its replacement in the candidate plan."""
    adjust = kind in ADJUSTMENTS
    return [ConflictChange(action="adjust" if adjust else "replace", performance_id=new["slot"].id,
                           replaced_performance_id=None if adjust else old["slot"].id,
                           artist_name=new["slot"].artist_name, stage_name=new["slot"].stage_name,
                           start_time=new["start"], end_time=new["end"],
                           previous_start_time=old["start"], previous_end_time=old["end"])
            for old, new in touched]


def recommend(ctx, member, entries, conflict, baseline_conflicts, baseline_problems, fmt):
    """Recommendations that resolve `conflict` without any new problem anywhere in the plan."""
    target = conflict_key(conflict)
    allowed = {key for key in baseline_conflicts if key != target}
    score = sum(points(member, e["slot"], e["start"], e["end"]) for e in entries if e["slot"])
    accepted = []
    for kind, plan, touched, message in candidates(ctx, member, entries, conflict, fmt):
        remaining = {conflict_key(c) for c in find_conflicts(ctx, plan)}
        if not remaining <= allowed or not problem_keys(ctx, member, plan) <= baseline_problems:
            continue
        changes = change_views(kind, touched)
        delta = sum(points(member, e["slot"], e["start"], e["end"]) for e in plan if e["slot"]) - score
        accepted.append(ConflictRecommendation(
            kind=kind, message=message, changes=changes, proposed_items=proposed(plan),
            preference_change=round(delta, 2), resolves_all_conflicts=not remaining,
        ))
    order = {"leave_earlier": 0, "arrive_later": 0, "shorten_both": 0, "other_set_same_artist": 1, "replacement": 2}
    accepted.sort(key=lambda r: (order[r.kind], -r.preference_change, r.message))
    limits = {0: 3, 1: 2, 2: 2}
    chosen, used = [], {0: 0, 1: 0, 2: 0}
    for recommendation in accepted:
        group = order[recommendation.kind]
        if used[group] < limits[group]:
            chosen.append(recommendation)
            used[group] += 1
    return chosen


def no_alternative_reason(ctx, conflict):
    first, second = conflict["first"], conflict["second"]
    names = " or ".join(e["label"] for e in (first, second) if e["slot"])
    return (f"No suitable alternative: no shorter attendance window that keeps at least half of each set, no other "
            f"set by {names}, and no other set playing at the same time fits the rest of your plan without "
            f"creating another conflict. You can skip one of them, or revise your planning inputs.")


def describe(ctx, conflict, fmt):
    first, second = conflict["first"], conflict["second"]

    def where(entry):
        return f"{entry['label']} at {place(ctx, entry)} ({fmt(entry['start'])}-{fmt(entry['end'])})"

    if conflict["type"] == "overlap":
        return f"{where(first)} and {where(second)} overlap for {round(conflict['overlap'])} min."
    short = ctx.walk_minutes - conflict["available"]
    text = (f"You leave {first['label']} at {place(ctx, first)} at {fmt(first['end'])}, and {second['label']} at "
            f"{place(ctx, second)} starts at {fmt(second['start'])}. That leaves {round(conflict['available'])} min to walk, "
            f"but the walk takes {ctx.walk_minutes:g} min ({round(short)} min short).")
    if conflict["gap"] - conflict["available"] > EPSILON:
        text += " Other plans take up part of that gap."
    return text


# ---------------------------------------------------------------- the endpoint

def plan_rows(db, group_id, user_id, request, ctx):
    """The plan to analyse: validated unsaved edits, else the saved personal plan."""
    from .scheduling import active_schedule, personal_items

    if request.items is not None:
        rows = []
        for item in request.items:
            if item.user_id is not None and str(item.user_id) != str(user_id):
                raise HTTPException(403, "You can only check your own plan")
            if item.end_time <= item.start_time:
                raise HTTPException(422, "Each plan item must end after it starts")
            if item.item_type == "performance":
                slot = ctx.by_id.get(str(item.performance_id)) if item.performance_id else None
                if slot is None:
                    raise HTTPException(422, "A plan item refers to a performance outside this group's lineup")
                if parse_time(item.start_time) < slot.start or parse_time(item.end_time) > slot.end:
                    raise HTTPException(422, f"Attendance at {slot.artist_name} must fall within the set")
            elif item.performance_id is not None:
                raise HTTPException(422, "Only performance items can reference a performance")
            rows.append(item.model_dump())
        return rows, "unsaved_edits"
    schedule = active_schedule(db, group_id)
    if schedule is None:
        return [], "selected_performances"
    return [item.model_dump() for item in personal_items(db, schedule["id"], user_id)], "saved_plan"


def explain_conflicts(db, group_id, user_id, request):
    """Conflicts in the caller's complete plan, each with recommendations validated against that plan."""
    if not isinstance(request, ConflictRequest):
        request = ConflictRequest(performance_ids=request)
    data = load_scheduling_data(db, group_id)
    walking = request.walking_minutes if request.walking_minutes is not None else DEFAULT_WALK_MINUTES
    ctx, member = member_context(data, user_id, walking)
    rows, source = plan_rows(db, group_id, user_id, request, ctx)
    focus = [str(p) for p in request.performance_ids]
    for performance_id in focus:
        slot = ctx.by_id.get(performance_id)
        if slot is None:
            raise HTTPException(422, "A selected performance is not in this group's lineup")
        if not any(str(row.get("performance_id")) == performance_id for row in rows):
            # A selected set that is not in the plan is checked as if attended in full.
            rows.append({"id": None, "item_type": "performance", "performance_id": performance_id,
                         "start_time": slot.start, "end_time": slot.end})
    entries = plan_entries(ctx, member, rows)
    fmt = time_format(ctx)
    conflicts = find_conflicts(ctx, entries)
    if focus:
        conflicts = [c for c in conflicts if any(e["slot"] and e["slot"].id in focus for e in (c["first"], c["second"]))]
    baseline_conflicts = {conflict_key(c) for c in find_conflicts(ctx, entries)}
    baseline_problems = problem_keys(ctx, member, entries)

    details, lines = [], []
    for conflict in conflicts:
        first, second = conflict["first"], conflict["second"]
        message = describe(ctx, conflict, fmt)
        recommendations = recommend(ctx, member, entries, conflict, baseline_conflicts, baseline_problems, fmt)
        reason = None if recommendations else no_alternative_reason(ctx, conflict)
        other = next((e["label"] for e in (first, second) if e["slot"] is None), None)
        details.append(ConflictDetail(
            type=conflict["type"],
            performance_ids=[e["slot"].id for e in (first, second) if e["slot"]],
            performances=[performance_view(e) for e in (first, second) if e["slot"]],
            other_label=other,
            overlap_minutes=round(conflict["overlap"], 1) if conflict["type"] == "overlap" else None,
            available_minutes=round(conflict["available"], 1) if conflict["type"] == "walking" else None,
            required_walk_minutes=ctx.walk_minutes if conflict["type"] == "walking" else None,
            shortfall_minutes=round(ctx.walk_minutes - conflict["available"], 1) if conflict["type"] == "walking" else None,
            message=message, recommendations=recommendations, no_alternative_reason=reason,
        ))
        lines.append(message)
        lines.append(f"Recommended: {recommendations[0].message}" if recommendations else reason)
    return ConflictExplanationResponse(
        explanation="\n".join(lines) if lines else NO_CONFLICTS, conflicts=details,
        schedule_source=source, walking_minutes=ctx.walk_minutes,
    )


# ---------------------------------------------------------------- what a generated option changes

def rows_for(items, user_id):
    """One member's share of a group plan: rows for everyone plus rows assigned to them."""
    rows = []
    for item in items:
        owner = item.get("user_id")
        if owner is not None and str(owner) != str(user_id):
            continue
        kind = item["item_type"]
        label = item.get("label") if kind != "performance" else None
        if kind != "performance":
            label = item.get("break_name") or label or kind
            if kind == "meetup" and not label.lower().startswith("meetup"):
                label = f"Meetup at {item.get('location') or item.get('break_location') or label}"
        rows.append({"kind": kind, "performance_id": str(item["performance_id"]) if item.get("performance_id") else None,
                     "start": parse_time(item["start_time"]), "end": parse_time(item["end_time"]), "label": label})
    return sorted(rows, key=lambda r: (r["start"], r["end"]))


def route_metrics(ctx, member, rows):
    sets = [r for r in rows if r["performance_id"] in ctx.by_id]
    score = sum(points(member, ctx.by_id[r["performance_id"]], r["start"], r["end"]) for r in sets)
    changes = sum(
        ctx.by_id[a["performance_id"]].stage_id != ctx.by_id[b["performance_id"]].stage_id
        and not overnight_gap(ctx, a["end"], b["start"])
        for a, b in zip(sets, sets[1:])
    )
    return round(score, 2), changes


def window(row, fmt):
    return {"start_time": iso(row["start"]), "end_time": iso(row["end"]), "text": f"{fmt(row['start'])}-{fmt(row['end'])}"}


def requirement_statements(ctx, member, constraints, preview, after, fmt, stage_changes, shared_ratio):
    names = {slot.artist_id: slot.artist_name for slot in ctx.slots}
    sets = {r["performance_id"]: r for r in after if r["performance_id"]}
    statements = []
    for constraint in constraints:
        owner = constraint.get("user_id")
        if owner is not None and str(owner) != member.user_id:
            continue
        kind, params = constraint.get("type"), constraint.get("parameters") or {}
        text = None
        if kind == "required_artist":
            seen = [ctx.by_id[p] for p in sets if p in ctx.by_id and ctx.by_id[p].artist_id == str(params.get("artist_id"))]
            if seen:
                row = sets[seen[0].id]
                text = f"Sees required artist {seen[0].artist_name} at {seen[0].stage_name}, {fmt(row['start'])}-{fmt(row['end'])}."
        elif kind == "excluded_artist":
            text = f"Avoids {names.get(str(params.get('artist_id')), 'the excluded artist')}, as requested."
        elif kind == "break":
            label = params.get("label") or "break"
            placed = next((r for r in after if r["kind"] == "break" and r["label"] == label), None)
            if placed:
                text = (f"Takes the {float(params['duration_minutes']):g}-minute {label} break {fmt(placed['start'])}-{fmt(placed['end'])} "
                        f"(requested between {fmt(parse_time(params['start']))} and {fmt(parse_time(params['end']))}).")
        elif kind == "time_window":
            start = fmt(parse_time(params["start"])) if params.get("start") else "the start of the day"
            end = fmt(parse_time(params["end"])) if params.get("end") else "the end of the day"
            text = f"Stays between {start} and {end}."
        elif kind == "max_walking_time":
            text = (f"No walk is longer than {float(params['max_minutes']):g} min." if params.get("max_minutes") is not None
                    else f"Walks as little as possible: {stage_changes} stage change{'s' if stage_changes != 1 else ''}.")
        elif kind == "meetup":
            text = f"Keeps the meetup at {params.get('location')} at {fmt(parse_time(params['time']))}."
        elif kind == "preferred_stage":
            stage = ctx.stages.get(str(params.get("stage_id")), "the preferred stage")
            on_stage = sum(1 for p in sets if p in ctx.by_id and ctx.by_id[p].stage_id == str(params.get("stage_id")))
            text = f"{on_stage} of {len(sets)} sets are at {stage} (preferred stage)."
        elif kind == "togetherness":
            text = f"{round(shared_ratio * 100)}% of the group's sets are shared with friends (stay-together request)."
        if text:
            statements.append({"type": kind, "text": text, "hard": kind not in ("preferred_stage", "togetherness"),
                               "preview_only": constraint in preview})
    return statements


def compare(ctx, member, before, after, fmt):
    """Deterministic differences between two plans for one member, with supported reasons only."""
    from datetime import timedelta

    walk = timedelta(minutes=ctx.walk_minutes)
    old_sets = {r["performance_id"]: r for r in before if r["performance_id"]}
    new_sets = {r["performance_id"]: r for r in after if r["performance_id"]}
    old_rest = [r for r in before if r["kind"] != "performance"]
    new_rest = [r for r in after if r["kind"] != "performance"]

    def describe_set(performance_id, row):
        slot = ctx.by_id.get(performance_id)
        name = slot.artist_name if slot else "A removed performance"
        stage = slot.stage_name if slot else ""
        return {"performance_id": performance_id, "artist_name": name, "stage_name": stage, **window(row, fmt)}

    rest_changes = {"added": [], "removed": [], "moved": []}
    matched = set()
    for row in new_rest:
        twin = next((i for i, old in enumerate(old_rest) if i not in matched and old["label"] == row["label"]
                     and old["kind"] == row["kind"]), None)
        if twin is None:
            rest_changes["added"].append({"kind": row["kind"], "label": row["label"], **window(row, fmt)})
            continue
        matched.add(twin)
        old = old_rest[twin]
        if (old["start"], old["end"]) != (row["start"], row["end"]):
            rest_changes["moved"].append({"kind": row["kind"], "label": row["label"], "before": window(old, fmt), "after": window(row, fmt)})
    rest_changes["removed"] = [{"kind": old["kind"], "label": old["label"], **window(old, fmt)}
                               for i, old in enumerate(old_rest) if i not in matched]
    new_breaks = [r for r in new_rest if not any(o["label"] == r["label"] and (o["start"], o["end"]) == (r["start"], r["end"]) for o in old_rest)]

    added = [p for p in new_sets if p not in old_sets]
    removed = [p for p in old_sets if p not in new_sets]
    replaced, used = [], set()
    for gone in list(removed):
        old = old_sets[gone]
        twin = next((p for p in added if p not in used and new_sets[p]["start"] < old["end"] and old["start"] < new_sets[p]["end"]), None)
        if twin is not None:
            used.add(twin)
            replaced.append({"removed": describe_set(gone, old), "added": describe_set(twin, new_sets[twin])})
    replaced_old = {r["removed"]["performance_id"] for r in replaced}
    removed_views = []
    for gone in removed:
        if gone in replaced_old:
            continue
        old, view = old_sets[gone], describe_set(gone, old_sets[gone])
        rest = next((r for r in new_breaks if r["start"] < old["end"] and old["start"] < r["end"]), None)
        slot = ctx.by_id.get(gone)
        if rest:
            view["reason"] = f"to make room for the {rest['label']} {fmt(rest['start'])}-{fmt(rest['end'])}"
        elif slot and slot.id in member.hard_blocked:
            view["reason"] = member.hard_blocked[slot.id]
        removed_views.append(view)
    added_views = []
    for new in added:
        if new in used:
            continue
        view = describe_set(new, new_sets[new])
        slot = ctx.by_id.get(new)
        if slot and slot.artist_id in member.required_artists:
            view["reason"] = "required"
        added_views.append(view)

    adjusted = []
    for performance_id in new_sets.keys() & old_sets.keys():
        old, new = old_sets[performance_id], new_sets[performance_id]
        if (old["start"], old["end"]) == (new["start"], new["end"]):
            continue
        view = {**describe_set(performance_id, new), "before": window(old, fmt), "after": window(new, fmt)}
        slot = ctx.by_id.get(performance_id)
        if new["end"] < old["end"]:
            rest = next((r for r in new_breaks if new["end"] <= r["start"] < old["end"]), None)
            following = next((r for r in after if r["start"] >= new["end"] and r is not new), None)
            if rest:
                view["reason"] = f"to fit the {rest['label']}"
            elif (following and following["performance_id"] in ctx.by_id and slot
                  and ctx.by_id[following["performance_id"]].stage_id != slot.stage_id
                  and following["start"] < old["end"] + walk):
                view["reason"] = (f"to leave time for the {ctx.walk_minutes:g}-minute walk to "
                                  f"{ctx.by_id[following['performance_id']].stage_name}")
        if new["start"] > old["start"] and slot:
            previous = next((r for r in reversed(after) if r["end"] <= new["start"] and r is not new), None)
            if (previous and previous["performance_id"] in ctx.by_id
                    and ctx.by_id[previous["performance_id"]].stage_id != slot.stage_id
                    and previous["end"] + walk >= new["start"] > old["start"]):
                view["reason"] = (f"after the {ctx.walk_minutes:g}-minute walk from "
                                  f"{ctx.by_id[previous['performance_id']].stage_name}")
        adjusted.append(view)
    adjusted.sort(key=lambda v: v["start_time"])
    return {"added": added_views, "removed": removed_views, "replaced": replaced, "adjusted": adjusted,
            "breaks_added": rest_changes["added"], "breaks_removed": rest_changes["removed"],
            "breaks_moved": rest_changes["moved"]}


def sentence(change, fmt):
    parts = []

    def with_reason(text, view):
        return f"{text} ({view['reason']})" if view.get("reason") and view["reason"] != "required" else text

    if change["added"]:
        parts.append("adds " + ", ".join(with_reason(f"{v['artist_name']} ({v['stage_name']}, {v['text']})", v) for v in change["added"]))
    if change["replaced"]:
        parts.append("replaces " + ", ".join(f"{r['removed']['artist_name']} with {r['added']['artist_name']} ({r['added']['stage_name']}, {r['added']['text']})"
                                             for r in change["replaced"]))
    if change["removed"]:
        parts.append("removes " + ", ".join(with_reason(f"{v['artist_name']} ({v['stage_name']}, {v['text']})", v) for v in change["removed"]))
    for view in change["adjusted"]:
        parts.append(with_reason(f"changes {view['artist_name']} from {view['before']['text']} to {view['after']['text']}", view))
    for rest in change["breaks_added"]:
        parts.append(f"adds the {rest['label']} {rest['text']}" if rest["kind"] == "break" else f"adds {rest['label']} {rest['text']}")
    for rest in change["breaks_moved"]:
        parts.append(f"moves the {rest['label']} from {rest['before']['text']} to {rest['after']['text']}")
    for rest in change["breaks_removed"]:
        parts.append(f"drops the {rest['label']} {rest['text']}")
    return "; ".join(parts)


def baseline_items(db, group_id, baseline_option_id=None):
    """The rows options are compared with: an earlier option, else the applied group plan."""
    from .scheduling import active_schedule, group_items

    if baseline_option_id is not None:
        row = db.execute("SELECT details_json FROM schedule_options WHERE id=? AND group_id=?",
                         (str(baseline_option_id), str(group_id))).fetchone()
        if row is None:
            raise HTTPException(404, "The option to compare with is not in this group")
        details = json.loads(row["details_json"])
        return "option", details.get("label") or "the earlier option", details.get("items") or []
    schedule = active_schedule(db, group_id)
    if schedule is None:
        return "none", None, None
    return "applied_plan", schedule["name"], [item.model_dump() for item in group_items(db, schedule["id"])]


def explain_changes(db, group_id, user_id, options, data=None, baseline_option_id=None):
    """Attach to each option, for every member, what changes compared with the baseline and which
    confirmed requirements it meets (`changes`), plus a plain summary for `user_id` (`explanation`)."""
    data = data if data is not None else load_scheduling_data(db, group_id)
    ctx = build_context(data)
    fmt = time_format(ctx)
    kind, name, before_items = baseline_items(db, group_id, baseline_option_id)
    for option in options:
        details = json.loads(option.details_json)
        preview = details.get("run_constraints") or []
        constraints = details.get("constraints_applied") or []
        shared_ratio = (details.get("metrics") or {}).get("shared_ratio", 0.0)
        changes = {}
        for member in ctx.members:
            after = rows_for(details.get("items") or [], member.user_id)
            score_after, stages_after = route_metrics(ctx, member, after)
            entry = next((m for m in details.get("members", []) if m["user_id"] == member.user_id), {})
            change = {"baseline": kind, "baseline_name": name, "score_after": score_after,
                      "stage_changes_after": stages_after, "tradeoffs": entry.get("tradeoffs", [])}
            if before_items is not None:
                before = rows_for(before_items, member.user_id)
                change["score_before"], change["stage_changes_before"] = route_metrics(ctx, member, before)
                change.update(compare(ctx, member, before, after, fmt))
            else:
                change.update({"added": [], "removed": [], "replaced": [], "adjusted": [],
                               "breaks_added": [], "breaks_removed": [], "breaks_moved": []})
            change["requirements"] = requirement_statements(ctx, member, constraints, preview, after, fmt, stages_after, shared_ratio)
            change["summary"] = summarize(change, after, ctx, fmt)
            changes[member.user_id] = change
        details["changes"] = changes
        mine = changes.get(str(user_id))
        text = details["summary"] + (" " + mine["summary"] if mine else "")
        adjustment = details.get("ai_adjustment")
        if adjustment:
            text = f"AI adjusted this plan: {' '.join(adjustment['reasons'])} {text}"
        details["explanation"] = text
        details["explained_for"] = str(user_id)
        option.details_json = json.dumps(details)
    return options


def summarize(change, after, ctx, fmt):
    met = " ".join(s["text"] for s in change["requirements"] if s["hard"])
    if change["baseline"] == "none":
        sets = [r for r in after if r["performance_id"] in ctx.by_id]
        text = f"No plan has been applied yet, so this is a first plan with {len(sets)} set{'s' if len(sets) != 1 else ''}."
    else:
        against = "the earlier option" if change["baseline"] == "option" else "the applied group plan"
        described = sentence(change, fmt)
        text = f"Compared with {against}, this plan {described}." if described else f"Compared with {against}, nothing changes."
    return f"{text} {met}".strip()
