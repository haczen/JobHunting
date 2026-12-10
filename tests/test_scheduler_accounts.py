"""调度器 + 账号池集成测试: 租号 / 换号重试 / 风控暂停 / 配额 (全部离线)."""

from __future__ import annotations

import sqlite3
from typing import Any, Callable, Iterator

import httpx
import pytest

from jobhunt import db, vault
from jobhunt.accounts import store as acct_store
from jobhunt.accounts.pool import SessionPool
from jobhunt.adapters import AdapterError, CaptchaRequired, NotLoggedIn
from jobhunt.adapters.base import PlatformAdapter
from jobhunt.config import Config
from jobhunt.models import JobRaw
from jobhunt.scheduler import Scheduler

SECRET = "SECRET_COOKIE_VALUE"


@pytest.fixture()
def key(monkeypatch: pytest.MonkeyPatch) -> str:
    k = vault.generate_key()
    monkeypatch.setenv(vault.ENV_KEY, k)
    return k


@pytest.fixture()
def conn() -> Iterator[sqlite3.Connection]:
    connection = db.connect(":memory:")
    acct_store.init_account_tables(connection)
    try:
        yield connection
    finally:
        connection.close()


def make_job(job_id: str) -> JobRaw:
    return JobRaw(
        platform="job51",
        job_id=job_id,
        title=f"岗位 {job_id}",
        company="示例公司",
        city="上海",
        salary_text="10-15K",
    )


def seed_account(
    conn: sqlite3.Connection,
    alias: str,
    *,
    quota: dict[str, int] | None = None,
) -> int:
    return acct_store.add_account(
        conn,
        "job51",
        alias,
        daily_quota=quota,
        credential={"cookies": {"sid": f"{SECRET}_{alias}"}},
    )


