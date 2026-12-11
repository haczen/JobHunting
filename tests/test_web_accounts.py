"""web/app.py 账号接口的离线测试 (TestClient + 临时 sqlite + 假密钥).

覆盖:

* ``GET /api/accounts`` 读 ``acct_accounts`` 且不泄漏凭证;
* ``POST /api/accounts`` 导入登录态 (缺 JH_KEY 时 400);
* 心跳 / 暂停 / 恢复 / 局部更新 / 删除 / 事件 / 保活日志 / 全局暂停.

心跳一律走 ``httpx.MockTransport``, 测试不联网.
"""

from __future__ import annotations

import json
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from jobhunt import db, vault
from jobhunt.accounts import store as acct_store
from jobhunt.web import create_app

#: 测试用的"凭证值", 任何响应体里出现都算泄漏
SECRET_COOKIE_VALUE = "SECRET_COOKIE_VALUE_9f3a"
SECRET_TOKEN_VALUE = "SECRET_TOKEN_VALUE_7b21"
SECRET_SET_COOKIE = "SECRET_SET_COOKIE_5c88"


@pytest.fixture()
def key(monkeypatch: pytest.MonkeyPatch) -> str:
    """假 Fernet 密钥 (写进环境变量 JH_KEY)."""
    k = vault.generate_key()
    monkeypatch.setenv(vault.ENV_KEY, k)
    return k


@pytest.fixture()
def db_path(tmp_path) -> str:
    return str(tmp_path / "web_accounts.db")


def _make_client(db_path: str, **kwargs) -> TestClient:
    return TestClient(create_app(db_path, **kwargs))


@pytest.fixture()
def client(db_path, key):
    heartbeat = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"code": 0, "zpData": {"userId": 1}})
        if "zhipin.com" in str(request.url) else
        httpx.Response(200, json={"status": "1", "resultbody": {"pureMobilePhone": "masked"}})
    ))
    with _make_client(db_path, heartbeat_client=heartbeat) as c:
        yield c
    heartbeat.close()


def _assert_no_secrets(text: str) -> None:
    """响应文本里不得出现任何测试凭证值或凭证列名."""
    assert SECRET_COOKIE_VALUE not in text
    assert SECRET_TOKEN_VALUE not in text
    assert SECRET_SET_COOKIE not in text
    assert "cred_blob" not in text


