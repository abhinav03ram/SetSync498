from fastapi import APIRouter, HTTPException, Query
from .schemas import *

router = APIRouter(prefix="/api/v1", tags=["ai"], responses={501: {"model": APIError}})

@router.post("/groups/{group_id}/ai/parse-request", response_model=ParsedConstraintResponse)
def endpoint_0(group_id: UUID, body: NaturalLanguageRequest):
    raise HTTPException(501, "ai functionality is pending implementation")

@router.post("/groups/{group_id}/constraints", response_model=SchedulingConstraint)
def endpoint_1(group_id: UUID, body: ConstraintCreateRequest):
    raise HTTPException(501, "ai functionality is pending implementation")

@router.get("/groups/{group_id}/constraints", response_model=list[SchedulingConstraint])
def endpoint_2(group_id: UUID):
    raise HTTPException(501, "ai functionality is pending implementation")

@router.delete("/groups/{group_id}/constraints/{constraint_id}", response_model=None)
def endpoint_3(group_id: UUID, constraint_id: UUID):
    raise HTTPException(501, "ai functionality is pending implementation")

@router.post("/groups/{group_id}/ai/suggest-schedules", response_model=ScheduleGenerationResponse)
def endpoint_4(group_id: UUID, body: NaturalLanguageRequest):
    raise HTTPException(501, "ai functionality is pending implementation")

@router.post("/groups/{group_id}/ai/explain-conflict", response_model=ExplanationResponse)
def endpoint_5(group_id: UUID, body: ConflictRequest):
    raise HTTPException(501, "ai functionality is pending implementation")
