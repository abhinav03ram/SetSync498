from backend import festivals
from backend.database import transaction
from backend.dependencies import current_user
from backend.seed import seed, uid
import pytest


@pytest.fixture(autouse=True)
def clear_dependency_overrides(client):
    client.app.dependency_overrides.clear()
    yield
    client.app.dependency_overrides.clear()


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


def test_performance_create_edit_delete_and_search(client, db_path):
    seed(db_path)
    as_user(client)
    festival, artist, stage = uid(10), uid(30), uid(20)
    created = client.post(f"/api/v1/festivals/{festival}/performances", json={"artist_id": artist, "stage_id": stage, "start_time": "2026-11-13T18:00:00Z", "end_time": "2026-11-13T19:00:00Z"})
    assert created.status_code == 200
    performance = created.json()
    results = client.get("/api/v1/performances/search?q=nOvA").json()
    assert len(results) >= 2
    assert all(result["artist_id"] == artist for result in results)
    edited = client.patch(f"/api/v1/performances/{performance['id']}", json={"end_time": "2026-11-13T20:00:00Z"})
    assert edited.status_code == 200 and edited.json()["end_time"].startswith("2026-11-13T20:00:00")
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


def test_spotify_fails_closed_and_callback_errors_are_explicit(client):
    as_user(client)
    assert client.get("/api/v1/spotify/connect").status_code == 503
    assert client.get("/api/v1/spotify/artists").status_code == 503
    assert client.post("/api/v1/spotify/import", json={"artist_ids": ["abc"]}).status_code == 503
    assert client.get("/api/v1/spotify/callback", params={"code": "abc", "state": "bad"}).status_code == 400
    assert client.get("/api/v1/spotify/callback", params={"error": "access_denied"}).status_code == 400


def test_recommendations_are_unavailable_without_spotify_data(client):
    as_user(client)
    assert client.get("/api/v1/spotify/recommendations").status_code == 503


def test_feature_routes_require_authentication(client):
    assert client.get("/api/v1/festivals").status_code == 401