def _import_zhipin(client: TestClient, alias: str = "主号") -> dict:
    resp = client.post(
        "/api/accounts",
        json={
            "platform": "zhipin",
            "alias": alias,
            "cookie": f"wt2={SECRET_COOKIE_VALUE}; __zp_stoken__={SECRET_TOKEN_VALUE}",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# ---------------------------------------------------------------------------
# 列表 / 导入
# ---------------------------------------------------------------------------


def test_list_accounts_empty(client):
    resp = client.get("/api/accounts")
    assert resp.status_code == 200
    data = resp.json()
    assert data["items"] == []
    assert data["total"] == 0
    assert data["paused"] is False
    assert "zhipin" in data["platforms"]


def test_import_cookie_hides_credentials(client):
    body = _import_zhipin(client)

    assert body["platform"] == "zhipin"
    assert body["alias"] == "主号"
    assert body["status"] == "active"
    assert body["health_score"] == 100.0
    assert body["has_credential"] is True
    assert body["login_method"] == "import"
    # 只回传"导入了哪些字段", 值统一打码
    imported = body["imported_fields"]
    assert set(imported["cookies"]) == {"wt2", "__zp_stoken__"}
    assert set(imported["cookies"].values()) == {"***"}

    _assert_no_secrets(json.dumps(body, ensure_ascii=False))
    _assert_no_secrets(client.get("/api/accounts").text)


def test_import_stores_encrypted_and_readable(db_path, client, key):
    body = _import_zhipin(client)
    conn = db.connect(db_path)
    try:
        account = acct_store.get_account(conn, body["id"])
        assert account is not None
        assert account.has_credential is True
        cred = acct_store.load_credential(conn, body["id"], key=key)
        assert cred is not None
        assert cred["cookies"]["wt2"] == SECRET_COOKIE_VALUE
    finally:
        conn.close()


def test_import_headers(db_path, client, key):
    resp = client.post(
        "/api/accounts",
        json={
            "platform": "yupao",
            "alias": "鱼泡号",
            "headers": {"token": SECRET_TOKEN_VALUE, "uid": "42"},
        },
    )
    assert resp.status_code == 422
    assert resp.json()["status"] == "not_verified"
    _assert_no_secrets(resp.text)

    conn = db.connect(db_path)
    try:
        assert acct_store.list_accounts(conn) == []
    finally:
        conn.close()


def test_import_requires_key(db_path, monkeypatch):
    monkeypatch.delenv(vault.ENV_KEY, raising=False)
    with _make_client(db_path) as c:
        resp = c.post(
            "/api/accounts",
            json={"platform": "zhipin", "cookie": f"wt2={SECRET_COOKIE_VALUE}"},
        )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert vault.ENV_KEY in detail
    _assert_no_secrets(resp.text)


def test_import_rejects_unknown_platform(client):
    resp = client.post(
        "/api/accounts",
        json={"platform": "nope", "cookie": "a=1"},
    )
    assert resp.status_code == 400


def test_import_rejects_empty_material(client):
    resp = client.post(
        "/api/accounts",
        json={"platform": "zhipin", "cookie": "irrelevant=1; other=2"},
    )
    assert resp.status_code == 400
    assert "登录字段" in resp.json()["detail"]


def test_import_writes_login_event(client):
    body = _import_zhipin(client)
    events = client.get(f"/api/accounts/{body['id']}/events").json()["items"]
    assert events
    assert events[0]["kind"] == "login"
    assert SECRET_COOKIE_VALUE not in json.dumps(events, ensure_ascii=False)


def test_list_filters_by_platform_and_status(db_path, client):
    _import_zhipin(client)
    client.post(
        "/api/accounts",
        json={
            "platform": "job51",
            "alias": "51号",
            "headers": {"usertoken": SECRET_TOKEN_VALUE},
        },
    )
    assert len(client.get("/api/accounts").json()["items"]) == 2
    assert len(
        client.get("/api/accounts", params={"platform": "zhipin"}).json()["items"]
    ) == 1
    assert (
        client.get("/api/accounts", params={"status": "disabled"}).json()["items"]
        == []
    )


# ---------------------------------------------------------------------------
# 心跳
# ---------------------------------------------------------------------------


def _heartbeat_client() -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        assert SECRET_COOKIE_VALUE in request.headers.get("cookie", "")
        return httpx.Response(
            200,
            json={"code": 0, "zpData": {"userId": 1}},
            headers={"set-cookie": f"zp_at={SECRET_SET_COOKIE}; Path=/"},
        )

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_heartbeat_ok_hides_set_cookie_value(db_path, key):
    hb = _heartbeat_client()
    with _make_client(db_path, heartbeat_client=hb) as c:
        body = _import_zhipin(c)
        resp = c.post(f"/api/accounts/{body['id']}/heartbeat")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        _assert_no_secrets(resp.text)

    assert data["ok"] is True
    assert data["kind"] == "ok"
    assert data["http_status"] == 200
    assert data["new_rev"] == 2
    assert data["set_cookie_fields"] == ["zp_at"]
    assert data["account"]["status"] == "active"
    assert data["account"]["last_ok"] != ""
    hb.close()


def test_heartbeat_401_marks_need_login(db_path, key):
    hb = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(401, text="unauthorized"))
    )
    with _make_client(db_path, heartbeat_client=hb) as c:
        conn = db.connect(db_path)
        body_id = acct_store.add_account(conn, "zhipin", "旧号", credential={"cookies": {"wt2": SECRET_COOKIE_VALUE}}, key=key)
        conn.close()
        body = {"id": body_id}
        data = c.post(f"/api/accounts/{body['id']}/heartbeat").json()
        assert data["ok"] is False
        assert data["kind"] == "need_login"
        assert data["account"]["status"] == "need_login"
        listed = c.get("/api/accounts").json()["items"][0]
        assert listed["status"] == "need_login"
        events = c.get(f"/api/accounts/{body['id']}/events").json()["items"]
        assert events[0]["kind"] == "expired"
    hb.close()


