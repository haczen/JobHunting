"""保活循环 (jobhunt/runner.py) 的离线测试: 注入睡眠/时钟/随机源."""

from __future__ import annotations

import random
import sqlite3
from datetime import datetime, timezone
from typing import Any, Iterator

import httpx
import pytest

from jobhunt import vault
from jobhunt.accounts import keepalive, store
from jobhunt.accounts.keepalive import MAX_INTERVAL_MINUTES, MIN_INTERVAL_MINUTES
from jobhunt.runner import KeepaliveRound, run_keepalive_loop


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


def seed(conn: sqlite3.Connection, platform: str = "zhipin", alias: str = "a") -> int:
    aid = store.add_account(
        conn,
        platform,
        alias,
        credential={"cookies": {"wt2": "SECRET"}, "ua": "UA-1"},
    )
    # add_account 会因存凭证写 last_check, 重置成"从未检查"
    store.update_account(conn, aid, last_check="")
    return aid


def ok_client() -> httpx.Client:
    return httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"code": 0, "zpData": {}})
        )
    )


class Clock:
    """可控纪元时钟."""

    def __init__(self, start: float = 1_000_000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class StopEvent:
    """可编程停止信号."""

    def __init__(self, stop_after_checks: int | None = None) -> None:
        self.checks = 0
        self.stop_after_checks = stop_after_checks
        self.flag = False

    def is_set(self) -> bool:
        self.checks += 1
        if self.flag:
            return True
        if self.stop_after_checks is None:
            return False
        return self.checks > self.stop_after_checks


def test_single_round_heartbeats_due_accounts(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(conn)
    sleeps: list[float] = []
    client = ok_client()

    rounds = run_keepalive_loop(
        conn,
        key,
        sleep=sleeps.append,
        clock=Clock(),
        client=client,
        rng=random.Random(1),
        max_rounds=1,
    )
    client.close()

    assert len(rounds) == 1
    assert rounds[0].account_ids == [aid]
    assert rounds[0].ok_count == 1
    assert rounds[0].skipped is False
    # 单账号不需要账号间错开
    assert sleeps == []


def test_sleep_between_accounts_within_round(
    conn: sqlite3.Connection, key: str
) -> None:
    seed(conn, alias="a")
    seed(conn, alias="b")
    sleeps: list[float] = []
    client = ok_client()

    rounds = run_keepalive_loop(
        conn,
        key,
        sleep=sleeps.append,
        clock=Clock(),
        client=client,
        rng=random.Random(3),
        max_rounds=1,
    )
    client.close()

    assert len(rounds[0].results) == 2
    # 两个账号之间错开一次
    assert len(sleeps) == 1
    assert MIN_INTERVAL_MINUTES * 60 <= sleeps[0] <= MAX_INTERVAL_MINUTES * 60


def test_interval_between_rounds_uses_jitter(
    conn: sqlite3.Connection, key: str
) -> None:
    seed(conn)
    sleeps: list[float] = []
    clock = Clock()
    client = ok_client()

    rounds = run_keepalive_loop(
        conn,
        key,
        sleep=lambda s: (sleeps.append(s), clock.advance(s)),
        clock=clock,
        client=client,
        rng=random.Random(9),
        due_interval_seconds=0.0,
        max_rounds=3,
    )
    client.close()

    assert len(rounds) == 3
    # 轮次之间 2 次睡眠
    assert len(sleeps) == 2
    for value in sleeps:
        assert MIN_INTERVAL_MINUTES * 60 <= value <= MAX_INTERVAL_MINUTES * 60


def test_interval_seconds_override(conn: sqlite3.Connection, key: str) -> None:
    seed(conn)
    sleeps: list[float] = []
    clock = Clock()
    client = ok_client()

    run_keepalive_loop(
        conn,
        key,
        sleep=lambda s: (sleeps.append(s), clock.advance(s)),
        clock=clock,
        client=client,
        interval_seconds=42.0,
        due_interval_seconds=0.0,
        max_rounds=2,
    )
    client.close()

    assert sleeps == [42.0]


def test_interval_source_receives_rng(
    conn: sqlite3.Connection, key: str
) -> None:
    seed(conn)
    seen: list[Any] = []

    def source(rng: Any) -> float:
        seen.append(rng)
        return 10.0

    sleeps: list[float] = []
    clock = Clock()
    client = ok_client()
    run_keepalive_loop(
        conn,
        key,
        sleep=lambda s: (sleeps.append(s), clock.advance(s)),
        clock=clock,
        client=client,
        rng=random.Random(5),
        interval_source=source,
        due_interval_seconds=0.0,
        max_rounds=2,
    )
    client.close()

    assert sleeps == [10.0]
    assert seen and isinstance(seen[0], random.Random)


def test_stop_event_exits_before_first_round(
    conn: sqlite3.Connection, key: str
) -> None:
    seed(conn)
    stop = StopEvent()
    stop.flag = True
    client = ok_client()

    rounds = run_keepalive_loop(
        conn,
        key,
        stop_event=stop,
        sleep=lambda _s: None,
        clock=Clock(),
        client=client,
        max_rounds=None,
    )
    client.close()

    assert rounds == []


def test_stop_event_stops_loop(conn: sqlite3.Connection, key: str) -> None:
    seed(conn)
    clock = Clock()
    client = ok_client()

    rounds = run_keepalive_loop(
        conn,
        key,
        stop_event=StopEvent(stop_after_checks=5),
        sleep=lambda s: clock.advance(s),
        clock=clock,
        client=client,
        due_interval_seconds=0.0,
    )
    client.close()

    assert len(rounds) == 2


def test_global_pause_skips_round(conn: sqlite3.Connection, key: str) -> None:
    seed(conn)
    client = ok_client()

    class Paused:
        paused = True

    rounds = run_keepalive_loop(
        conn,
        key,
        pool=Paused(),
        sleep=lambda _s: None,
        clock=Clock(),
        client=client,
        max_rounds=1,
    )
    client.close()

    assert len(rounds) == 1
    assert rounds[0].skipped is True
    assert rounds[0].results == []
    assert "暂停" in rounds[0].note


def test_is_paused_callback_skips_round(
    conn: sqlite3.Connection, key: str
) -> None:
    seed(conn)
    client = ok_client()

    rounds = run_keepalive_loop(
        conn,
        key,
        is_paused=lambda: True,
        sleep=lambda _s: None,
        clock=Clock(),
        client=client,
        max_rounds=1,
    )
    client.close()

    assert rounds[0].skipped is True


def test_paused_pool_with_resume_runs_again(
    conn: sqlite3.Connection, key: str
) -> None:
    seed(conn)
    client = ok_client()

    class Pool:
        def __init__(self) -> None:
            self.paused = True

    pool = Pool()
    clock = Clock()

    def sleep_and_resume(seconds: float) -> None:
        clock.advance(seconds)
        pool.paused = False

    rounds = run_keepalive_loop(
        conn,
        key,
        pool=pool,
        sleep=sleep_and_resume,
        clock=clock,
        client=client,
        interval_seconds=1.0,
        due_interval_seconds=0.0,
        max_rounds=2,
    )
    client.close()

    assert rounds[0].skipped is True
    assert rounds[1].skipped is False
    assert len(rounds[1].results) == 1


def test_due_accounts_respects_last_check(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(conn)
    store.mark_check(conn, aid)
    account = store.get_account(conn, aid)
    assert account is not None
    last = datetime.fromisoformat(account.last_check).timestamp()
    clock = Clock(last + 60.0)
    client = ok_client()

    rounds = run_keepalive_loop(
        conn,
        key,
        sleep=lambda _s: None,
        clock=clock,
        client=client,
        due_interval_seconds=3600.0,
        max_rounds=1,
    )
    client.close()

    # 距上次检查不足 1 小时 => 不到期
    assert rounds[0].results == []


def test_heartbeat_failure_recorded_in_round(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed(conn)
    client = httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(401, text="no"))
    )

    rounds = run_keepalive_loop(
        conn,
        key,
        sleep=lambda _s: None,
        clock=Clock(),
        client=client,
        max_rounds=1,
    )
    client.close()

    assert rounds[0].ok_count == 0
    assert rounds[0].results[0].kind == keepalive.RESULT_NEED_LOGIN
    account = store.get_account(conn, aid)
    assert account is not None and account.status == "need_login"


def test_on_round_callback(conn: sqlite3.Connection, key: str) -> None:
    seed(conn)
    seen: list[KeepaliveRound] = []
    client = ok_client()

    run_keepalive_loop(
        conn,
        key,
        sleep=lambda _s: None,
        clock=Clock(),
        client=client,
        on_round=seen.append,
        max_rounds=2,
        due_interval_seconds=0.0,
    )
    client.close()

    assert len(seen) == 2
    assert all(isinstance(r, KeepaliveRound) for r in seen)


def test_missing_account_is_skipped(
    conn: sqlite3.Connection, key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    seed(conn)
    client = ok_client()
    monkeypatch.setattr(
        keepalive, "due_accounts", lambda *a, **kw: [999]
    )

    rounds = run_keepalive_loop(
        conn,
        key,
        sleep=lambda _s: None,
        clock=Clock(),
        client=client,
        max_rounds=1,
    )
    client.close()

    assert rounds[0].results == []


def test_clock_defaults_do_not_require_injection(
    conn: sqlite3.Connection, key: str
) -> None:
    """不注入 clock 时用 time.time, 不会因参数缺失报错."""
    seed(conn)
    client = ok_client()

    rounds = run_keepalive_loop(
        conn,
        key,
        sleep=lambda _s: None,
        client=client,
        max_rounds=1,
    )
    client.close()

    assert len(rounds) == 1
    assert rounds[0].finished_at >= rounds[0].started_at
