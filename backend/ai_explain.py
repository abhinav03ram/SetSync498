"""Explanations built from the group's data, without the LLM.

explain_conflicts: why chosen sets conflict, and a set to see instead (route POST /ai/explain-conflict).
explain_changes:   what a generated schedule option changes for a member (called from the generate route in scheduling.py).
"""
import json
from fastapi import HTTPException
from .scheduling_engine import festival_zone, load_scheduling_data, load_slots, minutes_between, suggest_replacements


# ---------------------------------------------------------------- conflicts between chosen sets

def recommend(data, user_id, kept, dropped, labels):
    """A sentence naming a set the user could see instead of `dropped` while keeping `kept`, or saying there is none."""
    # The engine lists the sets that play during `dropped` and fit next to `kept`, best-liked first.
    options = suggest_replacements(data, user_id, [kept.id, dropped.id], drop_performance_id=dropped.id)
    for option in options:
        # A set the user would reach late, or one they marked skip, does not resolve the conflict.
        if option["late_minutes"] == 0 and option["priority"] != "skip":
            label = labels[option["performance_id"]]
            return f"To keep {kept.artist_name}, you could swap {dropped.artist_name} for {label}."
    return f"If you keep {kept.artist_name}, no other set fits in place of {dropped.artist_name}."


def explain_conflicts(db, group_id, user_id, performance_ids):
    """For sets that follow each other: explain an overlap or a stage change, then recommend an alternative for each."""
    data = load_scheduling_data(db, group_id)
    zone = festival_zone(data["timezone"])
    # load_slots parses the times, sorts by start, and gives each set a label like "Nova (Grove, 09:00-10:00)".
    slots = load_slots(data["performances"], zone)
    labels = {}
    chosen = []
    for slot in slots:
        labels[slot.id] = slot.label()
        if slot.id in performance_ids:
            chosen.append(slot)
    lines = []
    for first, second in zip(chosen, chosen[1:]):
        if second.start < first.end:
            shared = round(minutes_between(second.start, min(first.end, second.end)))
            lines.append(f"{first.label()} and {second.label()} overlap by {shared} min.")
        elif first.stage_id != second.stage_id:
            gap = round(minutes_between(first.end, second.start))
            lines.append(f"Going from {first.stage_name} to {second.stage_name} after {first.artist_name} leaves {gap} min to walk.")
        else:
            continue
        # The user can keep either set, so recommend a replacement for the other one both ways.
        lines.append(recommend(data, user_id, first, second, labels))
        lines.append(recommend(data, user_id, second, first, labels))
    if not lines:
        return "No conflicts found: these performances don't overlap and need no walk between stages."
    return "\n".join(lines)


# ---------------------------------------------------------------- what a generated option changes

def current_set_ids(db, group_id, user_id):
    """Ids of the sets on the member's current schedule: the group's active schedule, shared sets plus their own."""
    rows = db.execute(
        "SELECT si.performance_id FROM schedule_items si JOIN schedules s ON s.id=si.schedule_id "
        "WHERE s.group_id=? AND s.is_active=1 AND si.item_type='performance' AND (si.user_id IS NULL OR si.user_id=?)",
        (str(group_id), user_id))
    return [row["performance_id"] for row in rows]


def member_plan(details, user_id):
    """The engine's entry for this member in one option: their sets, the must-sees they miss and its trade-off notes."""
    for member in details["members"]:
        if member["user_id"] == user_id:
            return member


def check_required_artists(details, plan, user_id):
    """422 with the engine's reasons if an artist this member required is missing from their plan."""
    for constraint in details["constraints_applied"]:
        if constraint["user_id"] == user_id and constraint["type"] == "required_artist":
            if constraint["parameters"]["artist_id"] in plan["missed_must_see_artist_ids"]:
                reasons = "; ".join(plan["tradeoffs"])
                raise HTTPException(422, f"Your request cannot be met: {reasons}.")


def explain_changes(db, group_id, user_id, options):
    """Give each option an `explanation`: the engine's summary, then the sets this member gains and loses."""
    data = load_scheduling_data(db, group_id)
    zone = festival_zone(data["timezone"])
    labels = {}
    for slot in load_slots(data["performances"], zone):
        labels[slot.id] = slot.label()
    current = current_set_ids(db, group_id, user_id)
    for option in options:
        details = json.loads(option.details_json)
        plan = member_plan(details, user_id)
        # An option that leaves out an artist the member asked for is not shown; the request fails with the reason.
        check_required_artists(details, plan, user_id)
        added = [labels[set_id] for set_id in plan["performance_ids"] if set_id not in current]
        dropped = [labels[set_id] for set_id in current if set_id not in plan["performance_ids"]]
        added_text = ", ".join(added) or "nothing"
        dropped_text = ", ".join(dropped) or "nothing"
        # The app shows `explanation` under "Why this plan?"; without it, it shows the engine's summary.
        details["explanation"] = f"{details['summary']} Compared with your current schedule, this plan adds {added_text} and drops {dropped_text}."
        option.details_json = json.dumps(details)
    return options
