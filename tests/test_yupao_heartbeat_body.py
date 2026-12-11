"""Yupao userCenter expects the authenticated JWT in both header and JSON body."""
from __future__ import annotations

import httpx

from jobhunt import db, vault
from jobhunt.accounts import keepalive, store


def test_yupao_token_is_sent_in_header_and_body():
    key = vault.generate_key()
    conn = db.connect(":memory:")
    account_id = store.add_account(conn, "yupao", credential={
        "cookies": {"TOKEN": "fake-jwt-value"},
        "headers": {"token": "fake-jwt-value", "deviceId": "cached-device"},
    }, key=key)

    def handler(request):
        assert request.headers["token"] == "fake-jwt-value"
        assert request.content == b'{"token":"fake-jwt-value"}'
        return httpx.Response(200, json={"code": 0, "data": {"userBaseObj": {"userId": 1}}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        result = keepalive.run_heartbeat(conn, account_id, client=client, key=key)
        assert result.ok is True
    finally:
        client.close()
        conn.close()


def test_yupao_business_code_is_reported_without_response_secrets():
    key = vault.generate_key()
    conn = db.connect(":memory:")
    account_id = store.add_account(conn, "yupao", credential={"headers": {"token": "fake-jwt-value"}}, key=key)
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"code": 40123, "message": "fake-jwt-value", "data": None})
    ))
    try:
        result = keepalive.run_heartbeat(conn, account_id, client=client, key=key)
        assert result.ok is False
        assert "40123" in result.note
        assert "fake-jwt-value" not in result.note
    finally:
        client.close()
        conn.close()
