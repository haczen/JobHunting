"""L1 心跳 (accounts/keepalive.py) 的单元测试 (全部走 httpx.MockTransport)."""

from __future__ import annotations

import random
import sqlite3
from typing import Callable, Iterator

import httpx
import pytest

from jobhunt import vault
from jobhunt.accounts import keepalive, store
from jobhunt.accounts.keepalive import (
    MAX_INTERVAL_MINUTES,
    MIN_INTERVAL_MINUTES,
)


@pytest.fixture()
def key(monkeypatch: pytest.MonkeyPatch) -> str:
    k = vault.generate_key()
    monkeypatch.setenv(vault.ENV_KEY, k)
    return k


@pytest.fixture()
def conn() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    store.init_account_tables(connection)
    try:
        yield connection
    finally:
        connection.close()


def make_client(
    handler: Callable[[httpx.Request], httpx.Response]
) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def seed(
    conn: sqlite3.Connection,
    platform: str = "zhipin",
    credential: dict | None = None,
) -> int:
    return store.add_account(
        conn,
        platform,
        "acct",
        credential=credential
        or {"cookies": {"wt2": "SECRET_WT2"}, "headers": {}, "ua": "UA-1"},
    )


# ---------------------------------------------------------------------------
# 调度
# ---------------------------------------------------------------------------


def test_next_delay_within_20_40_minutes() -> None:
    rng = random.Random(42)
    for _ in range(50):
        seconds = keepalive.next_delay_seconds(rng)
        assert MIN_INTERVAL_MINUTES * 60 <= seconds <= MAX_INTERVAL_MINUTES * 60
        minutes = keepalive.next_delay_minutes(rng)
        assert MIN_INTERVAL_MINUTES <= minutes <= MAX_INTERVAL_MINUTES


def test_schedule_spreads_accounts() -> None:
    rng = random.Random(7)
    plan = keepalive.schedule([1, 2, 3], now=100.0, rng=rng)
    assert [aid for aid, _ in plan] == [1, 2, 3]
    times = [ts for _, ts in plan]
    assert times == sorted(times)
    assert times[0] > 100.0
    assert times[-1] - 100.0 <= MAX_INTERVAL_MINUTES * 60


def test_schedule_empty() -> None:
    assert keepalive.schedule([], now=0.0) == []


# ---------------------------------------------------------------------------
# Cookie 合并
# ---------------------------------------------------------------------------


def test_parse_set_cookie() -> None:
    resp = httpx.Response(
        200,
        headers=[
            ("set-cookie", "a=1; Path=/; HttpOnly"),
            ("set-cookie", "b=2; Path=/"),
        ],
    )
    assert keepalive.parse_set_cookie(resp) == {"a": "1", "b": "2"}


def test_parse_set_cookie_empty() -> None:
    assert keepalive.parse_set_cookie(httpx.Response(200)) == {}


def test_merge_cookies_keeps_existing_and_ignores_empty() -> None:
    cred = {"cookies": {"a": "old", "b": "keep"}}
    merged = keepalive.merge_cookies(cred, {"a": "new", "b": "", "c": "3"})
    assert merged["cookies"] == {"a": "new", "b": "keep", "c": "3"}
    # 原对象不被修改
    assert cred["cookies"] == {"a": "old", "b": "keep"}


# ---------------------------------------------------------------------------
# 心跳
# ---------------------------------------------------------------------------


def test_heartbeat_ok(conn: sqlite3.Connection, key: str) -> None:
    aid = seed(conn)

    def handler(request: httpx.Request) -> httpx.Response:
        assert "wt2=SECRET_WT2" in request.headers.get("cookie", "")
        assert request.headers.get("user-agent") == "UA-1"
        return httpx.Response(
            200,
            json={"code": 0, "zpData": {"userId": 1}},
            headers={"set-cookie": "zp_at=NEW_AT; Path=/"},
        )

    client = make_client(handler)
    result = keepalive.run_heartbeat(conn, aid, client=client)
    client.close()

    assert result.ok is True
    assert result.kind == keepalive.RESULT_OK
    assert result.http_status == 200
    assert result.new_rev == 2
    assert result.set_cookie == {"zp_at": "NEW_AT"}

    account = store.get_account(conn, aid)
    assert account is not None
    assert account.status == "active"
    assert account.last_ok != ""
    assert account.health_score == 100.0

    latest = store.load_credential(conn, aid)
    assert latest is not None
    assert latest["cookies"]["zp_at"] == "NEW_AT"
    assert latest["cookies"]["wt2"] == "SECRET_WT2"

    logs = store.list_keepalive(conn, aid)
    assert logs[0]["ok"] is True


