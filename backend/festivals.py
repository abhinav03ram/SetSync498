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
from zoneinfo import ZoneInfo

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from . import config
from .database import transaction
from .dependencies import current_user, get_db, require_member
from .lineup import visible
from .festival_maps import MAX_MAP_BYTES, normalize_map
from .schemas import (
    Artist, ArtistCreateRequest, ArtistPreference, ArtistPreferenceRequest, ExplanationResponse,
    Festival, FestivalCreateRequest, FestivalMapMetadata, FestivalUpdateRequest, Performance, PerformanceCreateRequest,
    PerformanceUpdateRequest, SpotifyConnectResponse, SpotifyImportRequest, SpotifyConnectionStatus,
    Stage, StageCreateRequest, StageUpdateRequest,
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
        detail = None
        try:
            payload = exc.response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            err = payload.get("error")
            if isinstance(err, dict):
                detail = err.get("message")
            elif isinstance(err, str):
                detail = err
        if status == 429:
            raise HTTPException(503, "Spotify rate limit reached; retry later")
        if status in (401, 403):
            suffix = f": {detail}" if detail else ""
            raise HTTPException(502, f"Spotify authorization failed or required scope was not granted (HTTP {status}){suffix}")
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

PUBLISHED_READ_ONLY = "Published festival {} can't be changed; only ones your group added can"


def _performance(db, performance_id):
    row = db.execute(PERFORMANCE_SELECT + " WHERE p.id=?", (str(performance_id),)).fetchone()
    if row is None:
        raise HTTPException(404, "Performance not found")
    return row


def _group(db, group_id):
    row = db.execute("SELECT * FROM groups WHERE id=?", (str(group_id),)).fetchone()
    if row is None:
        raise HTTPException(404, "Group not found")
    return row


def _require_membership(db, group_id, user):
    """For endpoints where group_id is an optional query parameter rather than a path segment."""
    if not db.execute("SELECT 1 FROM group_members WHERE group_id=? AND user_id=?", (str(group_id), user["id"])).fetchone():
        raise HTTPException(403, "Group membership required")


def _owned(row, group, kind):
    """Return `row` if this group added it; published rows are read-only, other groups' rows don't exist."""
    if row["festival_id"] != group["festival_id"] or (row["group_id"] is not None and row["group_id"] != group["id"]):
        raise HTTPException(404, f"{kind.capitalize()} not found")
    if row["group_id"] is None:
        raise HTTPException(403, PUBLISHED_READ_ONLY.format(kind + "s"))
    return row


def _group_stage(db, group, stage_id):
    """A stage this group may schedule on: a published one or one it added."""
    row = db.execute(f"SELECT * FROM stages s WHERE s.id=? AND s.festival_id=? AND {visible('s')}",
                     (str(stage_id), group["festival_id"], group["id"])).fetchone()
    if row is None:
        raise HTTPException(422, "Stage must be on this group's festival lineup")
    return row


def _clock(value, zone):
    return datetime.fromisoformat(value).astimezone(zone).strftime("%-I:%M %p").lower()


def _check_performance(db, group, artist_id, stage_id, start_time, end_time, exclude_id=None):
    """Validate a group-added set: real artist, usable stage, and no clash.

    A stage can't host two sets at once and an artist can't play two at once,
    checked against the published lineup and the group's own additions.
    """
    if start_time.tzinfo is None or end_time.tzinfo is None or end_time <= start_time:
        raise HTTPException(422, "end_time must be after start_time and timestamps must include a timezone")
    if not db.execute("SELECT 1 FROM artists WHERE id=?", (str(artist_id),)).fetchone():
        raise HTTPException(404, "Artist not found")
    _group_stage(db, group, stage_id)
    zone = ZoneInfo(_festival(db, group["festival_id"])["timezone"] or "UTC")
    clashes = db.execute(
        "SELECT p.id, p.artist_id, p.stage_id, p.start_time, p.end_time, a.name AS artist, s.name AS stage "
        "FROM performances p JOIN artists a ON a.id=p.artist_id JOIN stages s ON s.id=p.stage_id "
        f"WHERE p.festival_id=? AND {visible('p')} AND (p.stage_id=? OR p.artist_id=?) AND p.id IS NOT ?",
        (group["festival_id"], group["id"], str(stage_id), str(artist_id), str(exclude_id) if exclude_id else None))
    for other in clashes:
        if datetime.fromisoformat(other["start_time"]) < end_time and datetime.fromisoformat(other["end_time"]) > start_time:
            when = f"{_clock(other['start_time'], zone)}–{_clock(other['end_time'], zone)}"
            if other["stage_id"] == str(stage_id):
                raise HTTPException(409, f"{other['stage']} already has {other['artist']} from {when}")
            raise HTTPException(409, f"{other['artist']} is already playing {other['stage']} from {when}")


def _invalidate_agenda_drafts(db, performance_id):
    db.execute(
        """UPDATE schedules SET revision=revision+1 WHERE id IN (
               SELECT schedule_id FROM schedule_items WHERE performance_id=? AND is_personal=0
           )""", (str(performance_id),),
    )


def _follow_new_times(db, performance_id, old, start_time, end_time):
    """Keep saved schedule items inside a set whose times changed.

    Items that covered the whole set cover the whole new set; partial ones are
    trimmed to fit, and dropped if nothing is left.
    """
    old_start, old_end = datetime.fromisoformat(old["start_time"]), datetime.fromisoformat(old["end_time"])
    for item in db.execute("SELECT id, start_time, end_time FROM schedule_items WHERE performance_id=?", (str(performance_id),)).fetchall():
        item_start, item_end = datetime.fromisoformat(item["start_time"]), datetime.fromisoformat(item["end_time"])
        new_start = start_time if item_start <= old_start else max(item_start, start_time)
        new_end = end_time if item_end >= old_end else min(item_end, end_time)
        if new_end <= new_start:
            db.execute("DELETE FROM schedule_items WHERE id=?", (item["id"],))
        else:
            db.execute("UPDATE schedule_items SET start_time=?, end_time=? WHERE id=?", (new_start.isoformat(), new_end.isoformat(), item["id"]))


@router.get("/festivals", response_model=list[Festival])
def list_festivals(user=Depends(current_user), db=Depends(get_db)):
    return [_row(Festival, r) for r in db.execute("SELECT * FROM festivals ORDER BY start_date, name")]


@router.post("/festivals", response_model=Festival)
def create_festival(body: FestivalCreateRequest, user=Depends(current_user), db=Depends(get_db)):
    if body.start_date and body.end_date and body.end_date < body.start_date:
        raise HTTPException(422, "end_date must not precede start_date")
    ident = str(uuid4())
    db.execute("INSERT INTO festivals(id,name,location,start_date,end_date,timezone,created_by) VALUES (?,?,?,?,?,?,?)", (ident, body.name, body.location, body.start_date.isoformat() if body.start_date else None, body.end_date.isoformat() if body.end_date else None, body.timezone, user["id"]))
    return _row(Festival, db.execute("SELECT * FROM festivals WHERE id=?", (ident,)).fetchone())


@router.get("/festivals/{festival_id}", response_model=Festival)
def get_festival(festival_id: UUID, user=Depends(current_user), db=Depends(get_db)):
    return _row(Festival, _festival(db, festival_id))


@router.patch("/festivals/{festival_id}", response_model=Festival)
def update_festival(festival_id: UUID, body: FestivalUpdateRequest, user=Depends(current_user), db=Depends(get_db)):
    festival = _festival(db, festival_id)
    if festival["created_by"] != user["id"]:
        raise HTTPException(403, "Only the festival creator can edit its location")
    if "location" in body.model_fields_set:
        db.execute("UPDATE festivals SET location=? WHERE id=?", (body.location, festival["id"]))
    return _row(Festival, _festival(db, festival_id))


MAP_IMAGE_CONTENT = {
    media: {"schema": {"type": "string", "format": "binary"}}
    for media in ("image/jpeg", "image/png")
}


@router.put(
    "/festivals/{festival_id}/map",
    response_model=FestivalMapMetadata,
    openapi_extra={"requestBody": {"required": True, "content": MAP_IMAGE_CONTENT}},
)
async def upload_festival_map(festival_id: UUID, request: Request,
                              user=Depends(current_user), db=Depends(get_db)):
    if _festival(db, festival_id)["created_by"] != user["id"]:
        raise HTTPException(403, "Only the festival creator can upload its map")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_MAP_BYTES:
            raise HTTPException(413, "Festival maps must be 5 MB or smaller")
        data.extend(chunk)
    image, content_type = await run_in_threadpool(normalize_map, bytes(data))
    ident = str(uuid4())
    created = datetime.now(timezone.utc).isoformat()
    db.execute(
        """INSERT INTO festival_maps(id,festival_id,image_data,content_type,uploaded_by,created_at)
           VALUES (?,?,?,?,?,?)""", (ident, str(festival_id), image, content_type, user["id"], created)
    )
    return {"id": ident, "festival_id": festival_id, "content_type": content_type, "created_at": created}


@router.get(
    "/festivals/{festival_id}/map",
    response_class=Response,
    responses={
        200: {"content": MAP_IMAGE_CONTENT, "headers": {"X-Map-Id": {"schema": {"type": "string", "format": "uuid"}}}},
        204: {"description": "The festival has no uploaded map"},
    },
)
def get_festival_map(festival_id: UUID, revision: UUID | None = None,
                     user=Depends(current_user), db=Depends(get_db)):
    _festival(db, festival_id)
    row = db.execute(
        """SELECT id,image_data,content_type FROM festival_maps WHERE festival_id=?
           AND (? IS NULL OR id=?) ORDER BY rowid DESC LIMIT 1""",
        (str(festival_id), str(revision) if revision else None, str(revision) if revision else None)
    ).fetchone()
    if row is None:
        if revision:
            raise HTTPException(404, "Festival map revision not found")
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    return Response(row["image_data"], media_type=row["content_type"],
                    headers={"X-Map-Id": row["id"], "Cache-Control": "no-store"})


@router.get("/festivals/{festival_id}/performances", response_model=list[Performance])
def list_performances(festival_id: UUID, user=Depends(current_user), db=Depends(get_db)):
    """The published lineup only. A group's view, with its additions, is /groups/{id}/performances."""
    _festival(db, festival_id)
    return [_row(Performance, r) for r in db.execute(PERFORMANCE_SELECT + " WHERE p.festival_id=? AND p.group_id IS NULL ORDER BY p.start_time", (str(festival_id),))]


@router.get("/performances/search", response_model=list[Performance])
def search_performances(q: str = Query(min_length=1), festival_id: UUID | None = None, group_id: UUID | None = None, user=Depends(current_user), db=Depends(get_db)):
    """Search the published lineup, plus the group's additions when group_id is given."""
    if group_id is not None:
        _group(db, group_id)
        _require_membership(db, group_id, user)
    term = f"%{q.casefold()}%"
    sql = f"""SELECT p.*, a.name AS artist_name, s.name AS stage_name FROM performances p JOIN artists a ON a.id=p.artist_id
             JOIN stages s ON s.id=p.stage_id JOIN festivals f ON f.id=p.festival_id
             WHERE {visible('p')} AND (lower(a.name) LIKE ? OR lower(s.name) LIKE ? OR lower(coalesce(s.location,'')) LIKE ?
             OR lower(coalesce(f.location,'')) LIKE ? OR lower(p.start_time) LIKE ? OR lower(coalesce(f.start_date,'')) LIKE ?)"""
    args = [str(group_id) if group_id else None] + [term] * 6
    if festival_id:
        sql += " AND p.festival_id=?"
        args.append(str(festival_id))
    sql += " ORDER BY p.start_time"
    return [_row(Performance, r) for r in db.execute(sql, args)]


@router.get("/groups/{group_id}/performances", response_model=list[Performance])
def list_group_performances(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    """The group's lineup: the published festival lineup plus sets this group added."""
    group = _group(db, group_id)
    return [_row(Performance, r) for r in db.execute(
        PERFORMANCE_SELECT + f" WHERE p.festival_id=? AND {visible('p')} ORDER BY p.start_time", (group["festival_id"], group["id"]))]


@router.post("/groups/{group_id}/performances", response_model=Performance)
def create_group_performance(group_id: UUID, body: PerformanceCreateRequest, user=Depends(require_member), db=Depends(get_db)):
    group = _group(db, group_id)
    _check_performance(db, group, body.artist_id, body.stage_id, body.start_time, body.end_time)
    ident = str(uuid4())
    db.execute("INSERT INTO performances(id,festival_id,artist_id,stage_id,start_time,end_time,group_id,created_by) VALUES (?,?,?,?,?,?,?,?)",
               (ident, group["festival_id"], str(body.artist_id), str(body.stage_id), body.start_time.isoformat(), body.end_time.isoformat(), group["id"], user["id"]))
    return _row(Performance, _performance(db, ident))


@router.patch("/groups/{group_id}/performances/{performance_id}", response_model=Performance)
def update_group_performance(group_id: UUID, performance_id: UUID, body: PerformanceUpdateRequest, user=Depends(require_member), db=Depends(get_db)):
    db.execute("BEGIN IMMEDIATE")
    group = _group(db, group_id)
    old = _owned(_performance(db, performance_id), group, "performance")
    artist_id = body.artist_id or old["artist_id"]
    stage_id = body.stage_id or old["stage_id"]
    start_time = body.start_time or datetime.fromisoformat(old["start_time"])
    end_time = body.end_time or datetime.fromisoformat(old["end_time"])
    _check_performance(db, group, artist_id, stage_id, start_time, end_time, exclude_id=performance_id)
    if (str(artist_id), str(stage_id), start_time, end_time) != (
        old["artist_id"], old["stage_id"], datetime.fromisoformat(old["start_time"]), datetime.fromisoformat(old["end_time"])
    ):
        _invalidate_agenda_drafts(db, performance_id)
    db.execute("UPDATE performances SET artist_id=?,stage_id=?,start_time=?,end_time=? WHERE id=?",
               (str(artist_id), str(stage_id), start_time.isoformat(), end_time.isoformat(), str(performance_id)))
    _follow_new_times(db, performance_id, old, start_time, end_time)
    return _row(Performance, _performance(db, performance_id))


@router.delete("/groups/{group_id}/performances/{performance_id}", response_model=None)
def delete_group_performance(group_id: UUID, performance_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    """Delete a set this group added, removing it from the group's saved plans first."""
    db.execute("BEGIN IMMEDIATE")
    group = _group(db, group_id)
    _owned(_performance(db, performance_id), group, "performance")
    _invalidate_agenda_drafts(db, performance_id)
    db.execute("DELETE FROM schedule_items WHERE performance_id=? AND schedule_id IN (SELECT id FROM schedules WHERE group_id=?)", (str(performance_id), group["id"]))
    try:
        db.execute("DELETE FROM performances WHERE id=?", (str(performance_id),))
    except sqlite3.IntegrityError as exc:
        if getattr(exc, "sqlite_errorname", None) != "SQLITE_CONSTRAINT_FOREIGNKEY":
            raise
        raise HTTPException(409, "This performance is used in saved schedules and cannot be deleted") from exc
    return None


def _stage_name_taken(db, group, name, exclude_id=None):
    return db.execute(
        f"SELECT 1 FROM stages s WHERE s.festival_id=? AND {visible('s')} AND lower(trim(s.name))=? AND s.id IS NOT ?",
        (group["festival_id"], group["id"], name.casefold(), str(exclude_id) if exclude_id else None)).fetchone() is not None


@router.get("/groups/{group_id}/stages", response_model=list[Stage])
def list_group_stages(group_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    """The festival's published stages plus stages this group added."""
    group = _group(db, group_id)
    return [_row(Stage, r) for r in db.execute(
        f"SELECT * FROM stages s WHERE s.festival_id=? AND {visible('s')} ORDER BY s.name COLLATE NOCASE", (group["festival_id"], group["id"]))]


@router.post("/groups/{group_id}/stages", response_model=Stage)
def create_group_stage(group_id: UUID, body: StageCreateRequest, user=Depends(require_member), db=Depends(get_db)):
    group = _group(db, group_id)
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "Stage name can't be blank")
    if _stage_name_taken(db, group, name):
        raise HTTPException(409, f"There is already a stage named {name}")
    ident = str(uuid4())
    db.execute("INSERT INTO stages(id,festival_id,name,location,group_id,created_by) VALUES (?,?,?,?,?,?)",
               (ident, group["festival_id"], name, (body.location or "").strip() or None, group["id"], user["id"]))
    return _row(Stage, db.execute("SELECT * FROM stages WHERE id=?", (ident,)).fetchone())


def _stage(db, stage_id):
    row = db.execute("SELECT * FROM stages WHERE id=?", (str(stage_id),)).fetchone()
    if row is None:
        raise HTTPException(404, "Stage not found")
    return row


@router.patch("/groups/{group_id}/stages/{stage_id}", response_model=Stage)
def update_group_stage(group_id: UUID, stage_id: UUID, body: StageUpdateRequest, user=Depends(require_member), db=Depends(get_db)):
    group = _group(db, group_id)
    old = _owned(_stage(db, stage_id), group, "stage")
    name = body.name.strip() if body.name is not None else old["name"]
    if not name:
        raise HTTPException(422, "Stage name can't be blank")
    if _stage_name_taken(db, group, name, exclude_id=stage_id):
        raise HTTPException(409, f"There is already a stage named {name}")
    location = (body.location or "").strip() or None if "location" in body.model_fields_set else old["location"]
    db.execute("UPDATE stages SET name=?, location=? WHERE id=?", (name, location, str(stage_id)))
    return _row(Stage, _stage(db, stage_id))


@router.delete("/groups/{group_id}/stages/{stage_id}", response_model=None)
def delete_group_stage(group_id: UUID, stage_id: UUID, user=Depends(require_member), db=Depends(get_db)):
    group = _group(db, group_id)
    _owned(_stage(db, stage_id), group, "stage")
    used = db.execute("SELECT count(*) FROM performances WHERE stage_id=?", (str(stage_id),)).fetchone()[0]
    if used:
        raise HTTPException(409, f"Move or delete the {used} performance{'s' if used != 1 else ''} on this stage first")
    db.execute("DELETE FROM stages WHERE id=?", (str(stage_id),))
    return None


def _like(text):
    """A LIKE pattern matching `text` anywhere, with % and _ taken literally."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# Artists are shared by every festival and group: an artist row is only a name,
# and it reaches a lineup only through a performance.
ARTIST_ORDER = "(EXISTS (SELECT 1 FROM performances p WHERE p.artist_id=a.id)) DESC, a.name COLLATE NOCASE, a.id"


@router.get("/artists", response_model=list[Artist])
def search_artists(q: str = Query(min_length=1, max_length=200), limit: int = Query(default=20, ge=1, le=50), user=Depends(current_user), db=Depends(get_db)):
    """Artists whose name contains `q`, exact and prefix matches first, one per name."""
    needle = q.strip().casefold()
    rows = db.execute(
        "SELECT a.* FROM artists a WHERE lower(a.name) LIKE ? ESCAPE '\\' ORDER BY "
        "CASE WHEN lower(trim(a.name))=? THEN 0 WHEN lower(a.name) LIKE ? ESCAPE '\\' THEN 1 ELSE 2 END, " + ARTIST_ORDER,
        (_like(needle), needle, _like(needle)[1:]))
    result, seen = [], set()
    for row in rows:
        key = row["name"].strip().casefold()
        if key not in seen:
            seen.add(key)
            result.append(_row(Artist, row))
        if len(result) == limit:
            break
    return result


@router.post("/artists", response_model=Artist)
def create_artist(body: ArtistCreateRequest, user=Depends(current_user), db=Depends(get_db)):
    """Return the artist with this name (ignoring case and outer spaces), creating it if needed."""
    name = body.name.strip()
    if not name:
        raise HTTPException(422, "Artist name can't be blank")
    found = db.execute("SELECT a.* FROM artists a WHERE lower(trim(a.name))=? ORDER BY " + ARTIST_ORDER, (name.casefold(),)).fetchone()
    if found:
        return _row(Artist, found)
    ident = str(uuid4())
    db.execute("INSERT INTO artists(id,name,spotify_id) VALUES (?,?,NULL)", (ident, name))
    return _row(Artist, db.execute("SELECT * FROM artists WHERE id=?", (ident,)).fetchone())


def _artist_in_group_festival(db, group_id, artist_id):
    group = _group(db, group_id)
    if not db.execute("SELECT 1 FROM artists WHERE id=?", (str(artist_id),)).fetchone():
        raise HTTPException(404, "Artist not found")
    if not db.execute(f"SELECT 1 FROM performances p WHERE p.festival_id=? AND p.artist_id=? AND {visible('p')}", (group["festival_id"], str(artist_id), group["id"])).fetchone():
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
    spotify_ids = list(dict.fromkeys(body.artist_ids))
    for spotify_id in spotify_ids:
        if not spotify_id.isalnum() or len(spotify_id) != 22:
            raise HTTPException(422, "Invalid Spotify artist ID")

    # Spotify supports batching up to 50 artists per request. This keeps the
    # import UI responsive when the user imports their full top-50.
    #
    # In case Spotify rejects the batch endpoint for some auth configurations,
    # fall back to per-artist requests so the user can still import.
    try:
        payload = _spotify_api_get("/artists", token, {"ids": ",".join(spotify_ids)})
        items = payload.get("artists") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            raise HTTPException(502, "Spotify API request failed")
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (401, 403):
            items = []
            for spotify_id in spotify_ids:
                try:
                    items.append(_spotify_api_get(f"/artists/{spotify_id}", token))
                except (httpx.HTTPError, ValueError) as inner:
                    _provider_error(inner)
        else:
            _provider_error(exc)
    except (httpx.HTTPError, ValueError) as exc:
        _provider_error(exc)
    imported = _sync_artists(db, [item for item in items if isinstance(item, dict)])
    for artist in imported:
        db.execute("INSERT OR IGNORE INTO spotify_imported_artists(user_id,artist_id) VALUES (?,?)", (user["id"], str(artist.id)))
    return imported


@router.get("/spotify/recommendations", response_model=list[Artist])
def spotify_recommendations(festival_id: UUID | None = None, group_id: UUID | None = None, user=Depends(current_user), db=Depends(get_db)):
    # Match only this account's listening data, preserving the festival's internal
    # artist ID so saved preferences target the correct lineup artist.
    # Lineups are the published sets, plus the group's own when group_id is given.
    if group_id is not None:
        _group(db, group_id)
        _require_membership(db, group_id, user)
    data = _authorized_api_get(db, user["id"], "/me/top/artists", {"limit": 50, "time_range": "medium_term"})
    spotify_artists = data.get("items", [])
    _sync_artists(db, spotify_artists)
    by_id = {a["id"]: a for a in spotify_artists if a.get("id")}
    by_name = {a['name'].strip().casefold(): a for a in spotify_artists if a.get('name') and a.get('id')}
    sql = f"SELECT DISTINCT a.* FROM artists a JOIN performances p ON p.artist_id=a.id WHERE {visible('p')}"
    params = (str(group_id) if group_id else None,)
    if festival_id is not None:
        _festival(db, festival_id)
        sql += " AND p.festival_id=?"
        params += (str(festival_id),)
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
