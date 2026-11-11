"""Festival, lineup, preference, and explicitly unavailable Spotify endpoints.

Spotify is intentionally not represented as connected until client credentials,
redirect URI, PKCE state storage, and token encryption are configured. The current
bootstrap has no secure state/token service, so these routes fail closed.
"""
from datetime import datetime
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query

from .dependencies import current_user, get_db, require_member
from .schemas import (
    Artist, ArtistPreference, ArtistPreferenceRequest, ExplanationResponse,
    Festival, FestivalCreateRequest, Performance, PerformanceCreateRequest,
    PerformanceUpdateRequest, SpotifyConnectResponse, SpotifyImportRequest,
)

router = APIRouter(prefix="/api/v1", tags=["festivals"])


def _row(model, row):
    return model.model_validate(dict(row))


def _festival(db, festival_id):
    row = db.execute("SELECT * FROM festivals WHERE id=?", (str(festival_id),)).fetchone()
    if row is None:
        raise HTTPException(404, "Festival not found")
    return row


def _performance(db, performance_id):
    row = db.execute("SELECT * FROM performances WHERE id=?", (str(performance_id),)).fetchone()
    if row is None:
        raise HTTPException(404, "Performance not found")
    return row


def _validate_performance(db, festival_id, artist_id, stage_id, start_time, end_time):
    if start_time.tzinfo is None or end_time.tzinfo is None or end_time <= start_time:
        raise HTTPException(422, "end_time must be after start_time and timestamps must include a timezone")
    if not db.execute("SELECT 1 FROM artists WHERE id=?", (str(artist_id),)).fetchone():
        raise HTTPException(404, "Artist not found")
    if not db.execute("SELECT 1 FROM stages WHERE id=? AND festival_id=?", (str(stage_id), str(festival_id))).fetchone():
        raise HTTPException(422, "Stage must belong to the performance festival")


@router.get("/festivals", response_model=list[Festival])
def list_festivals(user=Depends(current_user), db=Depends(get_db)):
    return [_row(Festival, r) for r in db.execute("SELECT * FROM festivals ORDER BY start_date, name")]


@router.post("/festivals", response_model=Festival)
def create_festival(body: FestivalCreateRequest, user=Depends(current_user), db=Depends(get_db)):
    if body.start_date and body.end_date and body.end_date < body.start_date:
        raise HTTPException(422, "end_date must not precede start_date")
    ident = str(uuid4())
    db.execute("INSERT INTO festivals VALUES (?,?,?,?,?)", (ident, body.name, body.location, body.start_date.isoformat() if body.start_date else None, body.end_date.isoformat() if body.end_date else None))
    return _row(Festival, db.execute("SELECT * FROM festivals WHERE id=?", (ident,)).fetchone())


@router.get("/festivals/{festival_id}", response_model=Festival)
def get_festival(festival_id: UUID, user=Depends(current_user), db=Depends(get_db)):
    return _row(Festival, _festival(db, festival_id))


@router.get("/festivals/{festival_id}/performances", response_model=list[Performance])
def list_performances(festival_id: UUID, user=Depends(current_user), db=Depends(get_db)):
    _festival(db, festival_id)
    return [_row(Performance, r) for r in db.execute("SELECT * FROM performances WHERE festival_id=? ORDER BY start_time", (str(festival_id),))]


@router.post("/festivals/{festival_id}/performances", response_model=Performance)
def create_performance(festival_id: UUID, body: PerformanceCreateRequest, user=Depends(current_user), db=Depends(get_db)):
    _festival(db, festival_id)
    _validate_performance(db, festival_id, body.artist_id, body.stage_id, body.start_time, body.end_time)
    ident = str(uuid4())
    db.execute("INSERT INTO performances VALUES (?,?,?,?,?,?)", (ident, str(festival_id), str(body.artist_id), str(body.stage_id), body.start_time.isoformat(), body.end_time.isoformat()))
    return _row(Performance, db.execute("SELECT * FROM performances WHERE id=?", (ident,)).fetchone())


@router.get("/performances/search", response_model=list[Performance])
def search_performances(q: str = Query(min_length=1), festival_id: UUID | None = None, user=Depends(current_user), db=Depends(get_db)):
    term = f"%{q.casefold()}%"
    sql = """SELECT p.* FROM performances p JOIN artists a ON a.id=p.artist_id
             JOIN stages s ON s.id=p.stage_id JOIN festivals f ON f.id=p.festival_id
             WHERE (lower(a.name) LIKE ? OR lower(s.name) LIKE ? OR lower(coalesce(s.location,'')) LIKE ?
             OR lower(coalesce(f.location,'')) LIKE ? OR lower(p.start_time) LIKE ? OR lower(coalesce(f.start_date,'')) LIKE ?)"""
    args = [term] * 6
    if festival_id:
        sql += " AND p.festival_id=?"
        args.append(str(festival_id))
    sql += " ORDER BY p.start_time"
    return [_row(Performance, r) for r in db.execute(sql, args)]


