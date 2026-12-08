def test_health(client):
    assert client.get("/api/v1/health").json() == {"status": "ok"}

def test_routes_unique(client):
    from backend.main import app
    pairs = [(method, r.path) for r in app.routes for method in getattr(r, "methods", [])]
    assert len(pairs) == len(set(pairs))
    assert len(client.get("/openapi.json").json()["paths"]) == 51