def test_heartbeat_401_sets_need_login(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(conn)
    client = make_client(lambda r: httpx.Response(401, text="unauthorized"))
    result = keepalive.run_heartbeat(conn, aid, client=client)
    client.close()

    assert result.ok is False
    assert result.kind == keepalive.RESULT_NEED_LOGIN
    account = store.get_account(conn, aid)
    assert account is not None
    assert account.status == "need_login"
    assert account.health_score < 100.0
    events = store.list_events(conn, aid)
    assert events[0]["kind"] == "expired"


def test_heartbeat_not_logged_in_json(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(conn)
    client = make_client(
        lambda r: httpx.Response(200, json={"code": 7, "message": "未登录"})
    )
    result = keepalive.run_heartbeat(conn, aid, client=client)
    client.close()
    assert result.kind == keepalive.RESULT_NEED_LOGIN
    account = store.get_account(conn, aid)
    assert account is not None and account.status == "need_login"


def test_heartbeat_captcha_sets_captcha(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(conn)
    client = make_client(
        lambda r: httpx.Response(
            200, text="<html>请完成滑动验证码</html>"
        )
    )
    result = keepalive.run_heartbeat(conn, aid, client=client)
    client.close()

    assert result.kind == keepalive.RESULT_CAPTCHA
    account = store.get_account(conn, aid)
    assert account is not None
    assert account.status == "captcha"
    events = store.list_events(conn, aid)
    assert events[0]["kind"] == "captcha"


def test_heartbeat_429_sets_limited(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(conn)
    client = make_client(lambda r: httpx.Response(429, text="too many"))
    result = keepalive.run_heartbeat(conn, aid, client=client)
    client.close()
    assert result.kind == keepalive.RESULT_LIMITED
    account = store.get_account(conn, aid)
    assert account is not None and account.status == "limited"


def test_heartbeat_network_error(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(conn)

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    client = make_client(handler)
    result = keepalive.run_heartbeat(conn, aid, client=client)
    client.close()
    assert result.ok is False
    assert result.kind == keepalive.RESULT_ERROR
    assert result.http_status is None
    account = store.get_account(conn, aid)
    assert account is not None
    assert account.health_score < 100.0
    # 网络错误不改变状态
    assert account.status == "active"
    logs = store.list_keepalive(conn, aid)
    assert logs[0]["ok"] is False


def test_heartbeat_unknown_platform(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = store.add_account(conn, "unknown-plat", "x")
    client = make_client(lambda r: httpx.Response(200, json={}))
    result = keepalive.run_heartbeat(conn, aid, client=client)
    client.close()
    assert result.ok is False
    assert "无心跳配置" in result.note


def test_heartbeat_json_business_field_not_captcha(
    conn: sqlite3.Connection, key: str
) -> None:
    """JSON 业务字段里出现"验证手机号"不应被判为验证码."""
    aid = seed(conn)
    client = make_client(
        lambda r: httpx.Response(
            200,
            json={"code": 0, "zpData": {"needVerify": False, "msg": "验证手机号"}},
        )
    )
    result = keepalive.run_heartbeat(conn, aid, client=client)
    client.close()
    assert result.kind == keepalive.RESULT_OK


def test_heartbeat_missing_account(conn: sqlite3.Connection, key: str) -> None:
    with pytest.raises(ValueError):
        keepalive.run_heartbeat(conn, 12345)


def test_heartbeat_yupao_posts_json(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(
        conn,
        platform="yupao",
        credential={"cookies": {"TOKEN": "T"}, "headers": {"token": "T"}},
    )
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["method"] = request.method
        seen["body"] = request.content.decode("utf-8")
        return httpx.Response(200, json={"code": 0, "data": {}})

    client = make_client(handler)
    result = keepalive.run_heartbeat(conn, aid, client=client)
    client.close()
    assert result.ok is True
    assert seen["method"] == "POST"
    assert seen["body"] == '{"token":"T"}'


def test_heartbeat_no_set_cookie_no_new_rev(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(conn)
    client = make_client(
        lambda r: httpx.Response(200, json={"code": 0, "zpData": {}})
    )
    result = keepalive.run_heartbeat(conn, aid, client=client)
    client.close()
    assert result.new_rev is None
    assert store.latest_rev(conn, aid) == 1


def test_heartbeat_accepts_account_object(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(conn)
    account = store.get_account(conn, aid)
    assert account is not None
    client = make_client(
        lambda r: httpx.Response(200, json={"code": 0, "zpData": {}})
    )
    result = keepalive.run_heartbeat(conn, account, client=client)
    client.close()
    assert result.account_id == aid


def test_run_heartbeats_batch(conn: sqlite3.Connection, key: str) -> None:
    seed(conn, platform="zhipin")
    seed(conn, platform="job51")
    client = make_client(
        lambda r: httpx.Response(200, json={"status": "1", "code": 0, "zpData": {}, "data": {}})
    )
    results = keepalive.run_heartbeats(conn, client=client)
    client.close()
    assert len(results) == 2


def test_result_as_dict_is_safe(conn: sqlite3.Connection, key: str) -> None:
    aid = seed(conn)
    client = make_client(
        lambda r: httpx.Response(
            200,
            json={"code": 0, "zpData": {}},
            headers={"set-cookie": "zp_at=SECRET_NEW"},
        )
    )
    result = keepalive.run_heartbeat(conn, aid, client=client)
    client.close()
    data = result.as_dict()
    assert "SECRET_NEW" not in repr(data)
    assert data["set_cookie_fields"] == ["zp_at"]


def test_due_accounts(conn: sqlite3.Connection, key: str) -> None:
    aid = seed(conn)
    # add_account 会因存凭证而写入 last_check, 这里重置成"从未检查"
    store.update_account(conn, aid, last_check="")
    # 从未检查 => 到期
    due = keepalive.due_accounts(conn, now_ts=1_000_000.0)
    assert due == [aid]

    store.mark_check(conn, aid)
    due2 = keepalive.due_accounts(
        conn, now_ts=1_000_000.0, interval_seconds=3600
    )
    assert due2 == []

    account = store.get_account(conn, aid)
    assert account is not None
    from datetime import datetime

    last = datetime.fromisoformat(account.last_check).timestamp()
    due3 = keepalive.due_accounts(
        conn, now_ts=last + 7200, interval_seconds=3600
    )
    assert due3 == [aid]


def test_due_accounts_skips_unusable(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(conn)
    store.update_account(conn, aid, status="disabled")
    assert keepalive.due_accounts(conn, now_ts=1.0) == []
