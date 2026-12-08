"""AI module: the routes, the constraint types, and the two LLM roles.

Read top to bottom: the six routes, the constraint check, the parser (request text -> constraints),
then the coordinator (it proposes a constraint and the engine builds the options again).
The explanations (conflicts, what an option changes) use no LLM and live in ai_explain.py.

The LLM is configured from the environment: AI_API_KEY, AI_BASE_URL (default OpenAI), AI_MODEL (default gpt-6-luna).
"""
import json
import os
from datetime import datetime, time, timedelta
from uuid import UUID, uuid4
import httpx
from fastapi import APIRouter, Depends, HTTPException
from .models import SchedulingConstraint
from .schemas import (
    APIError, ConflictExplanationResponse, ConflictRequest, ConstraintCreateRequest, NaturalLanguageRequest,
    ParsedConstraintResponse, ScheduleGenerationResponse, ScheduleSuggestionRequest,
)
from .dependencies import get_db, require_member
from .scheduling_engine import festival_zone, generate_options_result, load_scheduling_data, normalize_constraint, parse_time
from .scheduling import is_group_creator, publish_generation, read_generation_inputs, scheduling_input_digest
from .ai_explain import explain_changes, explain_conflicts

router = APIRouter(prefix="/api/v1", tags=["ai"], responses={501: {"model": APIError}})


# ---------------------------------------------------------------- routes

@router.post("/groups/{group_id}/ai/parse-request", response_model=ParsedConstraintResponse)
def parse_request(group_id: UUID, body: NaturalLanguageRequest, user=Depends(require_member), db=Depends(get_db)):
    # Parsing only returns constraints for the user to confirm; they are saved through POST /constraints.
    constraints = parse_text(db, group_id, user["id"], body.text)
    if not constraints:
        raise HTTPException(422, "No supported request found. Try e.g. 'must see Nova', 'avoid Kestrel', 'leave by 9 pm'.")
    revised = mark_revisions(db, group_id, constraints)
    types = ", ".join(constraint.type for constraint in constraints)
    note = f" Saving will replace your earlier {', '.join(revised)}." if revised else ""
    return ParsedConstraintResponse(constraints=constraints, explanation=f"Understood: {types}.{note} Check each one before saving.")


@router.post("/groups/{group_id}/constraints", response_model=SchedulingConstraint)
def create_constraint(group_id: UUID, body: ConstraintCreateRequest, user=Depends(require_member), db=Depends(get_db)):
    try:
        params = json.loads(body.parameters_json)
    except ValueError as error:
        raise HTTPException(422, "Constraint parameters must be valid JSON") from error
    if not isinstance(params, dict):
        raise HTTPException(422, "Constraint parameters must be a JSON object")
    validate_constraint(body.type, params)
    if body.user_id is not None and db.execute(
        "SELECT 1 FROM group_members WHERE group_id=? AND user_id=?", (str(group_id), str(body.user_id)),
    ).fetchone() is None:
        raise HTTPException(422, "Constraint member is not in this group")
    owner = str(body.user_id) if body.user_id is not None else None
    require_scope(db, group_id, user["id"], owner)
    db.execute("BEGIN IMMEDIATE")
    if body.replaces_id is not None:
        replaced = db.execute("SELECT * FROM scheduling_constraints WHERE id=? AND group_id=?",
                              (str(body.replaces_id), str(group_id))).fetchone()
        if replaced is None:
            raise HTTPException(404, "The input to replace was not found in this group")
        require_scope(db, group_id, user["id"], replaced["user_id"])
        if replaced["user_id"] != owner:
            raise HTTPException(422, "A revision must apply to the same member as the input it replaces")
        db.execute("DELETE FROM scheduling_constraints WHERE id=?", (replaced["id"],))
    # Confirming the same input again (for example in a repeated refinement) keeps a single copy.
    for row in db.execute("SELECT * FROM scheduling_constraints WHERE group_id=? AND type=? AND user_id IS ?",
                          (str(group_id), body.type, owner)):
        if json.loads(row["parameters_json"]) == params:
            return SchedulingConstraint(**dict(row))
    constraint = SchedulingConstraint(id=uuid4(), group_id=group_id, user_id=body.user_id, type=body.type, parameters_json=body.parameters_json)
    row = constraint.model_dump(mode="json")
    db.execute("INSERT INTO scheduling_constraints VALUES (:id, :group_id, :user_id, :type, :parameters_json)", row)
    return constraint


def require_scope(db, group_id, user_id, owner):
    """Members manage their own inputs; only the group creator manages whole-group inputs."""
    if owner is None and not is_group_creator(db, group_id, user_id):
        raise HTTPException(403, "Only the group organizer can change inputs for the whole group")
    if owner is not None and owner != str(user_id):
        raise HTTPException(403, "You can only change your own planning inputs")


