import pytest
from backend import ai

def test_routes_registered(client):
    paths = client.get("/openapi.json").json()["paths"]
    for route in ai.router.routes:
        assert route.path in paths

def test_placeholder(client):
    response = client.get("/api/v1/groups/00000000-0000-0000-0000-000000000050/constraints")
    assert response.status_code == 501
    assert set(response.json()) == {"code", "message"}

@pytest.mark.skip(reason="Agent 5 must implement feature acceptance tests")
def test_feature_acceptance_pending():
    pass
