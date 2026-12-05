"""Festival and Spotify API endpoints.

Spotify OAuth uses one-time in-memory PKCE state (the deployment runs a single
local service process) and Fernet-encrypted per-user tokens. The Fernet key is
derived from SETSYNC_TOKEN_SECRET; keep that secret stable to retain connections.
"""
import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
import time
from base64 import urlsafe_b64encode
from datetime import datetime, timezone
from urllib.parse import urlencode
from uuid import UUID, uuid4

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Query

from . import config
from .database import transaction
from .dependencies import current_user, get_db, require_member
from .schemas import (
    Artist, ArtistPreference, ArtistPreferenceRequest, ExplanationResponse,
    Festival, FestivalCreateRequest, Performance, PerformanceCreateRequest,
    PerformanceUpdateRequest, SpotifyConnectResponse, SpotifyImportRequest, SpotifyConnectionStatus,
)

router = APIRouter(prefix="/api/v1", tags=["festivals"])

SPOTIFY_CLIENT_ID = os.getenv("SETSYNC_SPOTIFY_CLIENT_ID", "3816f30cea5f4e48b66b613921688e6c")
SPOTIFY_REDIRECT_URI = os.getenv("SETSYNC_SPOTIFY_REDIRECT_URI", "http://127.0.0.1:8000/api/v1/spotify/callback")
SPOTIFY_AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_API_URL = "https://api.spotify.com/v1"
_logger = logging.getLogger("uvicorn.error")
_pending_oauth = {}
_pending_ttl_seconds = 600


def _fernet():
    secret = config.TOKEN_SECRET
    if len(secret) < 32:
        raise HTTPException(503, "Spotify token encryption requires SETSYNC_TOKEN_SECRET with at least 32 characters")
    key = urlsafe_b64encode(hmac.new(secret.encode(), b"setsync-spotify-token-v1", hashlib.sha256).digest())
    return Fernet(key)


def _spotify_token_request(payload):
    response = httpx.post(SPOTIFY_TOKEN_URL, data=payload, timeout=15)
    response.raise_for_status()
    return response.json()


def _spotify_api_get(path, access_token, params=None):
    response = httpx.get(f"{SPOTIFY_API_URL}{path}", headers={"Authorization": f"Bearer {access_token}"}, params=params, timeout=15)
    _logger.info("Spotify Web API GET %s -> %s", path, response.status_code)
    response.raise_for_status()
    return response.json()