# Inputs that a newer confirmed request of the same kind and scope revises rather than adds to.
def revision_target(constraint, row):
    if constraint.type != row["type"] or (str(constraint.user_id) if constraint.user_id else None) != row["user_id"]:
        return False
    if constraint.type == "break":
        label = lambda text: (json.loads(text).get("label") or "break").strip().casefold()
        return label(constraint.parameters_json) == label(row["parameters_json"])
    return constraint.type in ("time_window", "max_walking_time")


def mark_revisions(db, group_id, constraints):
    """Point each parsed input at the saved input it revises, for the user to confirm."""
    rows = db.execute("SELECT * FROM scheduling_constraints WHERE group_id=? ORDER BY rowid DESC", (str(group_id),)).fetchall()
    revised = []
    for constraint in constraints:
        match = next((row for row in rows if revision_target(constraint, row)), None)
        if match is not None:
            constraint.replaces_id = match["id"]
            label = json.loads(match["parameters_json"]).get("label")
            revised.append(f"{label} break" if constraint.type == "break" and label else constraint.type.replace("_", " "))
    return revised


@router.get("/groups/{group_id}/constraints", response_model=list[SchedulingConstraint])
def list_constraints(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    rows = db.execute("SELECT * FROM scheduling_constraints WHERE group_id=? ORDER BY rowid", (str(group_id),)).fetchall()
    return [SchedulingConstraint(**dict(row)) for row in rows]


@router.delete("/groups/{group_id}/constraints/{constraint_id}", response_model=None)
def delete_constraint(group_id: UUID, constraint_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    row = db.execute("SELECT user_id FROM scheduling_constraints WHERE id=? AND group_id=?",
                     (str(constraint_id), str(group_id))).fetchone()
    if row is not None:
        require_scope(db, group_id, user["id"], row["user_id"])
        db.execute("DELETE FROM scheduling_constraints WHERE id=? AND group_id=?", (str(constraint_id), str(group_id)))
    return None


@router.post("/groups/{group_id}/ai/suggest-schedules", response_model=ScheduleGenerationResponse)
def suggest_schedules(group_id: UUID, body: ScheduleSuggestionRequest, user=Depends(require_member), db=Depends(get_db)):
    typed_constraints = parse_text(db, group_id, user["id"], body.text)
    data = read_generation_inputs(db, group_id)
    digest = scheduling_input_digest(data)
    if body.walking_minutes is not None:
        data["walking_minutes"] = body.walking_minutes
    result = generate_suggestion(data, typed_constraints)
    try:
        result = negotiate(db, group_id, data, typed_constraints, result)
    except (HTTPException, LookupError, TypeError, ValueError):
        # Fallback: if the coordinator fails or its answer cannot be used, the first options go out unchanged.
        pass
    explain_changes(db, group_id, user["id"], result.options, data)
    return publish_generation(db, group_id, digest, result)


def generate_suggestion(data, constraints):
    """Add preview-only requirements without changing the group's saved inputs."""
    extra = [normalize_constraint(constraint) for constraint in constraints]
    result = generate_options_result({**data, "constraints": [*data["constraints"], *extra]})
    for option in result.options:
        if extra:
            details = json.loads(option.details_json)
            details["run_constraints"] = extra
            option.details_json = json.dumps(details)
    return result


@router.post("/groups/{group_id}/ai/explain-conflict", response_model=ConflictExplanationResponse)
def explain_conflict(group_id: UUID, body: ConflictRequest, user=Depends(require_member), db=Depends(get_db)):
    # Read-only: recommendations carry a proposed plan that the member reviews and saves separately.
    return explain_conflicts(db, group_id, user["id"], body)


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

PARSER_PROMPT = """Extract festival scheduling requests from the user's text.
Reply with JSON only: {"drafts": [...]}. Each draft has "type", one of:
required_artist, excluded_artist (field "artist"), preferred_stage ("stage"),
break ("label", "duration_minutes", "start", "end"),
time_window ("start" and/or "end"; "leave by 9 pm" is end "21:00"),
togetherness (no fields), max_walking_time (optional "max_minutes"),
meetup ("location", "time").
All times are 24-hour "HH:MM". Only include requests the user actually made.
Write an artist or stage the way the festival's list spells it; if it is not on the list, keep the user's spelling.
If there are none, reply {"drafts": []}."""


def ask_llm(prompt, text):
    """Send one role's prompt and the text to the chat API and return its JSON answer. 502 if the call fails or the answer is not JSON."""
    api_key = os.getenv("AI_API_KEY")
    if not api_key:
        raise HTTPException(502, "AI_API_KEY is not set on the server")
    base_url = os.getenv("AI_BASE_URL", "https://api.openai.com/v1")
    payload = {
        "model": os.getenv("AI_MODEL", "gpt-6-luna"),
        "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": text}],
        "response_format": {"type": "json_object"},
        # Both roles do a small, fixed job that needs no reasoning; "none" keeps it fast and cheap.
        "reasoning_effort": "none",
        "max_completion_tokens": 800,
    }
    headers = {"Authorization": f"Bearer {api_key}"}
    try:
        response = httpx.post(f"{base_url}/chat/completions", json=payload, headers=headers, timeout=20)
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        return json.loads(content)
    except (httpx.HTTPError, ValueError, KeyError) as error:
        raise HTTPException(502, f"AI request failed: {error}")


