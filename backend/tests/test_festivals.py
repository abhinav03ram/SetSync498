from backend import festivals
from backend.database import transaction
from backend.dependencies import current_user
from backend.seed import seed, uid
import pytest
from urllib.parse import parse_qs, urlparse


@pytest.fixture(autouse=True)
def clear_dependency_overrides(client):
    client.app.dependency_overrides.clear()
    festivals._pending_oauth.clear()
    yield
    client.app.dependency_overrides.clear()
    festivals._pending_oauth.clear()


def as_user(client, user_id=1):
    client.app.dependency_overrides[current_user] = lambda: {"id": uid(user_id), "name": "Alex", "email": "alex@example.com"}


def test_routes_registered(client):
    paths = client.get("/openapi.json").json()["paths"]
    for route in festivals.router.routes:
        assert route.path in paths


def test_festival_create_read_and_persistence(client, db_path):
    seed(db_path)
    as_user(client)
    created = client.post("/api/v1/festivals", json={"name": "Test Fest", "location": "Detroit", "start_date": "2027-06-01"})
    assert created.status_code == 200
    festival = created.json()
    assert client.get(f"/api/v1/festivals/{festival['id']}").json() == festival
    with transaction(db_path) as db:
        assert db.execute("SELECT name FROM festivals WHERE id=?", (festival["id"],)).fetchone()[0] == "Test Fest"
    assert any(row["id"] == festival["id"] for row in client.get("/api/v1/festivals").json())
    assert festival["timezone"] == "UTC"


def test_festival_location_update_is_creator_only_and_preserves_omitted_location(client, db_path):
    seed(db_path)
    as_user(client)
    original = client.post("/api/v1/festivals", json={
        "name": "Test Fest", "location": "Legacy venue outside town", "start_date": "2027-06-01",
    }).json()
    path = f"/api/v1/festivals/{original['id']}"
    assert client.patch(path, json={}).json() == original
    as_user(client, 2)
    assert client.patch(path, json={"location": "Detroit, MI"}).status_code == 403
    assert client.get(path).json() == original
    as_user(client)
    updated = {**original, "location": "Detroit, MI"}
    assert client.patch(path, json={"location": updated["location"]}).json() == updated
    assert client.get(path).json() == updated


def test_festival_timezone_is_stored_and_validated(client, db_path):
    seed(db_path)
    as_user(client)
    created = client.post("/api/v1/festivals", json={"name": "West Fest", "timezone": "America/Los_Angeles"})
    assert created.status_code == 200
    assert client.get(f"/api/v1/festivals/{created.json()['id']}").json()["timezone"] == "America/Los_Angeles"
    assert client.post("/api/v1/festivals", json={"name": "Bad Fest", "timezone": "Mars/Olympus"}).status_code == 422


GROUP, OTHER_GROUP, EVE = uid(50), uid(51), 5
GRP = f"/api/v1/groups/{GROUP}"


def add_other_group(db_path):
    """Eve's group, going to the same seeded festival as Forest Crew."""
    with transaction(db_path) as db:
        db.execute("INSERT INTO users VALUES (?,?,?,?,?)", (uid(EVE), "Eve", "eve@example.com", "x", "2026-11-12T12:00:00+00:00"))
        db.execute("INSERT INTO groups VALUES (?,?,?,?,?)", (OTHER_GROUP, "Other Crew", uid(10), uid(EVE), "2026-11-12T12:00:00+00:00"))
        db.execute("INSERT INTO group_members VALUES (?,?,?)", (OTHER_GROUP, uid(EVE), "2026-11-12T12:00:00+00:00"))


def add_set(client, artist, stage, start, end, group=GROUP):
    return client.post(f"/api/v1/groups/{group}/performances", json={
        "artist_id": artist, "stage_id": stage, "start_time": f"2026-11-12T{start}:00Z", "end_time": f"2026-11-12T{end}:00Z"})


