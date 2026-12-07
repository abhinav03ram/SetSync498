"""Explain conflicts between chosen performances, using only data from the database."""
from itertools import combinations
from fastapi import HTTPException
from .scheduling_engine import clock, parse_time


def pick_performances(data, performance_ids):
    """The chosen performances from the group's lineup, sorted by start. 404 if one is not on the lineup."""
    by_id = {}
    for performance in data["performances"]:
        by_id[performance["id"]] = performance
    chosen = []
    for performance_id in performance_ids:
        performance = by_id.get(str(performance_id))
        if performance is None:
            raise HTTPException(404, f"Performance {performance_id} is not part of this group's festival")
        # Parse the times once so the checks below can compare and subtract them.
        performance["start"] = parse_time(performance["start_time"])
        performance["end"] = parse_time(performance["end_time"])
        chosen.append(performance)
    return sorted(chosen, key=lambda performance: performance["start"])


def label(performance, zone):
    """E.g. 'Nova (Grove, 09:00-10:00)', with clock times in the festival's zone."""
    start = clock(performance["start"], zone)
    end = clock(performance["end"], zone)
    return f"{performance['artist_name']} ({performance['stage_name']}, {start}-{end})"


def minutes(start, end):
    """Whole minutes from start to end; negative if end comes first."""
    return int((end - start).total_seconds() // 60)


def overlap_minutes(first, second):
    """Minutes two performances share; zero or negative means they do not overlap."""
    start = max(first["start"], second["start"])
    end = min(first["end"], second["end"])
    return minutes(start, end)


def must_see_fans(db, group_id, artist_id):
    """Names of the group members who marked this artist as must-see."""
    rows = db.execute(
        "SELECT u.name FROM artist_preferences ap JOIN users u ON u.id=ap.user_id "
        "WHERE ap.group_id=? AND ap.artist_id=? AND ap.priority='must_see' ORDER BY u.name", (str(group_id), artist_id))
    return [row["name"] for row in rows]


def explain_conflicts(db, group_id, performances, zone):
    """One sentence per problem: overlapping sets, the must-sees an overlap costs, and stage changes.

    `performances` comes from pick_performances. Clock times are shown in `zone`, the festival's timezone.
    """
    lines = []
    for first, second in combinations(performances, 2):
        shared = overlap_minutes(first, second)
        if shared <= 0:
            continue
        lines.append(f"{label(first, zone)} and {label(second, zone)} overlap by {shared} min.")
        # Whichever set the group picks, fans of the other one miss a must-see.
        for kept, dropped in ((first, second), (second, first)):
            fans = must_see_fans(db, group_id, dropped["artist_id"])
            if fans:
                lines.append(f"Picking {kept['artist_name']} skips {dropped['artist_name']}, a must-see for {', '.join(fans)}.")
    for first, second in zip(performances, performances[1:]):
        gap = minutes(first["end"], second["start"])
        if first["stage_id"] != second["stage_id"] and gap >= 0:
            lines.append(f"Going from {first['stage_name']} to {second['stage_name']} after {first['artist_name']} leaves {gap} min to walk.")
    if not lines:
        return "No conflicts found: these performances don't overlap and need no walk between stages."
    return "\n".join(lines)
