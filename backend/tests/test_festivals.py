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
    as_user(client)
    created = client.post("/api/v1/festivals", json={"name": "Test Fest", "location": "Detroit", "start_date": "2027-06-01"})
    assert created.status_code == 200
    festival = created.json()
    assert client.get(f"/api/v1/festivals/{festival['id']}").json() == festival
    with transaction(db_path) as db:
        assert db.execute("SELECT name FROM festivals WHERE id=?", (festival["id"],)).fetchone()[0] == "Test Fest"
    assert any(row["id"] == festival["id"] for row in client.get("/api/v1/festivals").json())
    assert festival["timezone"] == "UTC"


def test_festival_timezone_is_stored_and_validated(client):
    as_user(client)
    created = client.post("/api/v1/festivals", json={"name": "West Fest", "timezone": "America/Los_Angeles"})
    assert created.status_code == 200
    assert client.get(f"/api/v1/festivals/{created.json()['id']}").json()["timezone"] == "America/Los_Angeles"
    assert client.post("/api/v1/festivals", json={"name": "Bad Fest", "timezone": "Mars/Olympus"}).status_code == 422


def test_performance_create_edit_delete_and_search(client, db_path):
    seed(db_path)
    as_user(client)
    festival, artist, stage = uid(10), uid(30), uid(20)
    created = client.post(f"/api/v1/festivals/{festival}/performances", json={"artist_id": artist, "stage_id": stage, "start_time": "2026-11-13T18:00:00Z", "end_time": "2026-11-13T19:00:00Z"})
    assert created.status_code == 200
    performance = created.json()
    with transaction(db_path) as db:
        artist_name = db.execute("SELECT name FROM artists WHERE id=?", (artist,)).fetchone()[0]
        stage_name = db.execute("SELECT name FROM stages WHERE id=?", (stage,)).fetchone()[0]
    assert (performance["artist_name"], performance["stage_name"]) == (artist_name, stage_name)
    results = client.get("/api/v1/performances/search?q=nOvA").json()
    assert len(results) >= 2
    assert all(result["artist_id"] == artist and result["artist_name"] == artist_name for result in results)
    listed = client.get(f"/api/v1/festivals/{festival}/performances").json()
    assert listed and all(item["artist_name"] and item["stage_name"] for item in listed)
    edited = client.patch(f"/api/v1/performances/{performance['id']}", json={"end_time": "2026-11-13T20:00:00Z"})
    assert edited.status_code == 200 and edited.json()["end_time"].startswith("2026-11-13T20:00:00")
    assert edited.json()["stage_name"] == stage_name
    with transaction(db_path) as db:
        assert db.execute("SELECT end_time FROM performances WHERE id=?", (performance["id"],)).fetchone()[0].startswith("2026-11-13T20:00:00")
    assert client.delete(f"/api/v1/performances/{performance['id']}").status_code == 200
    assert client.get(f"/api/v1/performances/{festival}/performances").json()


def test_performance_rejects_wrong_stage_and_missing_artist(client, db_path):
    seed(db_path)
    as_user(client)
    data = {"artist_id": uid(30), "stage_id": uid(20), "start_time": "2026-11-13T18:00:00Z", "end_time": "2026-11-13T19:00:00Z"}
    assert client.post(f"/api/v1/festivals/{uid(10)}/performances", json={**data, "stage_id": "00000000-0000-0000-0000-000000000999"}).status_code == 422
    assert client.post(f"/api/v1/festivals/{uid(10)}/performances", json={**data, "artist_id": "00000000-0000-0000-0000-000000000999"}).status_code == 404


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
        assert path == "/artists/1234567890123456789012"
        return {"id": "1234567890123456789012", "name": "Example Artist"}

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


@pytest.mark.parametrize("personal", [False, True])
def test_delete_scheduled_performance_returns_conflict(client, db_path, personal):
    seed(db_path)
    as_user(client)
    schedule_id, item_id = uid(900), uid(901)
    with transaction(db_path) as db:
        db.execute("INSERT INTO schedules VALUES (?,?,?,?,?,1)",
                   (schedule_id, uid(50), "Plan", uid(1), "2026-11-12T12:00:00+00:00"))
        db.execute("INSERT INTO schedule_items VALUES (?,?,?,?,?,?,?)",
                   (item_id, schedule_id, uid(40), uid(2) if personal else None, "performance",
                    "2026-11-12T14:00:00+00:00", "2026-11-12T15:00:00+00:00"))
    response = client.delete(f"/api/v1/performances/{uid(40)}")
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "409"
    with transaction(db_path) as db:
        assert db.execute("SELECT 1 FROM performances WHERE id=?", (uid(40),)).fetchone()
        assert db.execute("SELECT 1 FROM schedule_items WHERE id=?", (item_id,)).fetchone()
        db.execute("DELETE FROM schedule_items WHERE id=?", (item_id,))
    assert client.delete(f"/api/v1/performances/{uid(40)}").status_code == 200
    with transaction(db_path) as db:
        assert not db.execute("SELECT 1 FROM performances WHERE id=?", (uid(40),)).fetchone()
