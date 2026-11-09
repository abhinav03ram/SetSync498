"""Turn request text into constraint parameters.

Two stages: a parser finds requests in the text and returns drafts that still use
names and clock times ("Nova", "21:00"); ground() then swaps in real ids and full
timestamps from the group's festival. Step 5 adds an LLM parser that returns the
same drafts, so ground() stays the same.
"""
import json
import os
import re
from datetime import date, datetime, time
from zoneinfo import ZoneInfo
from .schemas import ConstraintCreateRequest
from .ai_constraints import ConstraintError, validate_constraint

# Stored times are UTC; clock times people type are read in the festival's zone.
FESTIVAL_TZ = ZoneInfo(os.getenv("SETSYNC_FESTIVAL_TIMEZONE", "UTC"))

DEMO_NOTE = "[Demo parser: keyword matching, not AI]"

NAME = r"([a-z0-9][a-z0-9' ]*?)"
NAME_END = r"(?=\s*(?:,|;|\.|\band\b|$))"
CLOCK = r"(\d{1,2}(?::\d{2})?)\s*(am|pm)"
BREAK = r"(\d+)[- ]?min(?:ute)?s? (\w+) between (\d{1,2}(?::\d{2})?)\s*(am|pm)? and " + CLOCK


def to_24h(clock, half):
    """Convert '6' or '6:30' plus am/pm to 'HH:MM'."""
    hour, _, minute = clock.partition(":")
    hour = int(hour) % 12
    if half.lower() == "pm":
        hour += 12
    return f"{hour:02d}:{minute or '00'}"


def demo_parse(text):
    """Find the supported phrases in text; return one draft per request found."""
    drafts = []
    for match in re.finditer(r"must see " + NAME + NAME_END, text, re.I):
        drafts.append({"type": "required_artist", "artist": match.group(1)})
    for match in re.finditer(r"(?:avoid|skip) " + NAME + NAME_END, text, re.I):
        drafts.append({"type": "excluded_artist", "artist": match.group(1)})
    for match in re.finditer(BREAK, text, re.I):
        minutes, label, start, start_half, end, end_half = match.groups()
        start_half = start_half or end_half
        drafts.append({"type": "break", "label": label, "duration_minutes": int(minutes), "start": to_24h(start, start_half), "end": to_24h(end, end_half)})
    for match in re.finditer(r"leave by " + CLOCK, text, re.I):
        drafts.append({"type": "time_window", "end": to_24h(*match.groups())})
    for match in re.finditer(r"prefer (?:the )?" + NAME + r" stage", text, re.I):
        drafts.append({"type": "preferred_stage", "stage": match.group(1)})
    for match in re.finditer(r"meet (?:up )?at (?:the )?" + NAME + r" at " + CLOCK, text, re.I):
        location, clock, half = match.groups()
        drafts.append({"type": "meetup", "location": location, "time": to_24h(clock, half)})
    if re.search(r"stay together", text, re.I):
        drafts.append({"type": "togetherness"})
    if re.search(r"(?:reduce|less|minimi[sz]e) walking", text, re.I):
        drafts.append({"type": "max_walking_time"})
    return drafts


def request_day(db, festival, text):
    """The day clock times refer to: a YYYY-MM-DD in the text, else the festival's only day with sets."""
    match = re.search(r"\d{4}-\d{2}-\d{2}", text)
    if match:
        return date.fromisoformat(match.group())
    rows = db.execute("SELECT start_time FROM performances WHERE festival_id=?", (festival["id"],)).fetchall()
    days = {datetime.fromisoformat(row["start_time"]).astimezone(FESTIVAL_TZ).date() for row in rows}
    if len(days) == 1:
        return days.pop()
    return None


def festival_context(db, festival, text):
    """Artist and stage names of this festival, plus the day the request is about."""
    artist_rows = db.execute("SELECT DISTINCT a.id, a.name FROM artists a JOIN performances p ON p.artist_id=a.id WHERE p.festival_id=?", (festival["id"],))
    stage_rows = db.execute("SELECT id, name FROM stages WHERE festival_id=?", (festival["id"],))
    return {
        "artists": {row["name"].lower(): row["id"] for row in artist_rows},
        "stages": {row["name"].lower(): row["id"] for row in stage_rows},
        "day": request_day(db, festival, text),
    }


def lookup(names, name, kind):
    """Find an id by name, ignoring case."""
    found = names.get(name.strip().lower())
    if found is None:
        raise ConstraintError(f"Unknown {kind} '{name}' at this festival")
    return found


def at(context, clock):
    """Turn 'HH:MM' on the request's day into a timezone-aware ISO timestamp."""
    if context["day"] is None:
        raise ConstraintError("Ambiguous day: this festival has sets on several days. Add a date like 2026-11-13.")
    hour, minute = clock.split(":")
    moment = datetime.combine(context["day"], time(int(hour), int(minute)), tzinfo=FESTIVAL_TZ)
    return moment.isoformat()


def ground(draft, context):
    """Replace names and clock times in a draft with festival ids and timestamps."""
    kind = draft["type"]
    if kind in ("required_artist", "excluded_artist"):
        return {"artist_id": lookup(context["artists"], draft["artist"], "artist")}
    if kind == "preferred_stage":
        return {"stage_id": lookup(context["stages"], draft["stage"], "stage")}
    if kind == "break":
        return {"start": at(context, draft["start"]), "end": at(context, draft["end"]), "duration_minutes": draft["duration_minutes"], "label": draft.get("label")}
    if kind == "time_window":
        params = {}
        if "start" in draft:
            params["start"] = at(context, draft["start"])
        if "end" in draft:
            params["end"] = at(context, draft["end"])
        return params
    if kind == "meetup":
        return {"location": draft["location"], "time": at(context, draft["time"])}
    if kind == "max_walking_time":
        return {"max_minutes": draft.get("max_minutes")}
    return {}


def build_constraints(db, festival, user_id, text, drafts):
    """Ground every draft and validate it the same way POST /constraints does."""
    context = festival_context(db, festival, text)
    constraints = []
    for draft in drafts:
        try:
            params = ground(draft, context)
        except KeyError as missing:
            raise ConstraintError(f"Incomplete {draft['type']} request: missing {missing}")
        parameters_json = validate_constraint(db, festival, draft["type"], json.dumps(params))
        constraints.append(ConstraintCreateRequest(user_id=user_id, type=draft["type"], parameters_json=parameters_json))
    return constraints


def describe(draft):
    """Short human-readable form of a draft, e.g. 'required_artist (Nova)'."""
    details = [str(value) for key, value in draft.items() if key != "type"]
    if not details:
        return draft["type"]
    return f"{draft['type']} ({', '.join(details)})"