def test_artists_are_found_and_reused_by_name(client, db_path):
    seed(db_path)
    as_user(client)
    created = client.post("/api/v1/artists", json={"name": "Local DJ"}).json()
    assert client.post("/api/v1/artists", json={"name": "  local dj "}).json()["id"] == created["id"]
    assert client.post("/api/v1/artists", json={"name": "nova"}).json()["id"] == uid(30)
    assert client.post("/api/v1/artists", json={"name": "   "}).status_code == 422
    assert [a["name"] for a in client.get("/api/v1/artists", params={"q": "LOCAL"}).json()] == ["Local DJ"]
    # Exact and prefix matches come before matches inside the name.
    client.post("/api/v1/artists", json={"name": "Supernova"})
    assert [a["name"] for a in client.get("/api/v1/artists", params={"q": "nova"}).json()] == ["Nova", "Supernova"]
    assert client.get("/api/v1/artists", params={"q": "%"}).json() == []


def test_group_performance_is_private_to_its_group(client, db_path):
    seed(db_path)
    add_other_group(db_path)
    as_user(client)
    stage = client.post(f"{GRP}/stages", json={"name": "Side Tent"}).json()
    assert stage["group_id"] == GROUP and stage["created_by"] == uid(1)
    artist = client.post("/api/v1/artists", json={"name": "Local DJ"}).json()
    created = add_set(client, artist["id"], stage["id"], "14:00", "15:00")
    assert created.status_code == 200, created.text
    performance = created.json()
    assert (performance["artist_name"], performance["stage_name"]) == ("Local DJ", "Side Tent")
    assert (performance["group_id"], performance["created_by"]) == (GROUP, uid(1))

    assert performance["id"] in [p["id"] for p in client.get(f"{GRP}/performances").json()]
    assert "Side Tent" in [s["name"] for s in client.get(f"{GRP}/stages").json()]
    assert performance["id"] not in [p["id"] for p in client.get(f"/api/v1/festivals/{uid(10)}/performances").json()]
    assert client.get("/api/v1/performances/search", params={"q": "local"}).json() == []
    assert [p["id"] for p in client.get("/api/v1/performances/search", params={"q": "local", "group_id": GROUP}).json()] == [performance["id"]]

    # Another group at the same festival sees none of it and can't touch it.
    as_user(client, EVE)
    other = f"/api/v1/groups/{OTHER_GROUP}"
    assert performance["id"] not in [p["id"] for p in client.get(f"{other}/performances").json()]
    assert "Side Tent" not in [s["name"] for s in client.get(f"{other}/stages").json()]
    assert len(client.get(f"{other}/performances").json()) == 7
    assert client.patch(f"{other}/performances/{performance['id']}", json={"end_time": "2026-11-12T16:00:00Z"}).status_code == 404
    assert client.delete(f"{other}/stages/{stage['id']}").status_code == 404
    assert add_set(client, artist["id"], stage["id"], "20:00", "21:00", group=OTHER_GROUP).status_code == 422
    assert client.patch(f"{GRP}/performances/{performance['id']}", json={"end_time": "2026-11-12T16:00:00Z"}).status_code == 403
    assert client.get("/api/v1/performances/search", params={"q": "local", "group_id": GROUP}).status_code == 403
    with transaction(db_path) as db:
        from backend.scheduling_engine import load_scheduling_data
        assert performance["id"] not in [p["id"] for p in load_scheduling_data(db, OTHER_GROUP)["performances"]]
        assert performance["id"] in [p["id"] for p in load_scheduling_data(db, GROUP)["performances"]]

    # Any member of the owning group may edit or delete it.
    as_user(client, 2)
    edited = client.patch(f"{GRP}/performances/{performance['id']}", json={"end_time": "2026-11-12T15:30:00Z"})
    assert edited.status_code == 200 and edited.json()["end_time"].startswith("2026-11-12T15:30:00")
    assert client.delete(f"{GRP}/performances/{performance['id']}").status_code == 200
    assert performance["id"] not in [p["id"] for p in client.get(f"{GRP}/performances").json()]


