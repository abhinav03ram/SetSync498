"""Adapter between AI suggestions and Agent 4's scheduling engine.

Integration contract (Agent 4 exports this from backend/scheduling.py):

    def generate_options(data: dict) -> list[ScheduleOption]

`data` is what load_scheduling_input() returns, plus constraints typed in the request:
    group_id         str
    timezone         IANA zone of the festival, e.g. "America/Detroit"
    members          [user_id, ...]
    performances     [{id, artist_id, artist_name, stage_id, stage_name, start_time, end_time}]
    preferences      [{user_id, artist_id, priority}]        priority: must_see | interested | skip
    active_schedule  {id, name, items: [schedule_items rows]} or None
    constraints      [{user_id, type, parameters}]           parameters: parsed parameters_json dict

The engine only computes options; the AI endpoint stores them in schedule_options
so they can be applied with POST /schedule-options/{option_id}/apply.
"""
import json
from fastapi import HTTPException
from . import scheduling
from .lineup import visible


def get_scheduling_engine():
    """Return Agent 4's generate_options; 503 until it exists. Tests override this dependency."""
    engine = getattr(scheduling, "generate_options", None)
    if engine is None:
        raise HTTPException(503, "Scheduling engine is not available yet")
    return engine


def load_scheduling_input(db, group):
    """Read everything the engine needs for this group from the database."""
    group_id = group["id"]
    members = [row["user_id"] for row in db.execute("SELECT user_id FROM group_members WHERE group_id=?", (group_id,))]
    performances = [dict(row) for row in db.execute(
        "SELECT p.id, p.artist_id, a.name AS artist_name, p.stage_id, s.name AS stage_name, p.start_time, p.end_time "
        "FROM performances p JOIN artists a ON a.id=p.artist_id JOIN stages s ON s.id=p.stage_id "
        f"WHERE p.festival_id=? AND {visible('p')} ORDER BY p.start_time", (group["festival_id"], group_id))]
    preferences = [dict(row) for row in db.execute("SELECT user_id, artist_id, priority FROM artist_preferences WHERE group_id=?", (group_id,))]
    constraints = [
        {"user_id": row["user_id"], "type": row["type"], "parameters": json.loads(row["parameters_json"])}
        for row in db.execute("SELECT user_id, type, parameters_json FROM scheduling_constraints WHERE group_id=?", (group_id,))
    ]
    timezone = db.execute("SELECT timezone FROM festivals WHERE id=?", (group["festival_id"],)).fetchone()
    return {
        "group_id": group_id,
        "timezone": timezone["timezone"] if timezone else "UTC",
        "members": members,
        "performances": performances,
        "preferences": preferences,
        "active_schedule": load_active_schedule(db, group_id),
        "constraints": constraints,
    }


def load_active_schedule(db, group_id):
    """The group's active schedule with its items, or None."""
    schedule = db.execute("SELECT id, name FROM schedules WHERE group_id=? AND is_active=1", (group_id,)).fetchone()
    if schedule is None:
        return None
    items = [dict(row) for row in db.execute("SELECT * FROM schedule_items WHERE schedule_id=?", (schedule["id"],))]
    return {"id": schedule["id"], "name": schedule["name"], "items": items}
