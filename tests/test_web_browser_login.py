"""Obscura login endpoints: isolated session, manual interaction, encrypted capture."""
from __future__ import annotations

import json

import httpx
from fastapi.testclient import TestClient

from jobhunt import db, vault
from jobhunt.accounts import store
from jobhunt.web import create_app


SECRET_COOKIE = "BROWSER_SESSION_COOKIE_SECRET"


class FakeBrowserManager:
    def __init__(self) -> None:
        self.closed: list[str] = []
        self.actions: list[tuple[str, dict]] = []

    def health(self) -> dict:
        return {"available": True, "engine": "obscura"}

    def start(self, platform: str) -> dict:
        return {"session_id": "session-test-id", "platform": platform, "status": "pending",
                "expires_at": 1000, "viewport": {"width": 1280, "height": 900}}

    def snapshot(self, session_id: str) -> dict:
        return {"session_id": session_id, "status": "pending", "image": "data:image/png;base64,cG5n",
                "width": 1280, "height": 900}

    def interact(self, session_id: str, action: dict) -> dict:
        self.actions.append((session_id, action))
        return {"ok": True}

    def capture(self, session_id: str) -> dict:
        return {"cookies": {"wt2": SECRET_COOKIE}, "headers": {}, "url_params": {},
                "usertoken": "", "ua": "fake-browser", "proxy": ""}

    def close(self, session_id: str) -> None:
        self.closed.append(session_id)


def _app(tmp_path, monkeypatch):
    key = vault.generate_key()
    monkeypatch.setenv("JH_KEY", key)

    def heartbeat(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 0, "message": "Success", "zpData": {"userId": 123}})

    manager = FakeBrowserManager()
    client = httpx.Client(transport=httpx.MockTransport(heartbeat))
    app = create_app(str(tmp_path / "browser-login.sqlite"), browser_login_manager=manager,
                     heartbeat_client=client, vault_key=key)
    return app, manager, client, key


def _assert_secret_free(resp) -> None:
    text = resp.text
    assert SECRET_COOKIE not in text
    for field in ("cred_blob", '"cookies"', '"cookie"', '"credential"'):
        assert field not in text


def test_browser_health_start_and_snapshot(tmp_path, monkeypatch):
    app, manager, client, _ = _app(tmp_path, monkeypatch)
    with TestClient(app) as web:
        assert web.get("/api/accounts/browser-login/health").json()["available"] is True
        started = web.post("/api/accounts/browser-login/start", json={"platform": "zhipin", "alias": "main"})
        assert started.status_code == 200
        assert started.json()["session_id"] == "session-test-id"
        snap = web.get("/api/accounts/browser-login/session-test-id/snapshot")
        assert snap.status_code == 200 and snap.json()["image"].startswith("data:image/png")
        _assert_secret_free(snap)
    client.close()


def test_browser_interaction_is_forwarded_without_logging(tmp_path, monkeypatch):
    app, manager, client, _ = _app(tmp_path, monkeypatch)
    with TestClient(app) as web:
        web.post("/api/accounts/browser-login/start", json={"platform": "zhipin"})
        text = "UserTypedPassword-NotForLogs"
        resp = web.post("/api/accounts/browser-login/session-test-id/interact", json={"text": {"text": text}})
        assert resp.status_code == 200 and resp.json() == {"ok": True}
        assert manager.actions == [("session-test-id", {"text": {"text": text}})]
        _assert_secret_free(resp)
    client.close()


def test_browser_finish_verifies_and_encrypts_session(tmp_path, monkeypatch):
    app, manager, client, key = _app(tmp_path, monkeypatch)
    db_path = str(tmp_path / "browser-login.sqlite")
    with TestClient(app) as web:
        web.post("/api/accounts/browser-login/start", json={"platform": "zhipin", "alias": "boss-main"})
        resp = web.post("/api/accounts/browser-login/session-test-id/finish", json={})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["status"] == "success"
        assert body["account"]["alias"] == "boss-main"
        assert body["heartbeat"]["ok"] is True
        _assert_secret_free(resp)

    conn = db.connect(db_path)
    try:
        accounts = store.list_accounts(conn, platform="zhipin")
        assert len(accounts) == 1
        credential = store.load_credential(conn, accounts[0].id, key=key)
        assert credential["cookies"]["wt2"] == SECRET_COOKIE
    finally:
        conn.close()
    assert manager.closed == ["session-test-id"]
    client.close()


def test_unverified_browser_session_is_not_saved_and_remains_open(tmp_path, monkeypatch):
    app, manager, client, _ = _app(tmp_path, monkeypatch)
    # Override the heartbeat client only for this app manager instance.
    app.state.heartbeat_client.close()
    app.state.heartbeat_client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"code": 1001, "message": "not logged in"})
    ))
    db_path = str(tmp_path / "browser-login.sqlite")
    with TestClient(app) as web:
        web.post("/api/accounts/browser-login/start", json={"platform": "zhipin"})
        resp = web.post("/api/accounts/browser-login/session-test-id/finish", json={})
        assert resp.status_code == 200
        assert resp.json()["status"] == "not_verified"
        _assert_secret_free(resp)
    conn = db.connect(db_path)
    try:
        assert store.list_accounts(conn) == []
    finally:
        conn.close()
    assert manager.closed == []
    app.state.heartbeat_client.close()
    client.close()


def test_cancel_closes_only_browser_session(tmp_path, monkeypatch):
    app, manager, client, _ = _app(tmp_path, monkeypatch)
    with TestClient(app) as web:
        web.post("/api/accounts/browser-login/start", json={"platform": "zhipin"})
        resp = web.post("/api/accounts/browser-login/session-test-id/cancel")
        assert resp.status_code == 204
        assert manager.closed == ["session-test-id"]
        assert web.get("/api/accounts/browser-login/session-test-id/snapshot").status_code == 404
    client.close()