def test_published_lineup_is_read_only(client, db_path):
    seed(db_path)
    as_user(client)
    for path in (f"{GRP}/performances/{uid(40)}", f"{GRP}/stages/{uid(20)}"):
        assert client.patch(path, json={}).status_code == 403
        assert client.delete(path).status_code == 403
    with transaction(db_path) as db:
        assert db.execute("SELECT 1 FROM performances WHERE id=?", (uid(40),)).fetchone()
        assert db.execute("SELECT name FROM stages WHERE id=?", (uid(20),)).fetchone()[0] == "Grove"


def test_group_performance_cannot_clash_on_a_stage_or_for_an_artist(client, db_path):
    seed(db_path)
    as_user(client)
    tent = client.post(f"{GRP}/stages", json={"name": "Tent"}).json()["id"]
    dj = client.post("/api/v1/artists", json={"name": "Local DJ"}).json()["id"]
    # Seeded: Nova plays Grove (uid 20) 14:00–15:00 UTC.
    clash = add_set(client, dj, uid(20), "14:30", "15:30")
    assert clash.status_code == 409 and "Grove already has Nova" in clash.json()["message"]
    clash = add_set(client, uid(30), tent, "14:30", "15:30")
    assert clash.status_code == 409 and "Nova is already playing Grove" in clash.json()["message"]
    # Back-to-back is fine; the group's own sets clash with each other too.
    assert add_set(client, dj, uid(20), "18:00", "19:00").status_code == 200
    assert add_set(client, dj, tent, "18:30", "19:30").status_code == 409
    assert add_set(client, dj, tent, "19:00", "20:00").status_code == 200
    assert add_set(client, dj, uid(999), "21:00", "22:00").status_code == 422
    assert add_set(client, uid(999), tent, "21:00", "22:00").status_code == 404
    assert add_set(client, dj, tent, "22:00", "21:00").status_code == 422


def test_editing_a_set_keeps_its_own_slot_and_moves_saved_plans(client, db_path):
    seed(db_path)
    as_user(client)
    tent = client.post(f"{GRP}/stages", json={"name": "Tent"}).json()["id"]
    dj = client.post("/api/v1/artists", json={"name": "Local DJ"}).json()["id"]
    performance = add_set(client, dj, tent, "18:00", "19:00").json()["id"]
    with transaction(db_path) as db:
        db.execute("INSERT INTO schedules (id, group_id, name, created_by, created_at, is_active) VALUES (?,?,?,?,?,1)", (uid(900), GROUP, "Plan", uid(1), "2026-11-12T12:00:00+00:00"))
        db.executemany("INSERT INTO schedule_items (id, schedule_id, performance_id, user_id, item_type, start_time, end_time) VALUES (?,?,?,?,?,?,?)", [
            (uid(901), uid(900), performance, None, "performance", "2026-11-12T18:00:00+00:00", "2026-11-12T19:00:00+00:00"),
            (uid(902), uid(900), performance, uid(2), "performance", "2026-11-12T18:00:00+00:00", "2026-11-12T18:20:00+00:00")])
    moved = client.patch(f"{GRP}/performances/{performance}", json={"start_time": "2026-11-12T18:30:00Z", "end_time": "2026-11-12T19:45:00Z"})
    assert moved.status_code == 200, moved.text
    agenda = f"{GRP}/schedules/{uid(900)}"
    assert client.get(agenda).json()["revision"] == 1
    assert client.patch(agenda + "/agenda", json={"expected_revision": 0, "items": []}).status_code == 409
    with transaction(db_path) as db:
        whole = db.execute("SELECT start_time, end_time FROM schedule_items WHERE id=?", (uid(901),)).fetchone()
        assert (whole["start_time"][:16], whole["end_time"][:16]) == ("2026-11-12T18:30", "2026-11-12T19:45")
        # The first 20 minutes no longer exist, so that partial visit is dropped.
        assert db.execute("SELECT 1 FROM schedule_items WHERE id=?", (uid(902),)).fetchone() is None
    assert client.delete(f"{GRP}/performances/{performance}").status_code == 200
    assert client.get(agenda).json()["revision"] == 2
    with transaction(db_path) as db:
        assert db.execute("SELECT 1 FROM schedule_items WHERE id=?", (uid(901),)).fetchone() is None


