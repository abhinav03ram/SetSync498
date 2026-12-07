"""Explain conflicts between chosen performances and recommend a way out, using only data from the database."""
from .scheduling_engine import festival_zone, load_scheduling_data, load_slots, minutes_between, suggest_replacements


def must_see_fans(db, group_id, artist_id):
    """Names of the group members who marked this artist as must-see."""
    rows = db.execute(
        "SELECT u.name FROM artist_preferences ap JOIN users u ON u.id=ap.user_id "
        "WHERE ap.group_id=? AND ap.artist_id=? AND ap.priority='must_see' ORDER BY u.name", (str(group_id), artist_id))
    return [row["name"] for row in rows]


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
            # Whichever set the group picks, fans of the other one miss a must-see.
            for kept, dropped in ((first, second), (second, first)):
                fans = must_see_fans(db, group_id, dropped.artist_id)
                if fans:
                    lines.append(f"Picking {kept.artist_name} skips {dropped.artist_name}, a must-see for {', '.join(fans)}.")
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
