from fastapi import APIRouter, HTTPException, Query
from .schemas import *

router = APIRouter(prefix="/api/v1", tags=["festivals"], responses={501: {"model": APIError}})

@router.get("/festivals", response_model=list[Festival])
def endpoint_0():
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.post("/festivals", response_model=Festival)
def endpoint_1(body: FestivalCreateRequest):
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.get("/festivals/{festival_id}", response_model=Festival)
def endpoint_2(festival_id: UUID):
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.get("/festivals/{festival_id}/performances", response_model=list[Performance])
def endpoint_3(festival_id: UUID):
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.post("/festivals/{festival_id}/performances", response_model=Performance)
def endpoint_4(festival_id: UUID, body: PerformanceCreateRequest):
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.get("/performances/search", response_model=list[Performance])
def endpoint_5(q: str = Query(min_length=1), festival_id: UUID | None = None):
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.patch("/performances/{performance_id}", response_model=Performance)
def endpoint_6(performance_id: UUID, body: PerformanceUpdateRequest):
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.delete("/performances/{performance_id}", response_model=None)
def endpoint_7(performance_id: UUID):
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.get("/groups/{group_id}/preferences", response_model=list[ArtistPreference])
def endpoint_8(group_id: UUID):
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.put("/groups/{group_id}/preferences/{artist_id}", response_model=ArtistPreference)
def endpoint_9(group_id: UUID, artist_id: UUID, body: ArtistPreferenceRequest):
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.delete("/groups/{group_id}/preferences/{artist_id}", response_model=None)
def endpoint_10(group_id: UUID, artist_id: UUID):
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.get("/spotify/connect", response_model=SpotifyConnectResponse)
def endpoint_11():
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.get("/spotify/callback", response_model=ExplanationResponse)
def endpoint_12(code: str, state: str):
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.get("/spotify/artists", response_model=list[Artist])
def endpoint_13():
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.post("/spotify/import", response_model=list[Artist])
def endpoint_14(body: SpotifyImportRequest):
    raise HTTPException(501, "festivals functionality is pending implementation")

@router.get("/spotify/recommendations", response_model=list[Artist])
def endpoint_15():
    raise HTTPException(501, "festivals functionality is pending implementation")
