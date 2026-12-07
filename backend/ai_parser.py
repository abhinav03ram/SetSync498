"""Turn request text into constraints the user can confirm.

Two steps. The LLM pulls the requests out of the text as drafts that still use names
and clock times ("Nova", "21:00"). ground() then swaps in real ids and full timestamps
from the group's lineup, so ids and dates always come from the database, not the LLM.

Configured from the environment (never sent to iOS):
    AI_API_KEY    key for the chat API
    AI_BASE_URL   default https://api.openai.com/v1 (any OpenAI-compatible API works)
    AI_MODEL      default gpt-6-luna
"""
import json
import os
from datetime import datetime, time
import httpx
from fastapi import HTTPException
from .schemas import ConstraintCreateRequest
from .ai_constraints import validate_constraint
from .scheduling_engine import festival_zone, load_scheduling_data, parse_time

SYSTEM_PROMPT = """Extract festival scheduling requests from the user's text.
Reply with JSON only: {"drafts": [...]}. Each draft has "type", one of:
required_artist, excluded_artist (field "artist": name as written),
preferred_stage ("stage"), break ("label", "duration_minutes", "start", "end"),
time_window ("start" and/or "end"; "leave by 9 pm" is end "21:00"),
togetherness (no fields), max_walking_time (optional "max_minutes"),
meetup ("location", "time").
All times are 24-hour "HH:MM". Only include requests the user actually made.
If there are none, reply {"drafts": []}."""


def ask_llm(text):
    """Send the text to the chat API and return the drafts it found. 502 if the call fails or the answer is not that JSON."""
    api_key = os.getenv("AI_API_KEY")
    if not api_key:
        raise HTTPException(502, "AI_API_KEY is not set on the server")
    base_url = os.getenv("AI_BASE_URL", "https://api.openai.com/v1")
    payload = {
        "model": os.getenv("AI_MODEL", "gpt-6-luna"),
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": text}],
        "response_format": {"type": "json_object"},
        # Pulling fields out of one sentence needs no reasoning; "none" keeps it fast and cheap.
        "reasoning_effort": "none",
        "max_completion_tokens": 800,
    }
    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        response = httpx.post(f"{base_url}/chat/completions", json=payload, headers=headers, timeout=20)
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        return json.loads(content)["drafts"]
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise HTTPException(502, f"AI request failed: {error}")


def load_lineup(db, group_id):
    """What ground() needs from the database: name-to-id tables, and the day and zone clock times are read in."""
    data = load_scheduling_data(db, group_id)
    zone = festival_zone(data["timezone"])
    artists = {}
    stages = {}
    for performance in data["performances"]:
        artists[performance["artist_name"].lower()] = performance["artist_id"]
        stages[performance["stage_name"].lower()] = performance["stage_id"]
    # Clock times are read on the festival's first day with sets (performances come sorted by start).
    first_start = parse_time(data["performances"][0]["start_time"])
    day = first_start.astimezone(zone).date()
    return {"artists": artists, "stages": stages, "day": day, "zone": zone}


def lookup(names, name, kind):
    """Find an id by name, ignoring case. 422 if the lineup has no such name."""
    found = names.get(name.strip().lower())
    if found is None:
        raise HTTPException(422, f"Unknown {kind} '{name}' at this festival")
    return found


def timestamp(lineup, clock):
    """Turn 'HH:MM' into an ISO timestamp on the lineup's day, in the festival's zone."""
    hour, minute = clock.split(":")
    moment = datetime.combine(lineup["day"], time(int(hour), int(minute)), tzinfo=lineup["zone"])
    return moment.isoformat()


def ground(draft, lineup):
    """Build a constraint's parameters from a draft: names become ids, clock times become timestamps."""
    params = {}
    for key, value in draft.items():
        # "type" is not a parameter, and the LLM may write null for a field it has no value for.
        if key == "type" or value is None:
            continue
        if key == "artist":
            params["artist_id"] = lookup(lineup["artists"], value, "artist")
        elif key == "stage":
            params["stage_id"] = lookup(lineup["stages"], value, "stage")
        elif key in ("start", "end", "time"):
            params[key] = timestamp(lineup, value)
        else:
            params[key] = value
    return params


def parse_text(db, group_id, user_id, text):
    """Text to constraints owned by user_id, ready for POST /constraints. Nothing is saved here."""
    drafts = ask_llm(text)
    lineup = load_lineup(db, group_id)
    constraints = []
    for draft in drafts:
        params = ground(draft, lineup)
        validate_constraint(draft["type"], params)
        constraints.append(ConstraintCreateRequest(user_id=user_id, type=draft["type"], parameters_json=json.dumps(params)))
    return constraints