def _provider_error(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        if status == 429:
            raise HTTPException(503, "Spotify rate limit reached; retry later")
        if status in (401, 403):
            raise HTTPException(502, "Spotify authorization failed or required scope was not granted")
    raise HTTPException(502, "Spotify API request failed")


def _store_tokens(db, user_id, token_data):
    protected = json.dumps({"ciphertext": _fernet().encrypt(json.dumps(token_data, separators=(",", ":")).encode()).decode()})
    db.execute("INSERT INTO spotify_connections(user_id,token_data,updated_at) VALUES (?,?,?) ON CONFLICT(user_id) DO UPDATE SET token_data=excluded.token_data,updated_at=excluded.updated_at", (user_id, protected, datetime.now(timezone.utc).isoformat()))


def _read_tokens(db, user_id):
    row = db.execute("SELECT token_data FROM spotify_connections WHERE user_id=?", (user_id,)).fetchone()
    if not row:
        raise HTTPException(409, "Connect a Spotify account first")
    try:
        envelope = json.loads(row["token_data"])
        return json.loads(_fernet().decrypt(envelope["ciphertext"].encode()).decode())
    except (InvalidToken, ValueError, KeyError, TypeError):
        raise HTTPException(503, "Spotify token cannot be decrypted; verify SETSYNC_TOKEN_SECRET has not changed")


def _access_token(db, user_id):
    tokens = _read_tokens(db, user_id)
    if tokens.get("expires_at", 0) <= time.time() + 60:
        refresh_token = tokens.get("refresh_token")
        if not refresh_token:
            raise HTTPException(409, "Spotify authorization expired; connect again")
        try:
            refreshed = _spotify_token_request({"client_id": SPOTIFY_CLIENT_ID, "grant_type": "refresh_token", "refresh_token": refresh_token})
        except (httpx.HTTPError, ValueError):
            _provider_error(None)
        tokens.update(refreshed)
        tokens["refresh_token"] = refreshed.get("refresh_token", refresh_token)
        tokens["expires_at"] = time.time() + int(refreshed.get("expires_in", 3600))
        _store_tokens(db, user_id, tokens)
    return tokens["access_token"]


def _authorized_api_get(db, user_id, path, params=None):
    token = _access_token(db, user_id)
    try:
        return _spotify_api_get(path, token, params)
    except (httpx.HTTPError, ValueError) as exc:
        _provider_error(exc)


def _sync_artists(db, spotify_artists):
    result = []
    for item in spotify_artists:
        spotify_id, name = item.get("id"), item.get("name")
        if not spotify_id or not name:
            continue
        row = db.execute("SELECT * FROM artists WHERE spotify_id=?", (spotify_id,)).fetchone()
        if row:
            db.execute("UPDATE artists SET name=? WHERE id=?", (name, row["id"]))
            local_id = row["id"]
        else:
            local_id = str(uuid4())
            db.execute("INSERT INTO artists(id,name,spotify_id) VALUES (?,?,?)", (local_id, name, spotify_id))
        result.append(_row(Artist, db.execute("SELECT * FROM artists WHERE id=?", (local_id,)).fetchone()))
    return result


def _row(model, row):
    return model.model_validate(dict(row))


def _festival(db, festival_id):
    row = db.execute("SELECT * FROM festivals WHERE id=?", (str(festival_id),)).fetchone()
    if row is None:
        raise HTTPException(404, "Festival not found")
    return row


# Every performance response carries the artist and stage names so clients
# never have to show raw artist_id/stage_id values to people.
PERFORMANCE_SELECT = """SELECT p.*, a.name AS artist_name, s.name AS stage_name FROM performances p
    LEFT JOIN artists a ON a.id=p.artist_id LEFT JOIN stages s ON s.id=p.stage_id"""


def _performance(db, performance_id):
    row = db.execute(PERFORMANCE_SELECT + " WHERE p.id=?", (str(performance_id),)).fetchone()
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
    db.execute("INSERT INTO festivals(id,name,location,start_date,end_date,timezone) VALUES (?,?,?,?,?,?)", (ident, body.name, body.location, body.start_date.isoformat() if body.start_date else None, body.end_date.isoformat() if body.end_date else None, body.timezone))
    return _row(Festival, db.execute("SELECT * FROM festivals WHERE id=?", (ident,)).fetchone())


@router.get("/festivals/{festival_id}", response_model=Festival)
def get_festival(festival_id: UUID, user=Depends(current_user), db=Depends(get_db)):
    return _row(Festival, _festival(db, festival_id))


@router.get("/festivals/{festival_id}/performances", response_model=list[Performance])
def list_performances(festival_id: UUID, user=Depends(current_user), db=Depends(get_db)):
    _festival(db, festival_id)
    return [_row(Performance, r) for r in db.execute(PERFORMANCE_SELECT + " WHERE p.festival_id=? ORDER BY p.start_time", (str(festival_id),))]


@router.post("/festivals/{festival_id}/performances", response_model=Performance)
def create_performance(festival_id: UUID, body: PerformanceCreateRequest, user=Depends(current_user), db=Depends(get_db)):
    _festival(db, festival_id)
    _validate_performance(db, festival_id, body.artist_id, body.stage_id, body.start_time, body.end_time)
    ident = str(uuid4())
    db.execute("INSERT INTO performances VALUES (?,?,?,?,?,?)", (ident, str(festival_id), str(body.artist_id), str(body.stage_id), body.start_time.isoformat(), body.end_time.isoformat()))
    return _row(Performance, _performance(db, ident))


@router.get("/performances/search", response_model=list[Performance])
def search_performances(q: str = Query(min_length=1), festival_id: UUID | None = None, user=Depends(current_user), db=Depends(get_db)):
    term = f"%{q.casefold()}%"
    sql = """SELECT p.*, a.name AS artist_name, s.name AS stage_name FROM performances p JOIN artists a ON a.id=p.artist_id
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
    try:
        db.execute("DELETE FROM performances WHERE id=?", (str(performance_id),))
    except sqlite3.IntegrityError as exc:
        if getattr(exc, "sqlite_errorname", None) != "SQLITE_CONSTRAINT_FOREIGNKEY":
            raise
        raise HTTPException(409, "This performance is used in saved schedules and cannot be deleted") from exc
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


@router.get("/spotify/connect", response_model=SpotifyConnectResponse)
def spotify_connect(user=Depends(current_user)):
    _fernet()  # Refuse to start OAuth unless token encryption is ready.
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    challenge = urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=").replace("+", "-").replace("/", "_")
    _pending_oauth[state] = {"user_id": user["id"], "verifier": verifier, "created_at": time.time()}
    # Expire abandoned attempts; state is one-time and bound to this user.
    for pending_state, pending in list(_pending_oauth.items()):
        if pending["created_at"] < time.time() - _pending_ttl_seconds:
            _pending_oauth.pop(pending_state, None)
    query = urlencode({"client_id": SPOTIFY_CLIENT_ID, "response_type": "code", "redirect_uri": SPOTIFY_REDIRECT_URI, "scope": "user-top-read", "state": state, "code_challenge_method": "S256", "code_challenge": challenge})
    return SpotifyConnectResponse(authorization_url=f"{SPOTIFY_AUTHORIZE_URL}?{query}")


@router.get("/spotify/callback", response_model=ExplanationResponse)
def spotify_callback(code: str | None = None, state: str | None = None, error: str | None = None):
    if not state:
        raise HTTPException(400, "Spotify callback requires code and state")
    pending = _pending_oauth.pop(state, None)
    if not pending or pending["created_at"] < time.time() - _pending_ttl_seconds:
        raise HTTPException(400, "Spotify callback state is invalid, expired, or already used")
    if error:
        raise HTTPException(400, f"Spotify authorization failed: {error}")
    if not code:
        raise HTTPException(400, "Spotify callback requires code and state")
    try:
        tokens = _spotify_token_request({"client_id": SPOTIFY_CLIENT_ID, "grant_type": "authorization_code", "code": code, "redirect_uri": SPOTIFY_REDIRECT_URI, "code_verifier": pending["verifier"]})
        tokens["expires_at"] = time.time() + int(tokens.get("expires_in", 3600))
        with transaction() as db:
            _store_tokens(db, pending["user_id"], tokens)
    except HTTPException:
        raise
    except (httpx.HTTPError, ValueError) as exc:
        _provider_error(exc)
    return ExplanationResponse(explanation="Spotify account connected. Import artists to match your listening with festival lineups.")


@router.get("/spotify/artists", response_model=list[Artist])
def spotify_artists(user=Depends(current_user), db=Depends(get_db)):
    data = _authorized_api_get(db, user["id"], "/me/top/artists", {"limit": 50, "time_range": "medium_term"})
    return _sync_artists(db, data.get("items", []))


@router.get("/spotify/imported", response_model=list[Artist])
def spotify_imported(user=Depends(current_user), db=Depends(get_db)):
    return [_row(Artist, row) for row in db.execute(
        "SELECT a.* FROM artists a JOIN spotify_imported_artists i ON i.artist_id=a.id WHERE i.user_id=? ORDER BY a.name",
        (user["id"],))]


@router.post("/spotify/import", response_model=list[Artist])
def spotify_import(body: SpotifyImportRequest, user=Depends(current_user), db=Depends(get_db)):
    if len(body.artist_ids) > 50:
        raise HTTPException(422, "At most 50 artist IDs may be imported per request")
    token = _access_token(db, user["id"])
    imported = []
    for spotify_id in dict.fromkeys(body.artist_ids):
        if not spotify_id.isalnum() or len(spotify_id) != 22:
            raise HTTPException(422, "Invalid Spotify artist ID")
        try:
            item = _spotify_api_get(f"/artists/{spotify_id}", token)
        except (httpx.HTTPError, ValueError) as exc:
            _provider_error(exc)
        imported.extend(_sync_artists(db, [item]))
    for artist in imported:
        db.execute("INSERT OR IGNORE INTO spotify_imported_artists(user_id,artist_id) VALUES (?,?)", (user["id"], str(artist.id)))
    return imported


@router.get("/spotify/recommendations", response_model=list[Artist])
def spotify_recommendations(festival_id: UUID | None = None, user=Depends(current_user), db=Depends(get_db)):
    # Match only this account's listening data, preserving the festival's internal
    # artist ID so saved preferences target the correct lineup artist.
    data = _authorized_api_get(db, user["id"], "/me/top/artists", {"limit": 50, "time_range": "medium_term"})
    spotify_artists = data.get("items", [])
    _sync_artists(db, spotify_artists)
    by_id = {a["id"]: a for a in spotify_artists if a.get("id")}
    by_name = {a['name'].strip().casefold(): a for a in spotify_artists if a.get('name') and a.get('id')}
    sql = "SELECT DISTINCT a.* FROM artists a JOIN performances p ON p.artist_id=a.id"
    params = ()
    if festival_id is not None:
        _festival(db, festival_id)
        sql += " WHERE p.festival_id=?"
        params = (str(festival_id),)
    result = []
    for row in db.execute(sql + " ORDER BY a.name", params):
        match = by_id.get(row['spotify_id']) or by_name.get(row['name'].strip().casefold())
        if match:
            artist = dict(row); artist['spotify_id'] = match['id']
            result.append(Artist.model_validate(artist))
    return result


@router.get('/spotify/status', response_model=SpotifyConnectionStatus)
def spotify_status(user=Depends(current_user), db=Depends(get_db)):
    # Reports reusable stored authorization, not a fabricated provider login.
    if not db.execute('SELECT 1 FROM spotify_connections WHERE user_id=?', (user['id'],)).fetchone():
        return SpotifyConnectionStatus(connected=False)
    tokens = _read_tokens(db, user['id'])
    usable = bool(tokens.get('access_token') and
                  (tokens.get('expires_at', 0) > time.time() + 60 or tokens.get('refresh_token')))
    return SpotifyConnectionStatus(connected=usable)
