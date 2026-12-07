import json
from datetime import datetime
from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException
from .schemas import *
from .dependencies import get_db, require_member
from .ai_constraints import ConstraintError, festival_zone, validate_constraint
from .ai_parser import DEMO_NOTE, build_constraints, demo_parse, describe
from .ai_llm import ProviderError, llm_configured, llm_parse
from .ai_scheduling import get_scheduling_engine, load_scheduling_input
from .ai_explain import explain_conflicts
from .lineup import visible

router = APIRouter(prefix="/api/v1", tags=["ai"], responses={501: {"model": APIError}})

AI_NOTE = "[AI parser: please confirm before saving]"


def load_group(db, group_id):
    """Fetch the group row, or 404."""
    group = db.execute("SELECT * FROM groups WHERE id=?", (str(group_id),)).fetchone()
    if group is None:
        raise HTTPException(404, "Group not found")
    return group


def load_festival(db, festival_id):
    """Fetch the festival row the group belongs to."""
    festival = db.execute("SELECT * FROM festivals WHERE id=?", (festival_id,)).fetchone()
    if festival is None:
        raise HTTPException(404, "Festival not found")
    return festival


def load_performances(db, festival_id, performance_ids, group_id=None):
    """Fetch the given performances of this festival with artist and stage names, sorted by start.

    Only published sets and those `group_id` added are found.
    """
    performances = []
    for performance_id in performance_ids:
        row = db.execute(
            "SELECT p.id, a.name AS artist, s.name AS stage, p.start_time, p.end_time FROM performances p "
            f"JOIN artists a ON a.id=p.artist_id JOIN stages s ON s.id=p.stage_id WHERE p.id=? AND p.festival_id=? AND {visible('p')}",
            (str(performance_id), festival_id, group_id)).fetchone()
        if row is None:
            raise HTTPException(404, f"Performance {performance_id} is not part of this group's festival")
        performance = dict(row)
        performance["start"] = datetime.fromisoformat(row["start_time"])
        performance["end"] = datetime.fromisoformat(row["end_time"])
        performances.append(performance)
    return sorted(performances, key=lambda performance: performance["start"])


def check_owner(group, user, owner_id):
    """Personal constraints belong to their user; group-wide ones (no user) belong to the group creator."""
    if owner_id is None:
        allowed = group["creator_id"] == user["id"]
    else:
        allowed = owner_id == user["id"]
    if not allowed:
        raise HTTPException(403, "You can only manage your own constraints (group-wide ones: group creator only)")


def drafts_from_text(text):
    """Parse with the LLM when AI_API_KEY is set, otherwise with the labeled demo parser."""
    if not llm_configured():
        return demo_parse(text), DEMO_NOTE
    try:
        drafts = llm_parse(text)
    except ProviderError as error:
        raise HTTPException(502, f"AI provider unavailable: {error}")
    except ConstraintError as error:
        raise HTTPException(422, str(error))
    return drafts, AI_NOTE


@router.post("/groups/{group_id}/ai/parse-request", response_model=ParsedConstraintResponse)
def parse_request(group_id: UUID, body: NaturalLanguageRequest, user=Depends(require_member), db=Depends(get_db)):
    group = load_group(db, group_id)
    festival = load_festival(db, group["festival_id"])
    drafts, note = drafts_from_text(body.text)
    if not drafts:
        raise HTTPException(422, "No supported request found. Try e.g. 'must see Nova', 'avoid Kestrel', 'leave by 9 pm'.")
    # Parsing only returns constraints for the user to confirm; nothing is saved here.
    try:
        constraints = build_constraints(db, festival, user["id"], body.text, drafts, group_id=group["id"])
    except ConstraintError as error:
        raise HTTPException(422, str(error))
    summary = "; ".join(describe(draft) for draft in drafts)
    return ParsedConstraintResponse(constraints=constraints, explanation=f"{note} Understood: {summary}.")


@router.post("/groups/{group_id}/constraints", response_model=SchedulingConstraint)
def create_constraint(group_id: UUID, body: ConstraintCreateRequest, user=Depends(require_member), db=Depends(get_db)):
    group = load_group(db, group_id)
    owner_id = str(body.user_id) if body.user_id is not None else None
    check_owner(group, user, owner_id)
    festival = load_festival(db, group["festival_id"])
    try:
        parameters_json = validate_constraint(db, festival, body.type, body.parameters_json, group_id=group["id"])
    except ConstraintError as error:
        raise HTTPException(422, str(error))
    constraint = SchedulingConstraint(id=uuid4(), group_id=group_id, user_id=body.user_id, type=body.type, parameters_json=parameters_json)
    db.execute("INSERT INTO scheduling_constraints VALUES (?,?,?,?,?)", (str(constraint.id), str(group_id), owner_id, constraint.type, parameters_json))
    return constraint


@router.get("/groups/{group_id}/constraints", response_model=list[SchedulingConstraint])
def list_constraints(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    rows = db.execute("SELECT * FROM scheduling_constraints WHERE group_id=? ORDER BY rowid", (str(group_id),)).fetchall()
    return [SchedulingConstraint(**dict(row)) for row in rows]


@router.delete("/groups/{group_id}/constraints/{constraint_id}", response_model=None)
def delete_constraint(group_id: UUID, constraint_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    group = load_group(db, group_id)
    row = db.execute("SELECT user_id FROM scheduling_constraints WHERE id=? AND group_id=?", (str(constraint_id), str(group_id))).fetchone()
    if row is None:
        raise HTTPException(404, "Constraint not found in this group")
    check_owner(group, user, row["user_id"])
    db.execute("DELETE FROM scheduling_constraints WHERE id=?", (str(constraint_id),))
    return None


@router.post("/groups/{group_id}/ai/suggest-schedules", response_model=ScheduleGenerationResponse)
def suggest_schedules(group_id: UUID, body: NaturalLanguageRequest, user=Depends(require_member), db=Depends(get_db), engine=Depends(get_scheduling_engine)):
    group = load_group(db, group_id)
    festival = load_festival(db, group["festival_id"])
    drafts, _ = drafts_from_text(body.text)
    try:
        text_constraints = build_constraints(db, festival, user["id"], body.text, drafts, group_id=group["id"])
    except ConstraintError as error:
        raise HTTPException(422, str(error))
    data = load_scheduling_input(db, group)
    # Constraints typed in this request count too, but they are not saved.
    for constraint in text_constraints:
        data["constraints"].append({"user_id": user["id"], "type": constraint.type, "parameters": json.loads(constraint.parameters_json)})
    options = engine(data)
    # Store the options so they can be applied through the scheduling endpoints.
    for option in options:
        row = option.model_dump(mode="json")
        db.execute("INSERT INTO schedule_options VALUES (:id, :group_id, :schedule_id, :option_type, :score, :details_json)", row)
    return ScheduleGenerationResponse(options=options)


@router.post("/groups/{group_id}/ai/explain-conflict", response_model=ExplanationResponse)
def explain_conflict(group_id: UUID, body: ConflictRequest, user=Depends(require_member), db=Depends(get_db)):
    group = load_group(db, group_id)
    festival = load_festival(db, group["festival_id"])
    performances = load_performances(db, group["festival_id"], body.performance_ids, group_id=group["id"])
    explanation = explain_conflicts(db, group["id"], performances, festival_zone(festival))
    return ExplanationResponse(explanation=explanation)
