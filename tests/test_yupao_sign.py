"""鱼泡签名算法与签名心跳: 用独立复算校验请求, 不联网."""
from __future__ import annotations

import hashlib
import json

import httpx

from jobhunt import db, vault
from jobhunt.accounts import keepalive, store, yupao_sign

SALT = "*js1(Uc_m12j%hsn#1o%cn1"


def _expected_sign(body: dict, timestamp: str, nonce: str) -> str:
    """按站点公式手工拼接 (参数 = 请求体 + timestamp + nonce), 不复用被测实现."""
    merged = dict(body)
    merged["timestamp"] = timestamp
    merged["nonce"] = nonce
    text = "".join(
        f"{key}={json.dumps(merged[key], separators=(',', ':')) if isinstance(merged[key], (dict, list)) else merged[key]}&"
        for key in sorted(merged)
    ) + SALT
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_sign_matches_hand_built_string():
    params = {"token": "SAMPLE", "pkg": "h5_x"}
    got = yupao_sign.sign(params, "1796954519000", "123456")
    text = (
        "nonce=123456&pkg=h5_x&timestamp=1796954519000&token=SAMPLE&" + SALT
    )
    assert got == hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_serialize_sorts_keys_and_appends_ampersand():
    assert yupao_sign.serialize({"b": 2, "a": 1}) == "a=1&b=2&"


def test_serialize_uses_javascript_scalar_formatting():
    assert yupao_sign.serialize({"z": None, "y": True, "x": False}) == (
        "x=false&y=true&z=&"
    )


def test_nonce_range_matches_frontend_formula():
    class Fixed:
        def random(self) -> float:
            return 0.5

    assert yupao_sign.make_nonce(Fixed()) == "500000"


def _signed_transport(token: str, *, code: int = 0, issued_device: str = ""):
    state = {"device_requested": False}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        timestamp = request.headers["timestamp"]
        nonce = request.headers["nonce"]
        assert request.headers["signVersion"] == "1"
        assert request.headers["token"] == token
        assert request.headers["sign"] == _expected_sign(body, timestamp, nonce)
        if request.url.path == yupao_sign.DEVICE_PATH:
            state["device_requested"] = True
            return httpx.Response(200, json={"code": 0, "data": {"deviceId": issued_device}})
        return httpx.Response(200, json={"code": code, "data": {"userBaseObj": {"userId": 1}}})

    return handler, state


def test_heartbeat_signs_request_and_reuses_cached_device_id():
    key = vault.generate_key()
    conn = db.connect(":memory:")
    account_id = store.add_account(
        conn, "yupao",
        credential={"cookies": {"TOKEN": "TOKEN-VALUE"},
                    "headers": {"token": "TOKEN-VALUE", "deviceId": "CACHED-DEVICE"}},
        key=key,
    )
    handler, state = _signed_transport("TOKEN-VALUE")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        result = keepalive.run_heartbeat(conn, account_id, client=client, key=key)
        assert result.ok is True, result.note
        assert state["device_requested"] is False
    finally:
        client.close()
        conn.close()


def test_heartbeat_fetches_and_persists_device_id_when_missing():
    key = vault.generate_key()
    conn = db.connect(":memory:")
    account_id = store.add_account(
        conn, "yupao",
        credential={"cookies": {"TOKEN": "TOKEN-VALUE"}, "headers": {"token": "TOKEN-VALUE"}},
        key=key,
    )
    handler, state = _signed_transport("TOKEN-VALUE", issued_device="NEW-DEVICE")
    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        result = keepalive.run_heartbeat(conn, account_id, client=client, key=key)
        assert result.ok is True, result.note
        assert state["device_requested"] is True
        saved = store.load_credential(conn, account_id, key=key)
        assert saved["headers"]["deviceId"] == "NEW-DEVICE"
    finally:
        client.close()
        conn.close()


def test_heartbeat_reports_business_code_when_token_rejected():
    key = vault.generate_key()
    conn = db.connect(":memory:")
    account_id = store.add_account(
        conn, "yupao",
        credential={"headers": {"token": "TOKEN-VALUE", "deviceId": "D"}},
        key=key,
    )
    handler, _ = _signed_transport("TOKEN-VALUE", code=401)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        result = keepalive.run_heartbeat(conn, account_id, client=client, key=key)
        assert result.ok is False
        assert "401" in result.note
        assert "TOKEN-VALUE" not in result.note
    finally:
        client.close()
        conn.close()


def test_missing_token_is_reported_without_request():
    key = vault.generate_key()
    conn = db.connect(":memory:")
    account_id = store.add_account(conn, "yupao", credential={"cookies": {}}, key=key)

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("不应发出请求")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        result = keepalive.run_heartbeat(conn, account_id, client=client, key=key)
        assert result.ok is False
        assert "令牌" in result.note
    finally:
        client.close()
        conn.close()