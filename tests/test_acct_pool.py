"""账号池 (accounts/pool.py) 的单元测试."""

from __future__ import annotations

import sqlite3
from typing import Iterator

import pytest

from jobhunt import vault
from jobhunt.accounts import store
from jobhunt.accounts.models import (
    NoAvailableAccount,
    PoolPaused,
    QuotaExceeded,
)
from jobhunt.accounts.pool import SessionPool


@pytest.fixture()
def key(monkeypatch: pytest.MonkeyPatch) -> str:
    k = vault.generate_key()
    monkeypatch.setenv(vault.ENV_KEY, k)
    return k


@pytest.fixture()
def conn() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(":memory:", check_same_thread=False)
    connection.row_factory = sqlite3.Row
    store.init_account_tables(connection)
    try:
        yield connection
    finally:
        connection.close()


def make_pool(
    conn: sqlite3.Connection, **kwargs: object
) -> SessionPool:
    """构造一个不睡眠、间隔确定的账号池."""
    defaults = dict(
        sleep=lambda _s: None,
        clock=lambda: 0.0,
        interval=lambda: 0.0,
        max_per_platform=10,
    )
    defaults.update(kwargs)
    return SessionPool(conn, **defaults)  # type: ignore[arg-type]


def seed(
    conn: sqlite3.Connection,
    platform: str = "zhipin",
    alias: str = "a",
    *,
    quota: dict[str, int] | None = None,
    credential: dict | None = None,
) -> int:
    return store.add_account(
        conn,
        platform,
        alias,
        daily_quota=quota,
        credential=credential or {"cookies": {"wt2": alias}},
    )


