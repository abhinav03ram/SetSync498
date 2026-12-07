"""AI routes: natural-language requests, saved constraints, AI schedule suggestions, conflict explanations."""
import json
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, HTTPException
from .models import SchedulingConstraint
from .schemas import APIError, ConflictRequest, ConstraintCreateRequest, ExplanationResponse, NaturalLanguageRequest, ParsedConstraintResponse, ScheduleGenerationResponse
from .dependencies import get_db, require_member
from .scheduling_engine import generate_schedule_options, store_options
from .ai_constraints import validate_constraint
from .ai_parser import parse_text
from .ai_explain import explain_conflicts

router = APIRouter(prefix="/api/v1", tags=["ai"], responses={501: {"model": APIError}})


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
