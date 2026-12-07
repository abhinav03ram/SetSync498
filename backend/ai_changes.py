"""Explain what each generated schedule option changes for one member, compared with the schedule they have now."""
import json
from fastapi import HTTPException
from .scheduling_engine import festival_zone, load_scheduling_data, load_slots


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
    # A label reads like "Nova (Grove, 09:00-10:00)" in festival time.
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
