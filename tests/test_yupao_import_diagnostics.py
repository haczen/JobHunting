"""Yupao business failures expose actionable codes without echoing credentials."""
from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from jobhunt import vault
from jobhunt.web import create_app


def test_yupao_expired_token_gives_explicit_401_message(tmp_path, monkeypatch):
    key = vault.generate_key()
    monkeypatch.setenv("JH_KEY", key)
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"code": 401, "message": "expired", "data": None})
    ))
    with TestClient(create_app(tmp_path / "yupao.sqlite", vault_key=key, heartbeat_client=client)) as web:
        resp = web.post("/api/accounts/console", json={"platform": "yupao", "capture": {
            "platform": "yupao", "cookie": "TOKEN=TEST_TOKEN_VALUE", "storage": {}, "ua": "test-ua",
        }})
        assert resp.status_code == 422
        assert "业务码 401" in resp.json()["message"]
        assert "重新登录" in resp.json()["message"]
        assert "TEST_TOKEN_VALUE" not in resp.text
    client.close()


def test_yupao_missing_dynamic_fields_gives_explicit_400_message(tmp_path, monkeypatch):
    key = vault.generate_key()
    monkeypatch.setenv("JH_KEY", key)
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"code": 400, "message": "bad request", "data": None})
    ))
    with TestClient(create_app(tmp_path / "yupao.sqlite", vault_key=key, heartbeat_client=client)) as web:
        resp = web.post("/api/accounts/console", json={"platform": "yupao", "capture": {
            "platform": "yupao", "cookie": "TOKEN=TEST_TOKEN_VALUE", "storage": {}, "ua": "test-ua",
        }})
        assert resp.status_code == 422
        assert "业务码 400" in resp.json()["message"]
        assert "签名" in resp.json()["message"]
        assert "TEST_TOKEN_VALUE" not in resp.text
    client.close()
