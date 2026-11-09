import pytest
from backend import scheduling

def test_routes_registered(client):
    paths = client.get("/openapi.json").json()["paths"]
    for route in scheduling.router.routes:
        assert route.path in paths

def test_placeholder(client):
    response = client.get("/api/v1/groups/00000000-0000-0000-0000-000000000050/schedules")
    assert response.status_code == 501
    assert set(response.json()) == {"code", "message"}

@pytest.mark.skip(reason="Agent 4 must implement feature acceptance tests")
def test_feature_acceptance_pending():
    pass
