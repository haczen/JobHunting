"""Credential imports must verify a live session before reporting an active account."""
from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from jobhunt import db, vault
from jobhunt.accounts import store
from jobhunt.web import create_app


def _app(tmp_path, monkeypatch, handler):
    key = vault.generate_key()
    monkeypatch.setenv("JH_KEY", key)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    path = tmp_path / "verified.sqlite"
    return TestClient(create_app(path, vault_key=key, heartbeat_client=client)), path, key, client


def test_job51_missing_headers_reports_field_names_not_values(tmp_path, monkeypatch):
    web, path, _, transport = _app(tmp_path, monkeypatch, lambda req: httpx.Response(401, json={"status": "110011"}))
    with web:
        response = web.post("/api/accounts/console", json={"platform": "job51", "capture": {
            "platform": "job51", "cookie": "51job=SECRET_CAPTURE_VALUE", "storage": {}, "ua": "test-ua",
        }})
        assert response.status_code == 422
        payload = response.json()
        assert payload["status"] == "not_verified"
        assert payload["missing_fields"] == ["user-token", "account-id", "uuid"]
        assert "SECRET_CAPTURE_VALUE" not in response.text
    with db.connect(str(path)) as conn:
        assert store.list_accounts(conn) == []
    transport.close()


def test_job51_storage_token_and_accountid_are_mapped_automatically(tmp_path, monkeypatch):
    def handler(request):
        assert request.headers["user-token"] == "SECRET_STORAGE_TOKEN"
        assert request.headers["account-id"] == "acct-from-storage"
        assert request.headers["uuid"] == "device-from-storage"
        return httpx.Response(200, json={"status": "1", "resultbody": {"pureMobilePhone": "masked"}})

    web, path, key, transport = _app(tmp_path, monkeypatch, handler)
    with web:
        response = web.post("/api/accounts/console", json={"platform": "job51", "alias": "51主号", "capture": {
            "platform": "job51", "cookie": "", "storage": {
                "token": "SECRET_STORAGE_TOKEN", "accountId": "acct-from-storage", "uuid": "device-from-storage"
            }, "ua": "test-ua",
        }})
        assert response.status_code == 201, response.text
        assert "SECRET_STORAGE_TOKEN" not in response.text
    with db.connect(str(path)) as conn:
        accounts = store.list_accounts(conn)
        assert len(accounts) == 1 and accounts[0].status == "active"
        cred = store.load_credential(conn, accounts[0].id, key=key)
        assert cred["headers"]["user-token"] == "SECRET_STORAGE_TOKEN"
        assert cred["headers"]["account-id"] == "acct-from-storage"
    transport.close()


def test_console_extra_headers_complete_and_heartbeat_verified(tmp_path, monkeypatch):
    def handler(request):
        assert request.headers["user-token"] == "SECRET_USER_TOKEN"
        assert request.headers["account-id"] == "acct-1"
        assert len(request.headers["sign"]) == 64
        return httpx.Response(200, json={"status": "1", "resultbody": {"pureMobilePhone": "masked"}})

    web, path, key, transport = _app(tmp_path, monkeypatch, handler)
    with web:
        response = web.post("/api/accounts/console", json={"platform": "job51", "alias": "51主号", "capture": {
            "platform": "job51", "cookie": "", "storage": {}, "ua": "test-ua",
        }, "headers": {"user-token": "SECRET_USER_TOKEN", "account-id": "acct-1", "uuid": "device-1"}})
        assert response.status_code == 201, response.text
        assert "SECRET_USER_TOKEN" not in response.text
    with db.connect(str(path)) as conn:
        accounts = store.list_accounts(conn)
        assert len(accounts) == 1 and accounts[0].status == "active"
        credential = store.load_credential(conn, accounts[0].id, key=key)
        assert credential["headers"]["user-token"] == "SECRET_USER_TOKEN"
    transport.close()


def test_manual_import_rejects_unverified_session(tmp_path, monkeypatch):
    web, path, _, transport = _app(tmp_path, monkeypatch, lambda req: httpx.Response(401, json={"code": 401}))
    with web:
        response = web.post("/api/accounts", json={"platform": "zhipin", "cookie": "wt2=SECRET_COOKIE_VALUE"})
        assert response.status_code == 422
        assert response.json()["status"] == "not_verified"
        assert "SECRET_COOKIE_VALUE" not in response.text
    with db.connect(str(path)) as conn:
        assert store.list_accounts(conn) == []
    transport.close()
