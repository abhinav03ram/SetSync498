"""AI routes: natural-language requests, saved constraints, AI schedule suggestions, conflict explanations."""
from uuid import UUID, uuid4
from fastapi import APIRouter, Depends, HTTPException
from .models import SchedulingConstraint
from .schemas import APIError, ConflictRequest, ConstraintCreateRequest, ExplanationResponse, NaturalLanguageRequest, ParsedConstraintResponse, ScheduleGenerationResponse
from .dependencies import get_db, require_member
from .scheduling import is_group_creator
from .scheduling_engine import festival_zone, generate_schedule_options, load_scheduling_data, store_options
from .ai_constraints import validate_constraint
from .ai_parser import parse_text
from .ai_explain import explain_conflicts, pick_performances

router = APIRouter(prefix="/api/v1", tags=["ai"], responses={501: {"model": APIError}})


def check_owner(db, group_id, user, owner_id):
    """Personal constraints belong to their user; group-wide ones (no owner) belong to the group creator. 403 otherwise."""
    if owner_id is None:
        allowed = is_group_creator(db, group_id, user["id"])
    else:
        allowed = owner_id == user["id"]
    if not allowed:
        raise HTTPException(403, "You can only manage your own constraints (group-wide ones: group creator only)")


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
    owner_id = None
    if body.user_id is not None:
        owner_id = str(body.user_id)
    check_owner(db, group_id, user, owner_id)
    parameters_json = validate_constraint(body.type, body.parameters_json)
    constraint = SchedulingConstraint(id=uuid4(), group_id=group_id, user_id=body.user_id, type=body.type, parameters_json=parameters_json)
    db.execute("INSERT INTO scheduling_constraints VALUES (?,?,?,?,?)", (str(constraint.id), str(group_id), owner_id, constraint.type, parameters_json))
    return constraint


@router.get("/groups/{group_id}/constraints", response_model=list[SchedulingConstraint])
def list_constraints(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    rows = db.execute("SELECT * FROM scheduling_constraints WHERE group_id=? ORDER BY rowid", (str(group_id),)).fetchall()
    return [SchedulingConstraint(**dict(row)) for row in rows]


@router.delete("/groups/{group_id}/constraints/{constraint_id}", response_model=None)
def delete_constraint(group_id: UUID, constraint_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    row = db.execute("SELECT user_id FROM scheduling_constraints WHERE id=? AND group_id=?", (str(constraint_id), str(group_id))).fetchone()
    if row is None:
        raise HTTPException(404, "Constraint not found in this group")
    check_owner(db, group_id, user, row["user_id"])
    db.execute("DELETE FROM scheduling_constraints WHERE id=?", (str(constraint_id),))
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
    data = load_scheduling_data(db, group_id)
    performances = pick_performances(data, body.performance_ids)
    zone = festival_zone(data["timezone"])
    explanation = explain_conflicts(db, group_id, performances, zone)
    return ExplanationResponse(explanation=explanation)