class ScriptAdapter(PlatformAdapter):
    """按脚本返回职位或抛异常的假适配器."""

    platform = "job51"

    def __init__(
        self,
        credential: dict[str, Any] | None = None,
        client: httpx.Client | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(credential, client, **kwargs)
        self.calls = 0
        self.script: list[list[JobRaw] | BaseException] = []
        self.default: list[JobRaw] = []

    def search(
        self, keyword: str, city: str = "", page: int = 1, page_size: int = 50
    ) -> list[JobRaw]:
        self.calls += 1
        if self.script:
            item = self.script.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item
        return list(self.default)


Factory = Callable[..., ScriptAdapter]


def build(
    conn: sqlite3.Connection,
    factory: Factory,
    *,
    key: str,
    pool: SessionPool | None = None,
    **kwargs: Any,
) -> Scheduler:
    return Scheduler(
        conn,
        Config(),
        platforms=["job51"],
        adapter_factory=factory,
        sleep=lambda _s: None,
        clock=lambda: 0.0,
        adapter_kwargs={},
        key=key,
        pool=pool,
        **kwargs,
    )


def recording_factory(
    adapter: ScriptAdapter,
) -> tuple[Factory, list[dict[str, Any] | None]]:
    """返回"永远给出同一个适配器"的工厂, 并记录每次收到的凭证."""
    seen: list[dict[str, Any] | None] = []

    def factory(
        platform: str,
        credential: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> ScriptAdapter:
        seen.append(credential)
        return adapter

    return factory, seen


def test_no_account_falls_back_to_anonymous(
    conn: sqlite3.Connection, key: str
) -> None:
    adapter = ScriptAdapter()
    adapter.default = [make_job("a")]
    factory, seen = recording_factory(adapter)
    sched = build(conn, factory, key=key)

    result = sched.run_once()[0]

    assert result.ok
    assert result.added == 1
    assert result.account_id is None
    assert seen == [None]
    assert adapter.credential == {}


def test_leased_account_credential_passed_to_adapter(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed_account(conn, "主号")
    adapter = ScriptAdapter()
    adapter.default = [make_job("a")]
    factory, seen = recording_factory(adapter)
    sched = build(conn, factory, key=key)

    result = sched.run_once()[0]

    assert result.ok
    assert result.account_id == aid
    assert result.account_alias == "主号"
    assert seen[0] is not None
    assert seen[0]["cookies"]["sid"] == f"{SECRET}_主号"


def test_credential_never_leaks_into_result_or_events(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed_account(conn, "主号")
    adapter = ScriptAdapter()
    adapter.script = [NotLoggedIn("401")]
    factory, _ = recording_factory(adapter)
    sched = build(conn, factory, key=key)

    result = sched.run_once()[0]

    blob = repr(result.as_dict()) + repr(result) + str(result.error)
    assert SECRET not in blob
    events = acct_store.list_events(conn, aid)
    assert events
    assert all(SECRET not in (e.get("detail") or "") for e in events)


def test_not_logged_in_marks_account_and_retries_next(
    conn: sqlite3.Connection, key: str
) -> None:
    first = seed_account(conn, "一号", quota={"search": 5})
    second = seed_account(conn, "二号", quota={"search": 5})
    acct_store.update_account(conn, first, health_score=99.0)
    acct_store.update_account(conn, second, health_score=90.0)

    seen: list[dict[str, Any] | None] = []

    def factory(
        platform: str,
        credential: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> ScriptAdapter:
        seen.append(credential)
        adapter = ScriptAdapter(credential, None)
        sid = (credential or {}).get("cookies", {}).get("sid", "")
        if sid.endswith("一号"):
            adapter.script = [NotLoggedIn("401 登录失效")]
        else:
            adapter.default = [make_job("ok")]
        return adapter

    sched = build(conn, factory, key=key)
    result = sched.run_once()[0]

    assert result.ok
    assert result.added == 1
    assert result.account_id == second
    assert len(seen) == 2

    bad = acct_store.get_account(conn, first)
    assert bad is not None and bad.status == "need_login"
    events = acct_store.list_events(conn, first)
    assert events and events[0]["kind"] == "expired"


def test_not_logged_in_exhausted_tries_reports_error(
    conn: sqlite3.Connection, key: str
) -> None:
    seed_account(conn, "一号")
    adapter = ScriptAdapter()
    adapter.script = [NotLoggedIn("401")]
    factory, _ = recording_factory(adapter)
    sched = build(conn, factory, key=key, max_account_tries=1)

    result = sched.run_once()[0]

    assert result.error.startswith("登录态失效")
    assert result.paused is False


def test_captcha_marks_account_and_pauses_platform(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed_account(conn, "一号")
    pauses: list[tuple[str, str]] = []
    adapter = ScriptAdapter()
    adapter.script = [CaptchaRequired("403 验证码")]
    factory, _ = recording_factory(adapter)
    sched = build(
        conn, factory, key=key, on_captcha=lambda p, r: pauses.append((p, r))
    )

    result = sched.run_once()[0]

    assert result.paused is True
    assert "风控" in result.error
    assert sched.is_paused("job51") is True
    assert pauses and pauses[0][0] == "job51"

    account = acct_store.get_account(conn, aid)
    assert account is not None and account.status == "captcha"
    events = acct_store.list_events(conn, aid)
    assert events and events[0]["kind"] == "captcha"

    calls_before = adapter.calls
    sched.run_once()
    assert adapter.calls == calls_before


def test_each_use_consumes_search_quota(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed_account(conn, "一号", quota={"search": 2})
    adapter = ScriptAdapter()
    adapter.default = [make_job("a")]
    factory, _ = recording_factory(adapter)
    sched = build(conn, factory, key=key)

    sched.run_once()
    account = acct_store.get_account(conn, aid)
    assert account is not None and account.used_for("search") == 1

    sched.run_once()
    account = acct_store.get_account(conn, aid)
    assert account is not None and account.used_for("search") == 2

    # 配额耗尽 => 退回匿名模式, 仍然能抓
    third = sched.run_once()[0]
    assert third.ok
    assert third.account_id is None
    account = acct_store.get_account(conn, aid)
    assert account is not None and account.used_for("search") == 2


def test_pool_paused_falls_back_to_anonymous(
    conn: sqlite3.Connection, key: str
) -> None:
    seed_account(conn, "一号")
    pool = SessionPool(
        conn,
        key=key,
        sleep=lambda _s: None,
        clock=lambda: 0.0,
        interval=lambda: 0.0,
        max_per_platform=10,
    )
    pool.pause_all("手动暂停")
    adapter = ScriptAdapter()
    adapter.default = [make_job("a")]
    factory, seen = recording_factory(adapter)
    sched = build(conn, factory, key=key, pool=pool)

    result = sched.run_once()[0]

    assert result.ok
    assert result.account_id is None
    assert seen == [None]


def test_use_accounts_false_skips_pool(
    conn: sqlite3.Connection, key: str
) -> None:
    seed_account(conn, "一号")
    adapter = ScriptAdapter()
    adapter.default = [make_job("a")]
    factory, seen = recording_factory(adapter)
    sched = build(conn, factory, key=key, use_accounts=False)

    result = sched.run_once()[0]

    assert result.ok
    assert result.account_id is None
    assert seen == [None]
    assert sched.pool is None


def test_successful_lease_marks_account_ok(
    conn: sqlite3.Connection, key: str
) -> None:
    aid = seed_account(conn, "一号")
    adapter = ScriptAdapter()
    adapter.default = [make_job("a")]
    factory, _ = recording_factory(adapter)
    sched = build(conn, factory, key=key)

    sched.run_once()

    account = acct_store.get_account(conn, aid)
    assert account is not None
    assert account.last_ok != ""


def test_adapters_package_exports_error_types() -> None:
    import jobhunt.adapters as pkg

    assert pkg.NotLoggedIn is NotLoggedIn
    assert pkg.AdapterError is AdapterError
    assert issubclass(NotLoggedIn, AdapterError)
    assert "NotLoggedIn" in pkg.__all__
    assert "AdapterError" in pkg.__all__
