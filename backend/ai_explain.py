"""Explain conflicts between chosen performances, using only data from the database."""
from .scheduling_engine import festival_zone, load_scheduling_data, load_slots, minutes_between


def must_see_fans(db, group_id, artist_id):
    """Names of the group members who marked this artist as must-see."""
    rows = db.execute(
        "SELECT u.name FROM artist_preferences ap JOIN users u ON u.id=ap.user_id "
        "WHERE ap.group_id=? AND ap.artist_id=? AND ap.priority='must_see' ORDER BY u.name", (str(group_id), artist_id))
    return [row["name"] for row in rows]


def explain_conflicts(db, group_id, performance_ids):
    """One sentence per problem between sets that follow each other: an overlap and the must-sees it costs, or a stage change."""
    data = load_scheduling_data(db, group_id)
    zone = festival_zone(data["timezone"])
    chosen = []
    for performance in data["performances"]:
        if performance["id"] in performance_ids:
            chosen.append(performance)
    # load_slots parses the times, sorts by start, and gives each set a label like "Nova (Grove, 09:00-10:00)".
    slots = load_slots(chosen, zone)
    lines = []
    for first, second in zip(slots, slots[1:]):
        if second.start < first.end:
            shared = round(minutes_between(second.start, min(first.end, second.end)))
            lines.append(f"{first.label()} and {second.label()} overlap by {shared} min.")
            # Whichever set the group picks, fans of the other one miss a must-see.
            for kept, dropped in ((first, second), (second, first)):
                fans = must_see_fans(db, group_id, dropped.artist_id)
                if fans:
                    lines.append(f"Picking {kept.artist_name} skips {dropped.artist_name}, a must-see for {', '.join(fans)}.")
        elif first.stage_id != second.stage_id:
            gap = round(minutes_between(first.end, second.start))
            lines.append(f"Going from {first.stage_name} to {second.stage_name} after {first.artist_name} leaves {gap} min to walk.")
    if not lines:
        return "No conflicts found: these performances don't overlap and need no walk between stages."
    return "\n".join(lines)