def load_lineup(db, group_id):
    """What ground() needs from the database: name-to-id tables, and the day and zone clock times are read in."""
    data = load_scheduling_data(db, group_id)
    zone = festival_zone(data["timezone"])
    artists = {}
    stages = {}
    if not data["performances"]:
        raise HTTPException(422, "Add a festival performance before describing scheduling requests.")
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
    if draft["type"] == "break" and "start" in params and "end" in params:
        start = datetime.fromisoformat(params["start"])
        end = datetime.fromisoformat(params["end"])
        if end < start:
            params["end"] = (end.replace(tzinfo=lineup["zone"]) + timedelta(days=1)).isoformat()
    return params


def build_constraints(drafts, lineup, user_id):
    """Ground and check every draft. 422 if a name is not in the lineup or a draft is missing a field."""
    constraints = []
    for draft in drafts:
        params = ground(draft, lineup)
        validate_constraint(draft["type"], params)
        constraints.append(ConstraintCreateRequest(user_id=user_id, type=draft["type"], parameters_json=json.dumps(params)))
    return constraints


def parse_text(db, group_id, user_id, text):
    """Text to constraints owned by user_id, ready for POST /constraints. Nothing is saved here."""
    lineup = load_lineup(db, group_id)
    # Context: the LLM gets the festival's real names, so it can match what the user wrote to one of them.
    artists = ", ".join(lineup["artists"])
    stages = ", ".join(lineup["stages"])
    message = f"Artists at this festival: {artists}\nStages: {stages}\nRequest: {text}"
    drafts = ask_llm(PARSER_PROMPT, message)["drafts"]
    try:
        return build_constraints(drafts, lineup, user_id)
    except HTTPException as error:
        # Self-correction: tell the LLM why its answer was rejected and let it answer one more time.
        retry = f"{message}\nYour last answer was rejected: {error.detail}. Answer again."
        drafts = ask_llm(PARSER_PROMPT, retry)["drafts"]
        return build_constraints(drafts, lineup, user_id)


# ---------------------------------------------------------------- negotiating the options

# The second LLM role. The engine lists each member's tradeoffs in an option ("Arrives 10 min late to ...").
# The coordinator reads them and proposes one new constraint; the engine, used as its tool, builds new options.
# The LLM never writes a schedule.

MAX_ROUNDS = 2

COORDINATOR_PROMPT = """You coordinate a festival group's schedule.
You get the numbered tradeoffs the current plan makes. Pick one that a new constraint can remove.
Reply with JSON only: {"tradeoff": <number>, "draft": {...}, "reason": "<one sentence for the group>"}.
The draft is a constraint for the member who has that tradeoff. It has "type", one of:
max_walking_time ("max_minutes": 0 keeps them at one stage, so they never arrive late),
required_artist ("artist": an artist they must not miss), excluded_artist ("artist": an artist they will not sit through)."""


def tradeoffs_in(option):
    """Every tradeoff the engine lists in an option, each with the member it belongs to."""
    details = json.loads(option.details_json)
    tradeoffs = []
    for member in details["members"]:
        for text in member["tradeoffs"]:
            tradeoffs.append((member["user_id"], text))
    return tradeoffs


def fewest_tradeoffs(options):
    return min(options, key=lambda option: len(tradeoffs_in(option)))


def negotiate(db, group_id, data, constraints, result):
    """Rerun the same input snapshot with coordinator proposals that improve tradeoffs."""
    if not result.options:
        return result
    lineup = load_lineup(db, group_id)
    reasons = []
    for round_number in range(MAX_ROUNDS):
        tradeoffs = tradeoffs_in(fewest_tradeoffs(result.options))
        if not tradeoffs:
            break
        lines = []
        for number, (user_id, text) in enumerate(tradeoffs, start=1):
            lines.append(f"Tradeoff {number}: {text}")
        answer = ask_llm(COORDINATOR_PROMPT, "\n".join(lines))
        # The constraint belongs to the member whose tradeoff the coordinator picked.
        user_id = tradeoffs[answer["tradeoff"] - 1][0]
        constraints = constraints + build_constraints([answer["draft"]], lineup, user_id)
        candidate = generate_suggestion(data, constraints)
        if not candidate.options:
            break
        best = fewest_tradeoffs(candidate.options)
        # Keep the change only if it leaves fewer tradeoffs than before.
        if len(tradeoffs_in(best)) >= len(tradeoffs):
            break
        reasons.append(answer["reason"])
        details = json.loads(best.details_json)
        # The coordinator's constraints are preview-only (run_constraints): nothing saved changes,
        # and apply re-validates the option against them. explain_changes adds the reason to the text.
        details["ai_adjustment"] = {"reasons": list(reasons), "constraints": details.get("run_constraints", [])}
        best.details_json = json.dumps(details)
        result = candidate
    return result