def test_lease_yields_session_with_credential(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(conn, credential={"cookies": {"wt2": "SECRET"}})
    pool = make_pool(conn)
    with pool.lease("zhipin", "search") as sess:
        assert sess.account_id == aid
        assert sess.platform == "zhipin"
        assert sess.cookies["wt2"] == "SECRET"
        assert sess.credential["cookies"]["wt2"] == "SECRET"


def test_lease_consumes_quota(conn: sqlite3.Connection, key: str) -> None:
    aid = seed(conn, quota={"search": 2})
    pool = make_pool(conn)
    for _ in range(2):
        with pool.lease("zhipin", "search"):
            pass
    account = store.get_account(conn, aid)
    assert account is not None
    assert account.used_for("search") == 2

    with pytest.raises(NoAvailableAccount):
        with pool.lease("zhipin", "search"):
            pass


def test_lease_quota_exceeded_raises(conn: sqlite3.Connection, key: str) -> None:
    """选号预检通过但扣减时配额已被抢空 => QuotaExceeded."""
    aid = seed(conn, quota={"search": 1})
    pool = make_pool(conn)

    account = store.get_account(conn, aid)
    assert account is not None
    # 让候选过滤"看不见"真实用量, 模拟并发抢配额
    pool.candidates = lambda platform, purpose: [account]  # type: ignore[assignment]
    store.consume_quota(conn, aid, "search")

    with pytest.raises(QuotaExceeded):
        with pool.lease("zhipin", "search"):
            pass


def test_excluded_statuses_are_skipped(
    conn: sqlite3.Connection, key: str
) -> None:
    for status in ("need_login", "captcha", "limited", "disabled"):
        aid = seed(conn, alias=status)
        store.update_account(conn, aid, status=status)

    pool = make_pool(conn)
    with pytest.raises(NoAvailableAccount):
        with pool.lease("zhipin", "search"):
            pass


def test_expiring_status_is_usable(conn: sqlite3.Connection, key: str) -> None:
    aid = seed(conn, alias="exp")
    store.update_account(conn, aid, status="expiring")
    pool = make_pool(conn)
    with pool.lease("zhipin", "search") as sess:
        assert sess.account_id == aid


def test_prefers_higher_health(conn: sqlite3.Connection, key: str) -> None:
    low = seed(conn, alias="low")
    high = seed(conn, alias="high")
    store.update_account(conn, low, health_score=10.0)
    store.update_account(conn, high, health_score=95.0)

    pool = make_pool(conn)
    with pool.lease("zhipin", "search") as sess:
        assert sess.account_id == high


def test_prefer_by_id_and_alias(conn: sqlite3.Connection, key: str) -> None:
    first = seed(conn, alias="first")
    second = seed(conn, alias="second")
    store.update_account(conn, first, health_score=99.0)
    store.update_account(conn, second, health_score=50.0)

    pool = make_pool(conn)
    with pool.lease("zhipin", "search", prefer=second) as sess:
        assert sess.account_id == second
    with pool.lease("zhipin", "search", prefer=str(second)) as sess:
        assert sess.account_id == second
    with pool.lease("zhipin", "search", prefer="first") as sess:
        assert sess.account_id == first


def test_prefer_unavailable_raises(conn: sqlite3.Connection, key: str) -> None:
    aid = seed(conn, alias="a")
    store.update_account(conn, aid, status="disabled")
    pool = make_pool(conn)
    with pytest.raises(NoAvailableAccount):
        with pool.lease("zhipin", "search", prefer="a"):
            pass


def test_platform_isolation(conn: sqlite3.Connection, key: str) -> None:
    seed(conn, platform="zhipin", alias="z")
    pool = make_pool(conn)
    with pytest.raises(NoAvailableAccount):
        with pool.lease("job51", "search"):
            pass


def test_global_pause(conn: sqlite3.Connection, key: str) -> None:
    seed(conn)
    pool = make_pool(conn)
    assert pool.paused is False
    pool.pause_all("测试暂停")
    assert pool.paused is True
    assert pool.pause_reason == "测试暂停"
    with pytest.raises(PoolPaused):
        with pool.lease("zhipin", "search"):
            pass
    assert pool.resume_all() is True
    with pool.lease("zhipin", "search"):
        pass


def test_write_back_creates_new_version(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(conn)
    pool = make_pool(conn)
    with pool.lease("zhipin", "search") as sess:
        rev = sess.write_back({"zp_at": "NEW_AT"})
        assert rev is not None and rev >= 2
        assert sess.cookies["zp_at"] == "NEW_AT"

    latest = store.load_credential(conn, aid)
    assert latest is not None
    assert latest["cookies"]["zp_at"] == "NEW_AT"
    # 旧 Cookie 仍在
    assert latest["cookies"]["wt2"] == "a"


def test_write_back_without_change_returns_none(
    conn: sqlite3.Connection, key: str
) -> None:
    seed(conn)
    pool = make_pool(conn)
    with pool.lease("zhipin", "search") as sess:
        assert sess.write_back() is None
        assert sess.write_back({}) is None


def test_mark_failed_refunds_quota(conn: sqlite3.Connection, key: str) -> None:
    aid = seed(conn, quota={"search": 5})
    pool = make_pool(conn)
    with pool.lease("zhipin", "search") as sess:
        sess.mark_failed()
    account = store.get_account(conn, aid)
    assert account is not None
    assert account.used_for("search") == 0
    assert account.health_score < 100.0


def test_mark_ok_updates_last_ok(conn: sqlite3.Connection, key: str) -> None:
    aid = seed(conn)
    pool = make_pool(conn)
    with pool.lease("zhipin", "search") as sess:
        sess.mark_ok()
    account = store.get_account(conn, aid)
    assert account is not None and account.last_ok != ""


def test_session_as_dict_has_no_credential(
    conn: sqlite3.Connection, key: str
) -> None:
    seed(conn, credential={"cookies": {"wt2": "SECRET"}})
    pool = make_pool(conn)
    with pool.lease("zhipin", "search") as sess:
        data = sess.as_dict()
    assert "SECRET" not in repr(data)
    assert data["platform"] == "zhipin"


def test_interval_called_between_leases(
    conn: sqlite3.Connection, key: str
) -> None:
    seed(conn, quota={"search": 5})
    sleeps: list[float] = []
    clock_values = iter([0.0, 0.0, 0.0, 0.0, 10.0, 10.0, 10.0])
    pool = SessionPool(
        conn,
        sleep=sleeps.append,
        clock=lambda: next(clock_values, 100.0),
        interval=lambda: 3.0,
        max_per_platform=10,
    )
    with pool.lease("zhipin", "search"):
        pass
    with pool.lease("zhipin", "search"):
        pass
    assert len(sleeps) == 1
    assert sleeps[0] > 0.0


def test_platform_concurrency_limit(conn: sqlite3.Connection, key: str) -> None:
    seed(conn, alias="a", quota={"search": 10})
    seed(conn, alias="b", quota={"search": 10})
    pool = make_pool(conn, max_per_platform=1)
    with pool.lease("zhipin", "search"):
        with pytest.raises(NoAvailableAccount):
            with pool.lease("zhipin", "search"):
                pass


def test_stats(conn: sqlite3.Connection, key: str) -> None:
    seed(conn)
    pool = make_pool(conn)
    stats = pool.stats()
    assert stats["accounts"] == 1
    assert stats["by_status"] == {"active": 1}
    assert stats["paused"] is False
    assert "SECRET" not in repr(stats)


def test_candidates_sorted_by_health(conn: sqlite3.Connection, key: str) -> None:
    low = seed(conn, alias="low")
    high = seed(conn, alias="high")
    store.update_account(conn, low, health_score=20.0)
    store.update_account(conn, high, health_score=90.0)
    pool = make_pool(conn)
    ordered = pool.candidates("zhipin", "search")
    assert [a.id for a in ordered] == [high, low]


def test_candidates_excludes_exhausted_quota(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(conn, quota={"search": 1})
    store.consume_quota(conn, aid, "search")
    pool = make_pool(conn)
    assert pool.candidates("zhipin", "search") == []
