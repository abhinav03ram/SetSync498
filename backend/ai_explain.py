"""Explanations built from the group's data, without the LLM.

explain_conflicts: why chosen sets conflict, and a set to see instead (route POST /ai/explain-conflict).
check_request:     the options that meet every request, or why none does (called from refine in ai.py).
"""
import json
from fastapi import HTTPException
from .scheduling_engine import festival_zone, load_scheduling_data, load_slots, minutes_between, suggest_replacements


# ---------------------------------------------------------------- conflicts between chosen sets

def recommend(data, user_id, chosen_ids, kept, dropped, labels):
    """A sentence naming a set the user could see instead of `dropped` while keeping `kept`, or saying there is none."""
    # The engine lists the sets that play during `dropped` and fit next to every other chosen set, best-liked first.
    options = suggest_replacements(data, user_id, chosen_ids, drop_performance_id=dropped.id)
    for option in options:
        # A set they marked skip does not resolve the conflict.
        if option["priority"] != "skip":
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
            lines.append(f"{first.label()} and {second.label()} are {gap} min apart on different stages, and the walk takes {walking_minutes} min.")
        else:
            continue
        # The user can keep either set, so recommend a replacement for the other one both ways.
        lines.append(recommend(data, user_id, performance_ids, first, second, labels))
        lines.append(recommend(data, user_id, performance_ids, second, first, labels))
    if not lines:
        return "No conflicts found: these performances don't overlap and leave enough time to walk between stages."
    return "\n".join(lines)


# ---------------------------------------------------------------- a request the plan cannot meet

def unmet_requests(option):
    """The reasons one option does not meet a request: a required artist left out, a break with no room, a constraint the engine could not apply."""
    details = json.loads(option.details_json)
    unmet = []
    for member in details["members"]:
        required = set()
        excluded = set()
        for constraint in details["constraints_applied"]:
            # A member's constraints are their own and the whole group's, which have no owner.
            if constraint["user_id"] in (None, member["user_id"]):
                if constraint["type"] == "required_artist":
                    required.add(constraint["parameters"]["artist_id"])
                if constraint["type"] == "excluded_artist":
                    excluded.add(constraint["parameters"]["artist_id"])
        missed = required & set(member["missed_must_see_artist_ids"])
        # The engine's own sentences: a break it found no room for, and the must-sees a member misses.
        for text in member["tradeoffs"]:
            if text.startswith("No room for") or (missed and text.startswith("Misses must-see")):
                unmet.append(text)
        # The engine never plans an excluded artist, and does not list one as missed.
        if required & excluded:
            unmet.append("an artist is both required and excluded")
    for note in details["feasibility"]["notes"]:
        if "invalid parameters" in note:
            unmet.append(note)
    return unmet


def check_request(options):
    """The options that meet every request. 422 with the first option's reasons if none does."""
    kept = []
    reasons = []
    for option in options:
        unmet = unmet_requests(option)
        if not unmet:
            kept.append(option)
        elif not reasons:
            reasons = unmet
    if reasons and not kept:
        text = "; ".join(reasons)
        raise HTTPException(422, f"Your request cannot be met: {text}.")
    return kept
