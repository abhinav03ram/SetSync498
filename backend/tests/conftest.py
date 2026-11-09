import pytest
from fastapi.testclient import TestClient
from backend import config
from backend.main import app
from backend.database import initialize

@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "test.db"
    monkeypatch.setattr(config, "DATABASE_PATH", path)
    monkeypatch.setattr(config, "TOKEN_SECRET", "test-secret-" * 4)
    initialize(path)
    return path

@pytest.fixture
def client(db_path):
    with TestClient(app) as client:
        yield client
