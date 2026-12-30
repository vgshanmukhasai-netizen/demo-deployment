import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client(_local_env):
    from campus_ai.api import app

    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_info(client):
    body = client.get("/api/info").json()
    assert body["documents"] > 200
    assert body["llm_provider"] == "extractive"


def test_chat(client):
    r = client.post("/api/chat", json={"question": "library timings on sunday"})
    assert r.status_code == 200
    body = r.json()
    assert body["answer"]
    assert body["intent"] == "library"
    assert {"sources", "passages", "latency_ms"} <= body.keys()


def test_chat_validation(client):
    assert client.post("/api/chat", json={"question": ""}).status_code == 422
    assert client.post("/api/chat", json={"question": "x" * 2000}).status_code == 422


def test_ui_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Campus AI" in r.text
    assert r.headers["x-frame-options"] == "DENY"
