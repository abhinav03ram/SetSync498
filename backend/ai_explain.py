"""Explanations built from the group's data, without the LLM.

explain_conflicts: why chosen sets conflict, and a set to see instead (route POST /ai/explain-conflict).
check_request:     why a request cannot be met, raised instead of returning options (called from refine in ai.py).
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


def explain_conflicts(db, group_id, user_id, performance_ids, walking_minutes):
    """For sets that follow each other: explain an overlap or a walk that is too short, then recommend an alternative for each."""
    data = load_scheduling_data(db, group_id)
    # The engine reads the walk between two stages from here when it looks for replacements.
    data["walking_minutes"] = walking_minutes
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
        gap = round(minutes_between(first.end, second.start))
        if second.start < first.end:
            shared = round(minutes_between(second.start, min(first.end, second.end)))
            lines.append(f"{first.label()} and {second.label()} overlap by {shared} min.")
        elif first.stage_id != second.stage_id and gap < walking_minutes:
            lines.append(f"Going from {first.stage_name} to {second.stage_name} after {first.artist_name} leaves {gap} min to walk.")
        else:
            continue
        # The user can keep either set, so recommend a replacement for the other one both ways.
        lines.append(recommend(data, user_id, first, second, labels))
        lines.append(recommend(data, user_id, second, first, labels))
    if not lines:
        return "No conflicts found: these performances don't overlap and leave enough time to walk between stages."
    return "\n".join(lines)


# ---------------------------------------------------------------- a request the plan cannot meet

def member_plan(details, user_id):
    """The engine's entry for this member in one option: the must-sees they miss and its trade-off notes."""
    for member in details["members"]:
        if member["user_id"] == user_id:
            return member


def check_request(options, user_id):
    """422 with the engine's reasons if an option leaves out an artist this member required, has no room for a break, or was built without a constraint."""
    for option in options:
        details = json.loads(option.details_json)
        plan = member_plan(details, user_id)
        for constraint in details["constraints_applied"]:
            if constraint["user_id"] == user_id and constraint["type"] == "required_artist":
                if constraint["parameters"]["artist_id"] in plan["missed_must_see_artist_ids"]:
                    reasons = "; ".join(plan["tradeoffs"])
                    raise HTTPException(422, f"Your request cannot be met: {reasons}.")
        # The engine lists a break it found no room for among a member's tradeoffs, and notes a constraint it could not apply.
        unmet = []
        for member in details["members"]:
            for text in member["tradeoffs"]:
                if text.startswith("No room for"):
                    unmet.append(text)
        for note in details["feasibility"]["notes"]:
            if "invalid parameters" in note:
                unmet.append(note)
        if unmet:
            reasons = "; ".join(unmet)
            raise HTTPException(422, f"Your request cannot be met: {reasons}.")
