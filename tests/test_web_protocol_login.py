"""Protocol-login routes save successful cookies encrypted and never return them."""
from __future__ import annotations

import httpx
from fastapi.testclient import TestClient

from jobhunt import db, vault
from jobhunt.accounts.models import LoginChallenge, LoginMethod, LoginStatus
from jobhunt.accounts import store
from jobhunt.web import create_app


SECRET = "PROTOCOL_LOGIN_SECRET_COOKIE"


class FakeLoginFlow:
    platform = "zhipin"
    closed = False

    def __init__(self):
        self.challenge = None

    def login_methods(self):
        return [LoginMethod(kind="sms", label="短信", implemented=True, fields=["phone"]),
                LoginMethod(kind="password", label="密码", implemented=False, note="待完善")]

    def login_start(self, method, params):
        self.challenge = LoginChallenge(challenge_id="challenge-1", platform=self.platform,
                                        method=method, status="need_input", payload={"fields": ["code"]})
        return self.challenge

    def login_submit(self, challenge_id, user_input):
        return LoginStatus(status="success", challenge_id=challenge_id, platform=self.platform,
                           data={"credential": {"cookies": {"wt2": SECRET}, "headers": {},
                                                 "url_params": {}, "ua": "fake-ua", "proxy": ""}})

    def login_poll(self, challenge_id):
        return LoginStatus(status="pending", challenge_id=challenge_id, platform=self.platform,
                           data={"fields": ["code"]})

    def close(self):
        self.closed = True


def _make_app(tmp_path, monkeypatch):
    key = vault.generate_key()
    monkeypatch.setenv("JH_KEY", key)
    flows = []

    def factory(platform):
        flow = FakeLoginFlow()
        flows.append(flow)
        return flow

    heartbeat_client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"code": 0, "message": "Success", "zpData": {"userId": 1}})
    ))
    app = create_app(str(tmp_path / "protocol-login.sqlite"), vault_key=key,
                     login_flow_factory=factory, heartbeat_client=heartbeat_client)
    return app, flows, key, heartbeat_client


def test_login_methods_lists_implemented_state(tmp_path, monkeypatch):
    app, flows, _, client = _make_app(tmp_path, monkeypatch)
    with TestClient(app) as web:
        data = web.get("/api/accounts/login-methods/zhipin").json()
        assert data["platform"] == "zhipin"
        assert {m["kind"] for m in data["methods"]} == {"sms", "password"}
        assert next(m for m in data["methods"] if m["kind"] == "sms")["implemented"] is True
        assert next(m for m in data["methods"] if m["kind"] == "password")["implemented"] is False
    client.close()


def test_protocol_login_success_persists_credential_but_redacts_response(tmp_path, monkeypatch):
    app, flows, key, heartbeat_client = _make_app(tmp_path, monkeypatch)
    db_path = str(tmp_path / "protocol-login.sqlite")
    with TestClient(app) as web:
        start = web.post("/api/accounts/login/start", json={
            "platform": "zhipin", "method": "sms", "alias": "Boss主号", "params": {"phone": "test"},
        })
        assert start.status_code == 200, start.text
        assert start.json()["status"] == "need_input"
        assert SECRET not in start.text

        done = web.post("/api/accounts/login/challenge-1/submit", json={"code": "000000"})
        assert done.status_code == 200, done.text
        body = done.json()
        assert body["status"] == "success"
        assert body["data"]["account"]["alias"] == "Boss主号"
        assert SECRET not in done.text
        assert "cred_blob" not in done.text
        assert "credential" not in body["data"]
        assert flows[-1].closed is True

    conn = db.connect(db_path)
    try:
        accounts = store.list_accounts(conn, platform="zhipin")
        assert len(accounts) == 1 and accounts[0].has_credential
        saved = store.load_credential(conn, accounts[0].id, key=key)
        assert saved["cookies"]["wt2"] == SECRET
    finally:
        conn.close()
    heartbeat_client.close()


def test_incomplete_method_is_rejected_without_leaking_input(tmp_path, monkeypatch):
    app, flows, _, client = _make_app(tmp_path, monkeypatch)
    with TestClient(app) as web:
        resp = web.post("/api/accounts/login/start", json={
            "platform": "zhipin", "method": "password", "params": {"password": "SECRET_PASSWORD_VALUE"},
        })
        assert resp.status_code == 400
        assert "SECRET_PASSWORD_VALUE" not in resp.text
        assert flows[-1].closed is True
    client.close()


def test_unknown_platform_is_safe_400(tmp_path, monkeypatch):
    app, _, _, client = _make_app(tmp_path, monkeypatch)
    with TestClient(app) as web:
        resp = web.post("/api/accounts/login/start", json={"platform": "evil", "method": "sms"})
        assert resp.status_code == 400
        assert "evil" not in resp.text
    client.close()