@router.patch("/performances/{performance_id}", response_model=Performance)
def update_performance(performance_id: UUID, body: PerformanceUpdateRequest, user=Depends(current_user), db=Depends(get_db)):
    old = _performance(db, performance_id)
    artist_id = body.artist_id or old["artist_id"]
    stage_id = body.stage_id or old["stage_id"]
    start_time = body.start_time or datetime.fromisoformat(old["start_time"])
    end_time = body.end_time or datetime.fromisoformat(old["end_time"])
    _validate_performance(db, old["festival_id"], artist_id, stage_id, start_time, end_time)
    db.execute("UPDATE performances SET artist_id=?,stage_id=?,start_time=?,end_time=? WHERE id=?", (str(artist_id), str(stage_id), start_time.isoformat(), end_time.isoformat(), str(performance_id)))
    return _row(Performance, _performance(db, performance_id))


@router.delete("/performances/{performance_id}", response_model=None)
def delete_performance(performance_id: UUID, user=Depends(current_user), db=Depends(get_db)):
    _performance(db, performance_id)
    db.execute("DELETE FROM performances WHERE id=?", (str(performance_id),))
    return None


def _group(db, group_id):
    row = db.execute("SELECT * FROM groups WHERE id=?", (str(group_id),)).fetchone()
    if row is None:
        raise HTTPException(404, "Group not found")
    return row


def _artist_in_group_festival(db, group_id, artist_id):
    group = _group(db, group_id)
    if not db.execute("SELECT 1 FROM artists WHERE id=?", (str(artist_id),)).fetchone():
        raise HTTPException(404, "Artist not found")
    if not db.execute("SELECT 1 FROM performances WHERE festival_id=? AND artist_id=?", (group["festival_id"], str(artist_id))).fetchone():
        raise HTTPException(422, "Artist is not on this group's festival lineup")
    return group


@router.get("/groups/{group_id}/preferences", response_model=list[ArtistPreference])
def list_preferences(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    _group(db, group_id)
    rows = db.execute("SELECT * FROM artist_preferences WHERE group_id=? AND user_id=? ORDER BY artist_id", (str(group_id), user["id"]))
    return [_row(ArtistPreference, r) for r in rows]


@router.put("/groups/{group_id}/preferences/{artist_id}", response_model=ArtistPreference)
def upsert_preference(group_id: UUID, artist_id: UUID, body: ArtistPreferenceRequest, user=Depends(require_member), db=Depends(get_db)):
    _artist_in_group_festival(db, group_id, artist_id)
    found = db.execute("SELECT id FROM artist_preferences WHERE group_id=? AND user_id=? AND artist_id=?", (str(group_id), user["id"], str(artist_id))).fetchone()
    ident = found["id"] if found else str(uuid4())
    if found:
        db.execute("UPDATE artist_preferences SET priority=? WHERE id=?", (body.priority, ident))
    else:
        db.execute("INSERT INTO artist_preferences VALUES (?,?,?,?,?)", (ident, str(group_id), user["id"], str(artist_id), body.priority))
    return _row(ArtistPreference, db.execute("SELECT * FROM artist_preferences WHERE id=?", (ident,)).fetchone())


@router.delete("/groups/{group_id}/preferences/{artist_id}", response_model=None)
def delete_preference(group_id: UUID, artist_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    _group(db, group_id)
    db.execute("DELETE FROM artist_preferences WHERE group_id=? AND user_id=? AND artist_id=?", (str(group_id), user["id"], str(artist_id)))
    return None


def _spotify_unavailable():
    raise HTTPException(503, "Spotify integration is unavailable: credentials, callback configuration, and encrypted token storage are not configured")


@router.get("/spotify/connect", response_model=SpotifyConnectResponse)
def spotify_connect(user=Depends(current_user)):
    _spotify_unavailable()


@router.get("/spotify/callback", response_model=ExplanationResponse)
def spotify_callback(code: str | None = None, state: str | None = None, error: str | None = None):
    if error:
        raise HTTPException(400, f"Spotify authorization failed: {error}")
    if not code or not state:
        raise HTTPException(400, "Spotify callback requires code and state")
    raise HTTPException(400, "Spotify callback state is invalid or expired; OAuth is not configured")


@router.get("/spotify/artists", response_model=list[Artist])
def spotify_artists(user=Depends(current_user)):
    _spotify_unavailable()


@router.post("/spotify/import", response_model=list[Artist])
def spotify_import(body: SpotifyImportRequest, user=Depends(current_user)):
    _spotify_unavailable()


@router.get("/spotify/recommendations", response_model=list[Artist])
def spotify_recommendations(user=Depends(current_user)):
    _spotify_unavailable()
