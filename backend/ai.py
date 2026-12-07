"""AI module: the routes, the constraint types, and turning request text into constraints with the LLM.

Read top to bottom: the six routes, the constraint check, then parsing.
The explanations (conflicts, what an option changes) use no LLM and live in ai_explain.py.

The LLM is configured from the environment: AI_API_KEY, AI_BASE_URL (default OpenAI), AI_MODEL (default gpt-6-luna).
"""
import json
import os
from datetime import datetime, time
from uuid import UUID, uuid4
import httpx
from fastapi import APIRouter, Depends, HTTPException
from .models import SchedulingConstraint
from .schemas import APIError, ConflictRequest, ConstraintCreateRequest, ExplanationResponse, NaturalLanguageRequest, ParsedConstraintResponse, ScheduleGenerationResponse
from .dependencies import get_db, require_member
from .scheduling_engine import festival_zone, generate_schedule_options, load_scheduling_data, parse_time, store_options
from .ai_explain import explain_conflicts

router = APIRouter(prefix="/api/v1", tags=["ai"], responses={501: {"model": APIError}})


# ---------------------------------------------------------------- routes

@router.post("/groups/{group_id}/ai/parse-request", response_model=ParsedConstraintResponse)
def parse_request(group_id: UUID, body: NaturalLanguageRequest, user=Depends(require_member), db=Depends(get_db)):
    # Parsing only returns constraints for the user to confirm; they are saved through POST /constraints.
    constraints = parse_text(db, group_id, user["id"], body.text)
    if not constraints:
        raise HTTPException(422, "No supported request found. Try e.g. 'must see Nova', 'avoid Kestrel', 'leave by 9 pm'.")
    types = ", ".join(constraint.type for constraint in constraints)
    return ParsedConstraintResponse(constraints=constraints, explanation=f"Understood: {types}. Check each one before saving.")


@router.post("/groups/{group_id}/constraints", response_model=SchedulingConstraint)
def create_constraint(group_id: UUID, body: ConstraintCreateRequest, user=Depends(require_member), db=Depends(get_db)):
    params = json.loads(body.parameters_json)
    validate_constraint(body.type, params)
    constraint = SchedulingConstraint(id=uuid4(), group_id=group_id, user_id=body.user_id, type=body.type, parameters_json=body.parameters_json)
    row = constraint.model_dump(mode="json")
    db.execute("INSERT INTO scheduling_constraints VALUES (:id, :group_id, :user_id, :type, :parameters_json)", row)
    return constraint


@router.get("/groups/{group_id}/constraints", response_model=list[SchedulingConstraint])
def list_constraints(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    rows = db.execute("SELECT * FROM scheduling_constraints WHERE group_id=? ORDER BY rowid", (str(group_id),)).fetchall()
    return [SchedulingConstraint(**dict(row)) for row in rows]


@router.delete("/groups/{group_id}/constraints/{constraint_id}", response_model=None)
def delete_constraint(group_id: UUID, constraint_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    db.execute("DELETE FROM scheduling_constraints WHERE id=? AND group_id=?", (str(constraint_id), str(group_id)))
    return None


@router.post("/groups/{group_id}/ai/suggest-schedules", response_model=ScheduleGenerationResponse)
def suggest_schedules(group_id: UUID, body: NaturalLanguageRequest, user=Depends(require_member), db=Depends(get_db)):
    typed_constraints = parse_text(db, group_id, user["id"], body.text)
    # The engine adds the typed constraints to the saved ones for this run; the typed ones are not saved.
    options = generate_schedule_options(group_id, typed_constraints, db)
    # Store the options so one can be applied with POST /schedule-options/{option_id}/apply.
    store_options(db, options)
    return ScheduleGenerationResponse(options=options)


@router.post("/groups/{group_id}/ai/explain-conflict", response_model=ExplanationResponse)
def explain_conflict(group_id: UUID, body: ConflictRequest, user=Depends(require_member), db=Depends(get_db)):
    performance_ids = [str(performance_id) for performance_id in body.performance_ids]
    explanation = explain_conflicts(db, group_id, user["id"], performance_ids)
    return ExplanationResponse(explanation=explanation)


# ---------------------------------------------------------------- constraint types

# Each constraint type and the parameter keys it needs.
REQUIRED_KEYS = {
    "required_artist": ["artist_id"],
    "excluded_artist": ["artist_id"],
    "preferred_stage": ["stage_id"],
    "break": ["start", "end", "duration_minutes"],
    "time_window": [],
    "togetherness": [],
    "max_walking_time": [],
    "meetup": ["location", "time"],
}


def validate_constraint(constraint_type, params):
    """422 unless the type is known and `params` (a dict) has every key that type needs."""
    required = REQUIRED_KEYS.get(constraint_type)
    if required is None:
        raise HTTPException(422, f"Unknown constraint type '{constraint_type}'")
    for key in required:
        if key not in params:
            raise HTTPException(422, f"A {constraint_type} constraint needs '{key}'")


# ---------------------------------------------------------------- request text -> constraints

# Two steps. The LLM pulls the requests out of the text as drafts that still use names and clock times
# ("Nova", "21:00"). ground() then swaps in ids and timestamps from the group's lineup, so ids and dates
# always come from the database, never from the LLM.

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
