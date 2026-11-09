import pytest
from backend import festivals

def test_routes_registered(client):
    paths = client.get("/openapi.json").json()["paths"]
    for route in festivals.router.routes:
        assert route.path in paths

def test_placeholder(client):
    response = client.get("/api/v1/festivals")
    assert response.status_code == 501
    assert set(response.json()) == {"code", "message"}

@pytest.mark.skip(reason="Agent 3 must implement feature acceptance tests")
def test_feature_acceptance_pending():
    pass