def test_heartbeat_missing_account(client):
    assert client.post("/api/accounts/9999/heartbeat").status_code == 404


def test_keepalive_log_timeline(db_path, key):
    hb = _heartbeat_client()
    with _make_client(db_path, heartbeat_client=hb) as c:
        body = _import_zhipin(c)
        c.post(f"/api/accounts/{body['id']}/heartbeat")
        resp = c.get(f"/api/accounts/{body['id']}/keepalive-log")
        assert resp.status_code == 200
        _assert_no_secrets(resp.text)
        items = resp.json()["items"]
        assert items and items[0]["ok"] is True
        assert items[0]["layer"] == "L1"
    hb.close()


# ---------------------------------------------------------------------------
# 暂停 / 恢复 / 更新 / 删除
# ---------------------------------------------------------------------------


def test_pause_and_resume_account(client):
    body = _import_zhipin(client)
    paused = client.post(f"/api/accounts/{body['id']}/pause")
    assert paused.status_code == 200
    assert paused.json()["status"] == "disabled"

    resumed = client.post(f"/api/accounts/{body['id']}/resume")
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "active"

    assert client.post("/api/accounts/9999/pause").status_code == 404
    assert client.post("/api/accounts/9999/resume").status_code == 404


def test_update_account_fields(client):
    body = _import_zhipin(client)
    resp = client.put(
        f"/api/accounts/{body['id']}",
        json={
            "alias": "改过的别名",
            "daily_quota": {"search": 10, "greet": 3},
            "proxy": "http://127.0.0.1:7890",
            "tags": ["主", "备用"],
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["alias"] == "改过的别名"
    assert data["daily_quota"]["search"] == 10
    assert data["daily_quota"]["greet"] == 3
    assert data["proxy"] == "http://127.0.0.1:7890"
    assert data["tags"] == ["主", "备用"]

    assert client.put("/api/accounts/9999", json={"alias": "x"}).status_code == 404


def test_update_rejects_bad_quota(client):
    body = _import_zhipin(client)
    resp = client.put(
        f"/api/accounts/{body['id']}", json={"daily_quota": {"search": "abc"}}
    )
    assert resp.status_code == 422


def test_delete_account(db_path, client, key):
    body = _import_zhipin(client)
    assert client.delete(f"/api/accounts/{body['id']}").status_code == 204
    assert client.get("/api/accounts").json()["items"] == []
    assert client.delete(f"/api/accounts/{body['id']}").status_code == 404

    conn = db.connect(db_path)
    try:
        assert acct_store.load_credential(conn, body["id"], key=key) is None
        assert acct_store.list_keepalive(conn, body["id"]) == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 全局暂停
# ---------------------------------------------------------------------------


def test_pause_all_and_resume_all(client):
    resp = client.post("/api/accounts/pause-all")
    assert resp.status_code == 200
    assert resp.json()["paused"] is True
    assert client.get("/api/accounts").json()["paused"] is True

    resumed = client.post("/api/accounts/resume-all")
    assert resumed.status_code == 200
    assert resumed.json()["paused"] is False
    assert client.get("/api/accounts").json()["paused"] is False


def test_pause_all_keeps_accounts_untouched(client):
    body = _import_zhipin(client)
    client.post("/api/accounts/pause-all", params={"reason": "风控"})
    listed = client.get("/api/accounts").json()
    assert listed["pause_reason"] == "风控"
    assert listed["items"][0]["status"] == "active"
    assert body["status"] == "active"


# ---------------------------------------------------------------------------
# 兼容: 旧 accounts 表不再参与
# ---------------------------------------------------------------------------


def test_legacy_accounts_table_ignored(db_path, client):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        db.init_db(conn)
        conn.execute(
            "INSERT INTO accounts (platform, alias, cred_blob, status, last_check)"
            " VALUES (?,?,?,?,?)",
            ("job51", "旧号", b"LEGACY_BLOB", "ok", ""),
        )
        conn.commit()
    finally:
        conn.close()

    resp = client.get("/api/accounts")
    assert resp.status_code == 200
    assert resp.json()["items"] == []
    assert "LEGACY_BLOB" not in resp.text