def test_group_stage_names_and_deletion(client, db_path):
    seed(db_path)
    as_user(client)
    assert client.post(f"{GRP}/stages", json={"name": " grove "}).status_code == 409
    stage = client.post(f"{GRP}/stages", json={"name": "Tent", "location": "North field"}).json()
    renamed = client.patch(f"{GRP}/stages/{stage['id']}", json={"name": "Big Tent"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Big Tent" and renamed.json()["location"] == "North field"
    assert client.patch(f"{GRP}/stages/{stage['id']}", json={"name": "Canopy"}).status_code == 409
    dj = client.post("/api/v1/artists", json={"name": "Local DJ"}).json()["id"]
    performance = add_set(client, dj, stage["id"], "18:00", "19:00").json()["id"]
    blocked = client.delete(f"{GRP}/stages/{stage['id']}")
    assert blocked.status_code == 409 and "1 performance" in blocked.json()["message"]
    client.delete(f"{GRP}/performances/{performance}")
    assert client.delete(f"{GRP}/stages/{stage['id']}").status_code == 200
    assert "Big Tent" not in [s["name"] for s in client.get(f"{GRP}/stages").json()]


def test_preference_upsert_delete_is_user_scoped_and_membership_checked(client, db_path):
    seed(db_path)
    as_user(client)
    url = f"/api/v1/groups/{uid(50)}/preferences/{uid(30)}"
    first = client.put(url, json={"priority": "must_see"}).json()
    second = client.put(url, json={"priority": "skip"}).json()
    assert first["id"] == second["id"] and second["priority"] == "skip"
    assert len(client.get(f"/api/v1/groups/{uid(50)}/preferences").json()) == 7
    client.app.dependency_overrides[current_user] = lambda: {"id": uid(4), "name": "Daniel", "email": "daniel@example.com"}
    other_user_preferences = client.get(f"/api/v1/groups/{uid(50)}/preferences").json()
    assert all(p["user_id"] == uid(4) for p in other_user_preferences)
    assert client.delete(url).status_code == 200
    client.app.dependency_overrides[current_user] = lambda: {"id": uid(1), "name": "Alex", "email": "alex@example.com"}
    assert any(p["id"] == first["id"] for p in client.get(f"/api/v1/groups/{uid(50)}/preferences").json())
    client.app.dependency_overrides[current_user] = lambda: {"id": uid(999), "name": "Nobody", "email": "nobody@example.com"}
    assert client.get(f"/api/v1/groups/{uid(50)}/preferences").status_code == 403


def test_preferences_require_artist_on_group_festival(client, db_path):
    seed(db_path)
    as_user(client)
    with transaction(db_path) as db:
        db.execute("INSERT INTO artists VALUES (?,?,?)", (uid(99), "Off Lineup", None))
    assert client.put(f"/api/v1/groups/{uid(50)}/preferences/{uid(99)}", json={"priority": "interested"}).status_code == 422


def test_spotify_pkce_callback_state_and_encrypted_token_storage(client, db_path, monkeypatch):
    seed(db_path)
    as_user(client)
    connect = client.get("/api/v1/spotify/connect")
    assert connect.status_code == 200
    query = parse_qs(urlparse(connect.json()["authorization_url"]).query)
    assert query["client_id"] == [festivals.SPOTIFY_CLIENT_ID]
    assert query["redirect_uri"] == [festivals.SPOTIFY_REDIRECT_URI]
    assert query["scope"] == ["user-top-read"]
    assert query["code_challenge_method"] == ["S256"]
    assert len(query["code_challenge"][0]) == 43
    state = query["state"][0]
    monkeypatch.setattr(festivals, "_spotify_token_request", lambda payload: {"access_token": "access-secret", "refresh_token": "refresh-secret", "expires_in": 3600, "scope": "user-top-read"})
    callback = client.get("/api/v1/spotify/callback", params={"code": "one-time-code", "state": state})
    assert callback.status_code == 200
    with transaction(db_path) as db:
        saved = db.execute("SELECT token_data FROM spotify_connections WHERE user_id=?", (uid(1),)).fetchone()[0]
    assert "access-secret" not in saved and "refresh-secret" not in saved
    assert client.get("/api/v1/spotify/callback", params={"code": "reuse", "state": state}).status_code == 400

    def api_get(path, access_token, params=None):
        assert access_token == "access-secret"
        if path == "/me/top/artists":
            return {"items": [{"id": "1234567890123456789012", "name": "Example Artist"}]}
        assert path == "/artists"
        assert params == {"ids": "1234567890123456789012"}
        return {"artists": [{"id": "1234567890123456789012", "name": "Example Artist"}]}

    monkeypatch.setattr(festivals, "_spotify_api_get", api_get)
    top = client.get("/api/v1/spotify/artists")
    assert top.status_code == 200 and top.json()[0]["spotify_id"] == "1234567890123456789012"
    imported = client.post("/api/v1/spotify/import", json={"artist_ids": ["1234567890123456789012"]})
    assert imported.status_code == 200 and imported.json()[0]["name"] == "Example Artist"
    with transaction(db_path) as db:
        assert db.execute("SELECT count(*) FROM artists WHERE spotify_id=?", ("1234567890123456789012",)).fetchone()[0] == 1


def test_spotify_state_denial_and_missing_connection(client):
    as_user(client)
    assert client.get("/api/v1/spotify/artists").status_code == 409
    connect = client.get("/api/v1/spotify/connect").json()
    state = parse_qs(urlparse(connect["authorization_url"]).query)["state"][0]
    assert client.get("/api/v1/spotify/callback", params={"error": "access_denied", "state": state}).status_code == 400
    assert client.get("/api/v1/spotify/callback", params={"code": "x", "state": state}).status_code == 400


def test_expired_spotify_access_token_refreshes_and_persists(client, db_path, monkeypatch):
    seed(db_path)
    as_user(client)
    with transaction(db_path) as db:
        festivals._store_tokens(db, uid(1), {"access_token": "old-access", "refresh_token": "long-lived-refresh", "expires_at": 0, "scope": "user-top-read"})
    refresh_calls = []

    def refresh(payload):
        refresh_calls.append(payload)
        return {"access_token": "new-access", "expires_in": 3600}

    monkeypatch.setattr(festivals, "_spotify_token_request", refresh)
    monkeypatch.setattr(festivals, "_spotify_api_get", lambda path, access_token, params=None: {"items": []} if access_token == "new-access" else {})
    response = client.get("/api/v1/spotify/artists")
    assert response.status_code == 200 and response.json() == []
    assert refresh_calls == [{"client_id": festivals.SPOTIFY_CLIENT_ID, "grant_type": "refresh_token", "refresh_token": "long-lived-refresh"}]
    with transaction(db_path) as db:
        tokens = festivals._read_tokens(db, uid(1))
    assert tokens["access_token"] == "new-access"
    assert tokens["refresh_token"] == "long-lived-refresh"


def test_recommendations_match_spotify_taste_to_festival_lineup(client, db_path, monkeypatch):
    seed(db_path)
    as_user(client)
    with transaction(db_path) as db:
        festivals._store_tokens(db, uid(1), {"access_token": "access-secret", "refresh_token": "refresh-secret", "expires_at": 9999999999, "scope": "user-top-read"})
    monkeypatch.setattr(festivals, "_spotify_api_get", lambda path, access_token, params=None: {"items": [{"id": "1111111111111111111111", "name": "Nova"}, {"id": "2222222222222222222222", "name": "Not On Lineup"}]})
    recommendations = client.get("/api/v1/spotify/recommendations")
    assert recommendations.status_code == 200
    assert [artist["name"] for artist in recommendations.json()] == ["Nova"]
    assert recommendations.json()[0]["spotify_id"] == "1111111111111111111111"


def test_feature_routes_require_authentication(client):
    assert client.get("/api/v1/festivals").status_code == 401
