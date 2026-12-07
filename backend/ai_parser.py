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
import re
from datetime import date, datetime, time
from typing import Literal
import httpx
from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError
from .schemas import ConstraintCreateRequest
from .ai_constraints import validate_constraint
from .scheduling_engine import festival_zone, load_scheduling_data, parse_time

TIMEOUT_SECONDS = 20
MAX_OUTPUT_TOKENS = 800

SYSTEM_PROMPT = """Extract festival scheduling requests from the user's text.
Reply with JSON only: {"drafts": [...]}. Each draft has "type", one of:
required_artist, excluded_artist (field "artist": name as written),
preferred_stage ("stage"), break ("label", "duration_minutes", "start", "end"),
time_window ("start" and/or "end"; "leave by 9 pm" is end "21:00"),
togetherness (no fields), max_walking_time (optional "max_minutes"),
meetup ("location", "time").
All times are 24-hour "HH:MM". Only include requests the user actually made.
If there are none, reply {"drafts": []}."""


class Draft(BaseModel):
    """One request as the LLM returns it: names and clock times, no ids or dates yet."""
    type: Literal["required_artist", "excluded_artist", "break", "time_window", "preferred_stage", "togetherness", "max_walking_time", "meetup"]
    artist: str | None = None
    stage: str | None = None
    label: str | None = None
    duration_minutes: int | None = None
    start: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    end: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    location: str | None = None
    max_minutes: int | None = None


class Reply(BaseModel):
    drafts: list[Draft]


def ask_llm(text):
    """Send the text to the chat API and return the drafts it found, as dicts. 502 if the call or the answer is unusable."""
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
        "max_completion_tokens": MAX_OUTPUT_TOKENS,
    }
    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        response = httpx.post(f"{base_url}/chat/completions", json=payload, headers=headers, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        # The answer is untrusted text: only drafts that match the Draft model get through.
        reply = Reply.model_validate_json(content)
    except httpx.HTTPError as error:
        raise HTTPException(502, f"AI provider request failed: {error}")
    except ValidationError:
        raise HTTPException(502, "AI answer did not match the expected format")
    return [draft.model_dump(exclude_none=True) for draft in reply.drafts]


def request_day(text, performances, zone):
    """The day clock times refer to: a YYYY-MM-DD in the text, else the lineup's only day with sets, else None."""
    match = re.search(r"\d{4}-\d{2}-\d{2}", text)
    if match:
        return date.fromisoformat(match.group())
    days = set()
    for performance in performances:
        start = parse_time(performance["start_time"])
        days.add(start.astimezone(zone).date())
    if len(days) == 1:
        return days.pop()
    return None


def load_lineup(db, group_id, text):
    """What ground() needs from the database: name-to-id tables, plus the day and zone the request is about."""
    data = load_scheduling_data(db, group_id)
    zone = festival_zone(data["timezone"])
    artists = {}
    stages = {}
    for performance in data["performances"]:
        artists[performance["artist_name"].lower()] = performance["artist_id"]
        stages[performance["stage_name"].lower()] = performance["stage_id"]
    day = request_day(text, data["performances"], zone)
    return {"artists": artists, "stages": stages, "day": day, "zone": zone}


def lookup(names, name, kind):
    """Find an id by name, ignoring case. 422 if the lineup has no such name."""
    found = names.get(name.strip().lower())
    if found is None:
        raise HTTPException(422, f"Unknown {kind} '{name}' at this festival")
    return found


def timestamp(lineup, clock):
    """Turn 'HH:MM' on the request's day, in the festival's zone, into an ISO timestamp. 422 if the day is unclear."""
    if lineup["day"] is None:
        raise HTTPException(422, "Ambiguous day: this festival has sets on several days. Add a date like 2026-11-13.")
    hour, minute = clock.split(":")
    moment = datetime.combine(lineup["day"], time(int(hour), int(minute)), tzinfo=lineup["zone"])
    return moment.isoformat()


def ground(draft, lineup):
    """Replace the names and clock times in a draft with lineup ids and timestamps."""
    kind = draft["type"]
    if kind in ("required_artist", "excluded_artist"):
        return {"artist_id": lookup(lineup["artists"], draft["artist"], "artist")}
    if kind == "preferred_stage":
        return {"stage_id": lookup(lineup["stages"], draft["stage"], "stage")}
    if kind == "break":
        return {"start": timestamp(lineup, draft["start"]), "end": timestamp(lineup, draft["end"]), "duration_minutes": draft["duration_minutes"], "label": draft.get("label")}
    if kind == "time_window":
        params = {}
        if "start" in draft:
            params["start"] = timestamp(lineup, draft["start"])
        if "end" in draft:
            params["end"] = timestamp(lineup, draft["end"])
        return params
    if kind == "meetup":
        return {"location": draft["location"], "time": timestamp(lineup, draft["time"])}
    if kind == "max_walking_time":
        return {"max_minutes": draft.get("max_minutes")}
    # togetherness takes no parameters.
    return {}


def parse_text(db, group_id, user_id, text):
    """Text to constraints owned by user_id, ready for POST /constraints. Nothing is saved here."""
    drafts = ask_llm(text)
    lineup = load_lineup(db, group_id, text)
    constraints = []
    for draft in drafts:
        try:
            params = ground(draft, lineup)
        except KeyError as missing:
            # The LLM left out a field this type needs, e.g. a break without a start.
            raise HTTPException(422, f"Incomplete {draft['type']} request: missing {missing}")
        parameters_json = validate_constraint(draft["type"], json.dumps(params))
        constraints.append(ConstraintCreateRequest(user_id=user_id, type=draft["type"], parameters_json=parameters_json))
    return constraints
