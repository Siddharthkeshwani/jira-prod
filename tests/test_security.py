import json
from contextlib import contextmanager
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

import ai
import app as workboard
import security

BOARD = {"revision": 0, "members": [], "tasks": []}
LOGIN = {"email": "person@example.com", "password": "test-password"}


@pytest.fixture
def protected_app(monkeypatch):
    monkeypatch.setattr(workboard, "SETTINGS", {
        "SUPABASE_URL": "https://example.supabase.co", "SUPABASE_PUBLISHABLE_KEY": "test-key",
        "GROQ_API_KEY": "mock-groq-key", "RATE_LIMIT_PER_MIN": "60",
    })
    monkeypatch.setattr(workboard, "health_result", None)
    store = security.Guard(None)
    monkeypatch.setattr(workboard, "request_guard", lambda: store)
    user = {
        "id": str(uuid4()), "app_metadata": {"workboard_role": "editor"},
        "user_metadata": {"workboard_role": "admin"},
    }

    def supabase(settings, method, path, token=None, **kwargs):
        if path == "token":
            assert kwargs["params"] == {"grant_type": "password"}
            return {"access_token": "verified-token", "expires_in": 3600}
        assert (method, path, token) == ("GET", "user", "verified-token")
        return user

    monkeypatch.setattr(security, "supabase_call", supabase)
    monkeypatch.setattr(workboard, "supabase_call", supabase)
    with TestClient(workboard.app, base_url="http://127.0.0.1") as client:
        yield client, user, store


def test_login_roles_and_origin(protected_app):
    client, user, _ = protected_app
    assert client.get("/api/board").status_code == 401
    assert client.post("/api/auth/login", json=LOGIN, headers={"Origin": "https://other.example"}).status_code == 403
    response = client.post("/api/auth/login", json=LOGIN, headers={"Origin": "http://127.0.0.1"})
    assert response.json()["role"] == "editor"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "secure" not in cookie
    assert "access_token" not in response.json()
    assert client.get("/api/auth/session").status_code == 200
    user["app_metadata"]["workboard_role"] = "viewer"
    assert client.put("/api/board", json=BOARD, headers={"Idempotency-Key": "viewer-test"}).status_code == 403
    assert client.post("/api/drafts", json={"problem": "Test"}, headers={"Idempotency-Key": "viewer-test"}).status_code == 403
    user["app_metadata"] = {}
    assert client.get("/api/board").status_code == 403
    assert client.post("/api/auth/logout").status_code == 204
    assert client.get("/api/auth/session").status_code == 401


def test_hosted_login_cookie_is_secure(protected_app):
    with TestClient(workboard.app, base_url="https://board.example.com") as client:
        response = client.post("/api/auth/login", json=LOGIN, headers={"Origin": "https://board.example.com"})
        assert response.status_code == 200
        assert "; Secure" in response.headers["set-cookie"]
        assert client.get("/api/auth/session").status_code == 200


def test_idempotency_replays_and_rate_limits_per_user(protected_app, monkeypatch):
    client, user, _ = protected_app
    save = Mock(return_value={**BOARD, "revision": 1})
    monkeypatch.setattr(workboard, "persist_board", save)
    monkeypatch.setitem(workboard.SETTINGS, "RATE_LIMIT_PER_MIN", "4")
    headers = {"Authorization": "Bearer verified-token", "Idempotency-Key": "board-test"}
    assert client.put("/api/board", json=BOARD, headers=headers).json()["revision"] == 1
    assert client.put("/api/board", json=BOARD, headers=headers).json()["revision"] == 1
    assert client.put("/api/board", json={**BOARD, "revision": 1}, headers=headers).status_code == 409
    assert client.put("/api/board", json=BOARD, headers={"Authorization": "Bearer verified-token"}).status_code == 400
    assert client.put("/api/board", json=BOARD, headers=headers).status_code == 429
    save.assert_called_once()
    user["id"] = str(uuid4())
    assert client.put("/api/board", json=BOARD, headers=headers).status_code == 200
    assert save.call_count == 2


def test_draft_masks_pii_before_groq_and_in_its_reply(protected_app, monkeypatch):
    client, _, _ = protected_app
    email, phone, key = "person@example.com", "+1 (212) 555-0182", "gsk_examplekey0123456789"
    problem = f"Contact {email} at {phone}. API key: {key}"
    result = {"summary": problem, "subtasks": [{"title": "Check", "description": problem}]}
    send = Mock(return_value=httpx.Response(200, request=httpx.Request("POST", ai.GROQ_URL), json={
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(result)}}],
    }))
    monkeypatch.setattr(ai.httpx, "post", send)
    headers = {"Authorization": "Bearer verified-token", "Idempotency-Key": "masked-draft"}
    response = client.post("/api/drafts", json={"problem": problem}, headers=headers)
    assert response.status_code == 200
    sent = send.call_args.kwargs["json"]["messages"][1]["content"]
    for value in (email, phone, key):
        assert value not in sent and value not in response.text
    for marker in ("[EMAIL]", "[PHONE]", "[API KEY]"):
        assert marker in sent and marker in response.text
    assert client.post("/api/drafts", json={"problem": problem}, headers=headers).json() == response.json()
    send.assert_called_once()


def test_health_checks_db_and_model(protected_app, monkeypatch):
    client, _, _ = protected_app
    cursor = Mock()
    cursor.fetchone.return_value = {"ready": 1}
    @contextmanager
    def check_db():
        yield cursor

    monkeypatch.setattr(workboard, "board_cursor", check_db)
    probe = Mock(side_effect=[True, False])
    monkeypatch.setattr(workboard, "groq_ready", probe)
    assert client.get("/api/health").json() == {"status": "ok", "db": "ok", "ai": "ok"}
    assert client.get("/api/health").status_code == 200
    cursor.execute.assert_called_once()
    monkeypatch.setattr(workboard, "health_result", None)
    degraded = client.get("/api/health")
    assert degraded.status_code == 503
    assert degraded.json() == {"status": "unavailable", "db": "ok", "ai": "unavailable"}
