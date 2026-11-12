"""Explain conflicts between chosen performances, using only data from the database."""
import json
from datetime import datetime
from itertools import combinations


def clock(moment, zone):
    return moment.astimezone(zone).strftime("%H:%M")


def label(performance, zone):
    return f"{performance['artist']} ({performance['stage']}, {clock(performance['start'], zone)}-{clock(performance['end'], zone)})"


def overlap_minutes(a, b):
    """Minutes two time spans share; zero or negative means no overlap."""
    start = max(a["start"], b["start"])
    end = min(a["end"], b["end"])
    return int((end - start).total_seconds() // 60)


def must_see_fans(db, group_id, performance_id):
    """Names of group members who marked this performance's artist as must-see."""
    rows = db.execute(
        "SELECT u.name FROM artist_preferences ap JOIN users u ON u.id=ap.user_id JOIN performances p ON p.artist_id=ap.artist_id "
        "WHERE ap.group_id=? AND p.id=? AND ap.priority='must_see' ORDER BY u.name", (group_id, performance_id))
    return [row["name"] for row in rows]


def saved_breaks(db, group_id):
    """Break constraints saved for this group, with the member's name."""
    rows = db.execute("SELECT u.name, c.parameters_json FROM scheduling_constraints c LEFT JOIN users u ON u.id=c.user_id WHERE c.group_id=? AND c.type='break'", (group_id,))
    breaks = []
    for row in rows:
        params = json.loads(row["parameters_json"])
        breaks.append({
            "who": row["name"] or "The group",
            "label": params["label"] or "break",
            "minutes": params["duration_minutes"],
            "start": datetime.fromisoformat(params["start"]),
            "end": datetime.fromisoformat(params["end"]),
        })
    return breaks


def explain_conflicts(db, group_id, performances, zone):
    """One sentence per real problem: overlaps, missed must-sees, stage changes, breaks.

    Clock times in the sentences are shown in `zone`, the festival's timezone.
    """
    lines = []
    for a, b in combinations(performances, 2):
        minutes = overlap_minutes(a, b)
        if minutes <= 0:
            continue
        lines.append(f"{label(a, zone)} and {label(b, zone)} overlap by {minutes} min.")
        # Whichever set the group picks, fans of the other one miss a must-see.
        for kept, dropped in ((a, b), (b, a)):
            fans = must_see_fans(db, group_id, dropped["id"])
            if fans:
                lines.append(f"Picking {kept['artist']} skips {dropped['artist']}, a must-see for {', '.join(fans)}.")
    for a, b in zip(performances, performances[1:]):
        if a["stage"] != b["stage"] and overlap_minutes(a, b) <= 0:
            gap = int((b["start"] - a["end"]).total_seconds() // 60)
            lines.append(f"Going from {a['stage']} to {b['stage']} after {a['artist']} leaves {gap} min to walk.")
    for brk in saved_breaks(db, group_id):
        for performance in performances:
            if overlap_minutes(performance, brk) > 0:
                lines.append(f"{label(performance, zone)} falls in {brk['who']}'s {brk['label']} window ({clock(brk['start'], zone)}-{clock(brk['end'], zone)}, needs {brk['minutes']} min).")
    if not lines:
        return "No conflicts found: these performances don't overlap and don't affect any must-see or saved break."
    return "\n".join(lines)
