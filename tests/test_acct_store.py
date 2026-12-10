"""账号加密存储 (accounts/store.py) 的单元测试."""

from __future__ import annotations

import sqlite3
from typing import Iterator

import pytest

from jobhunt import vault
from jobhunt.accounts import store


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


def _cred(cookie: str = "wt2=SECRET") -> dict:
    return {"cookies": {"wt2": cookie}, "headers": {}, "ua": "UA-1"}


def test_init_creates_all_tables(conn: sqlite3.Connection) -> None:
    names = {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert {
        "acct_accounts",
        "account_sessions",
        "keepalive_log",
        "account_events",
    } <= names


def test_init_is_idempotent(conn: sqlite3.Connection) -> None:
    store.init_account_tables(conn)
    store.init_account_tables(conn)
    assert store.list_accounts(conn) == []


def test_add_and_get_account(conn: sqlite3.Connection) -> None:
    aid = store.add_account(conn, "zhipin", "boss-主号", tags=["主号"])
    account = store.get_account(conn, aid)
    assert account is not None
    assert account.platform == "zhipin"
    assert account.alias == "boss-主号"
    assert account.tags == ["主号"]
    assert account.status == "active"
    assert account.daily_quota["search"] > 0
    assert account.has_credential is False


def test_add_account_with_credential_encrypts(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = store.add_account(
        conn, "zhipin", "a", credential=_cred("SECRET_VALUE")
    )
    # 库里只有密文
    row = conn.execute(
        "SELECT cred_blob FROM account_sessions WHERE account_id=?", (aid,)
    ).fetchone()
    assert row is not None
    assert b"SECRET_VALUE" not in bytes(row["cred_blob"])

    loaded = store.load_credential(conn, aid)
    assert loaded is not None
    assert loaded["cookies"]["wt2"] == "SECRET_VALUE"

    account = store.get_account(conn, aid)
    assert account is not None and account.has_credential is True


def test_list_accounts_never_returns_credentials(
    conn: sqlite3.Connection, key: str
) -> None:
    store.add_account(conn, "zhipin", "a", credential=_cred("SECRET_A"))
    store.add_account(conn, "zhaopin", "b", credential=_cred("SECRET_B"))

    accounts = store.list_accounts(conn)
    assert len(accounts) == 2
    for account in accounts:
        dumped = account.model_dump()
        assert "cred_blob" not in dumped
        assert "SECRET_A" not in repr(dumped)
        assert "SECRET_B" not in repr(dumped)

    only_zhipin = store.list_accounts(conn, platform="zhipin")
    assert len(only_zhipin) == 1
    assert only_zhipin[0].platform == "zhipin"


def test_get_account_by_alias(conn: sqlite3.Connection) -> None:
    store.add_account(conn, "job51", "main")
    found = store.get_account_by_alias(conn, "job51", "main")
    assert found is not None and found.alias == "main"
    assert store.get_account_by_alias(conn, "job51", "nope") is None


def test_update_account(conn: sqlite3.Connection) -> None:
    aid = store.add_account(conn, "zhipin", "a")
    assert store.update_account(
        conn,
        aid,
        alias="新别名",
        status="limited",
        health_score=42.5,
        daily_quota={"search": 5},
        tags=["x", "y"],
    )
    account = store.get_account(conn, aid)
    assert account is not None
    assert account.alias == "新别名"
    assert account.status == "limited"
    assert account.health_score == 42.5
    assert account.daily_quota["search"] == 5
    assert account.tags == ["x", "y"]
    # 未提供的配额保持默认
    assert account.daily_quota["detail"] > 0


def test_update_account_noop(conn: sqlite3.Connection) -> None:
    aid = store.add_account(conn, "zhipin", "a")
    assert store.update_account(conn, aid) is False


def test_delete_account_cascades(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = store.add_account(conn, "zhipin", "a", credential=_cred())
    store.log_keepalive(conn, aid, ok=True)
    store.add_event(conn, aid, "login")
    store.delete_account(conn, aid)
    assert store.get_account(conn, aid) is None
    assert store.list_sessions(conn, aid) == []
    assert store.list_keepalive(conn, aid) == []
    assert store.list_events(conn, aid) == []


def test_session_versions_increment_and_trim(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = store.add_account(conn, "zhipin", "a")
    for i in range(7):
        rev = store.save_credential(conn, aid, _cred(f"v{i}"), keep=3)
        assert rev == i + 1

    sessions = store.list_sessions(conn, aid)
    assert [s["rev"] for s in sessions] == [7, 6, 5]
    assert store.latest_rev(conn, aid) == 7

    latest = store.load_credential(conn, aid)
    assert latest is not None and latest["cookies"]["wt2"] == "v6"

    older = store.load_credential(conn, aid, rev=5)
    assert older is not None and older["cookies"]["wt2"] == "v4"

    assert store.load_credential(conn, aid, rev=1) is None


def test_list_sessions_has_no_blob(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = store.add_account(conn, "zhipin", "a", credential=_cred("SECRET"))
    sessions = store.list_sessions(conn, aid)
    assert sessions
    for item in sessions:
        assert "cred_blob" not in item
        assert "SECRET" not in repr(item)


def test_rollback_credential(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = store.add_account(conn, "zhipin", "a")
    store.save_credential(conn, aid, _cred("old"))
    store.save_credential(conn, aid, _cred("new"))
    new_rev = store.rollback_credential(conn, aid, 1)
    assert new_rev == 3
    restored = store.load_credential(conn, aid)
    assert restored is not None and restored["cookies"]["wt2"] == "old"


def test_rollback_missing_version(conn: sqlite3.Connection, key: str) -> None:
    aid = store.add_account(conn, "zhipin", "a")
    with pytest.raises(ValueError):
        store.rollback_credential(conn, aid, 99)


def test_keepalive_log(conn: sqlite3.Connection) -> None:
    aid = store.add_account(conn, "zhipin", "a")
    store.log_keepalive(conn, aid, layer="L1", ok=True, http_status=200, note="ok")
    store.log_keepalive(conn, aid, layer="L1", ok=False, http_status=401, note="bad")
    logs = store.list_keepalive(conn, aid)
    assert len(logs) == 2
    assert logs[0]["ok"] is False
    assert logs[0]["http_status"] == 401
    assert logs[1]["ok"] is True
    last = store.last_keepalive(conn, aid)
    assert last is not None and last["note"] == "bad"


def test_events(conn: sqlite3.Connection) -> None:
    aid = store.add_account(conn, "zhipin", "a")
    store.add_event(conn, aid, "login", "导入登录态")
    store.add_event(conn, aid, "captcha", "命中验证码")
    events = store.list_events(conn, aid)
    assert [e["kind"] for e in events] == ["captcha", "login"]


def test_set_status_writes_event(conn: sqlite3.Connection) -> None:
    aid = store.add_account(conn, "zhipin", "a")
    store.set_status(conn, aid, "need_login", detail="401", event_kind="expired")
    account = store.get_account(conn, aid)
    assert account is not None and account.status == "need_login"
    events = store.list_events(conn, aid)
    assert events[0]["kind"] == "expired"
    assert events[0]["detail"] == "401"


def test_consume_and_release_quota(conn: sqlite3.Connection) -> None:
    aid = store.add_account(
        conn, "zhipin", "a", daily_quota={"search": 2}
    )
    assert store.consume_quota(conn, aid, "search") == 1
    assert store.consume_quota(conn, aid, "search") == 2
    with pytest.raises(ValueError):
        store.consume_quota(conn, aid, "search")
    assert store.release_quota(conn, aid, "search") == 1

    account = store.get_account(conn, aid)
    assert account is not None
    assert store.remaining_quota(conn, account)["search"] == 1


def test_quota_resets_on_new_day(conn: sqlite3.Connection) -> None:
    aid = store.add_account(conn, "zhipin", "a", daily_quota={"search": 1})
    store.consume_quota(conn, aid, "search")
    # 伪造为昨天
    store.update_account(conn, aid, used_date="2000-01-01")
    account = store.get_account(conn, aid)
    assert account is not None
    assert store.remaining_quota(conn, account)["search"] == 1
    assert store.consume_quota(conn, aid, "search") == 1


def test_health_helpers(conn: sqlite3.Connection) -> None:
    aid = store.add_account(conn, "zhipin", "a")
    score = store.adjust_health(conn, aid, -30.0)
    assert score == 70.0
    score = store.adjust_health(conn, aid, -1000.0)
    assert score == 0.0
    score = store.mark_ok(conn, aid)
    assert score == 1.0
    account = store.get_account(conn, aid)
    assert account is not None and account.last_ok != ""


def test_account_summary(conn: sqlite3.Connection, key: str) -> None:
    aid = store.add_account(conn, "zhipin", "a", credential=_cred("SECRET"))
    store.log_keepalive(conn, aid, ok=True)
    summary = store.account_summary(conn, aid)
    assert summary["platform"] == "zhipin"
    assert summary["has_credential"] is True
    assert summary["sessions"]
    assert summary["last_keepalive"]["ok"] is True
    assert "SECRET" not in repr(summary)


def test_missing_account_returns_none(conn: sqlite3.Connection) -> None:
    assert store.get_account(conn, 999) is None
    assert store.account_summary(conn, 999) == {}
    assert store.load_credential(conn, 999) is None


def test_load_credential_wrong_key_raises(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = store.add_account(conn, "zhipin", "a", credential=_cred())
    with pytest.raises(vault.VaultError):
        store.load_credential(conn, aid, key=vault.generate_key())
