"""Yupao Cookie TOKEN is also required as the authenticated token request header."""
from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from jobhunt import db, vault
from jobhunt.accounts import store
from jobhunt.accounts.importer import complete_login_headers, import_credential
from jobhunt.web import create_app


FAKE_TOKEN = "test_yupao_token_123"


def test_cookie_token_is_promoted_to_header_without_mutating_input():
    cred = import_credential("yupao", cookie=f"TOKEN={FAKE_TOKEN}; USERID=100; ROLE=2")
    result = complete_login_headers("yupao", cred)
    assert result["headers"]["token"] == FAKE_TOKEN
    assert "token" not in cred["headers"]
    assert result["cookies"]["TOKEN"] == FAKE_TOKEN


def test_explicit_token_header_takes_priority_over_cookie():
    cred = import_credential("yupao", cookie="TOKEN=old-token", headers={"token": "current-token"})
    assert complete_login_headers("yupao", cred)["headers"]["token"] == "current-token"


def test_yupao_console_cookie_only_is_verified_before_save(tmp_path, monkeypatch):
    key = vault.generate_key()
    monkeypatch.setenv("JH_KEY", key)

    def heartbeat(req):
        assert req.headers.get("token") == FAKE_TOKEN
        return httpx.Response(200, json={"code": 0, "data": {"userBaseObj": {"userId": 100}}})

    transport = httpx.Client(transport=httpx.MockTransport(heartbeat))
    path = tmp_path / "yupao.sqlite"
    with TestClient(create_app(path, vault_key=key, heartbeat_client=transport)) as web:
        response = web.post("/api/accounts/console", json={"platform": "yupao", "capture": {
            "platform": "yupao", "cookie": f"TOKEN={FAKE_TOKEN}; USERID=100; ROLE=2",
            "storage": {}, "ua": "test-ua",
        }})
        assert response.status_code == 201, response.text
        assert FAKE_TOKEN not in response.text
    with db.connect(str(path)) as conn:
        accounts = store.list_accounts(conn)
        assert len(accounts) == 1 and accounts[0].status == "active"
        credential = store.load_credential(conn, accounts[0].id, key=key)
        assert credential["headers"]["token"] == FAKE_TOKEN
    transport.close()
