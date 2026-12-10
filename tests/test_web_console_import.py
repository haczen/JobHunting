"""Console capture is validated via a platform heartbeat before vault persistence."""
from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from jobhunt import db, vault
from jobhunt.accounts import store
from jobhunt.web import create_app


def _client(tmp_path, monkeypatch, ok=True):
    key = vault.generate_key()
    monkeypatch.setenv("JH_KEY", key)

    def respond(request):
        if ok:
            return httpx.Response(200, json={"code": 0, "zpData": {"userId": 23}})
        return httpx.Response(401, json={"code": 401})

    transport = httpx.Client(transport=httpx.MockTransport(respond))
    path = tmp_path / "console.sqlite"
    return TestClient(create_app(path, vault_key=key, heartbeat_client=transport)), transport, key, path


def test_console_capture_verifies_then_encrypts(tmp_path, monkeypatch):
    client, transport, key, path = _client(tmp_path, monkeypatch)
    payload = {"platform": "zhipin", "alias": "主号", "capture": {
        "platform": "zhipin", "cookie": "wt2=SECRET_CONSOLE_SESSION", "storage": {}, "ua": "Test UA",
    }}
    with client:
        response = client.post("/api/accounts/console", json=payload)
        assert response.status_code == 201
        assert response.json()["status"] == "success"
        assert "SECRET_CONSOLE_SESSION" not in response.text
    with db.connect(str(path)) as conn:
        rows = store.list_accounts(conn, platform="zhipin")
        assert len(rows) == 1
        assert store.load_credential(conn, rows[0].id, key=key)["cookies"]["wt2"] == "SECRET_CONSOLE_SESSION"
    transport.close()


def test_console_invalid_session_does_not_create_account(tmp_path, monkeypatch):
    client, transport, _, path = _client(tmp_path, monkeypatch, ok=False)
    with client:
        response = client.post("/api/accounts/console", json={"platform": "zhipin", "capture": {
            "platform": "zhipin", "cookie": "wt2=SECRET_CONSOLE_SESSION", "storage": {}, "ua": "Test UA",
        }})
        assert response.status_code == 422
        assert "SECRET_CONSOLE_SESSION" not in response.text
    with db.connect(str(path)) as conn:
        assert store.list_accounts(conn) == []
    transport.close()


def test_console_rejects_platform_mismatch(tmp_path, monkeypatch):
    client, transport, _, path = _client(tmp_path, monkeypatch)
    with client:
        response = client.post("/api/accounts/console", json={"platform": "zhipin", "capture": {
            "platform": "yupao", "cookie": "wt2=SECRET_CONSOLE_SESSION", "storage": {}, "ua": "Test UA",
        }})
        assert response.status_code == 400
        assert "SECRET_CONSOLE_SESSION" not in response.text
    transport.close()
