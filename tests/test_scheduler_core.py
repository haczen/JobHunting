"""调度器测试: 周期嗅探、限速注入、验证码暂停、时钟注入 (全部离线)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from jobhunt import db
from jobhunt.adapters import CaptchaRequired
from jobhunt.adapters.base import PlatformAdapter
from jobhunt.config import Config
from jobhunt.models import Intent, JobRaw
from jobhunt.scheduler import DEFAULT_PLATFORMS, Scheduler, SniffResult, run_once


class FakeAdapter(PlatformAdapter):
    """离线假适配器: 按预设脚本返回职位或抛异常."""

    platform = "fake"

    def __init__(
        self,
        credential: dict[str, Any] | None = None,
        client: httpx.Client | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(credential, client, **kwargs)
        self.calls: list[tuple[str, str, int, int]] = []
        self.script: list[list[JobRaw] | Exception] = []
        self.default: list[JobRaw] = []

    def search(
        self, keyword: str, city: str = "", page: int = 1, page_size: int = 50
    ) -> list[JobRaw]:
        self.calls.append((keyword, city, page, page_size))
        if self.script:
            item = self.script.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return list(self.default)


def make_job(job_id: str, **kwargs: Any) -> JobRaw:
    """构造一条最小可入库的职位."""
    base: dict[str, Any] = dict(
        platform="fake",
        job_id=job_id,
        title=f"岗位 {job_id}",
        company="示例公司",
        city="上海",
        salary_text="10-15K",
    )
    base.update(kwargs)
    return JobRaw(**base)


@pytest.fixture()
def conn():
    connection = db.connect(":memory:")
    yield connection
    connection.close()


def build_scheduler(
    conn, adapter: FakeAdapter, **kwargs: Any
) -> tuple[Scheduler, list[float], list[float]]:
    """构造注入了假适配器、假睡眠与假时钟的调度器."""
    sleeps: list[float] = []
    ticks: list[float] = [0.0]

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        ticks[0] += seconds

    def fake_clock() -> float:
        return ticks[0]

    sched = Scheduler(
        conn,
        Config(),
        platforms=["fake"],
        adapter_factory=lambda *a, **kw: adapter,
        sleep=fake_sleep,
        clock=fake_clock,
        adapter_kwargs={},
        **kwargs,
    )
    return sched, sleeps, ticks


def test_default_platforms_is_job51() -> None:
    assert DEFAULT_PLATFORMS == ("job51",)


def test_run_once_persists_jobs(conn) -> None:
    adapter = FakeAdapter()
    adapter.default = [make_job("a"), make_job("b")]
    sched, _, _ = build_scheduler(conn, adapter)

    results = sched.run_once(keyword="Python", city="上海")

    assert len(results) == 1
    assert results[0].fetched == 2
    assert results[0].added == 2
    assert results[0].updated == 0
    assert results[0].ok
    assert db.count_jobs(conn) == 2
    assert adapter.calls == [("Python", "上海", 1, 50)]


def test_second_run_counts_as_updated(conn) -> None:
    adapter = FakeAdapter()
    adapter.default = [make_job("a")]
    sched, _, _ = build_scheduler(conn, adapter)

    sched.run_once()
    second = sched.run_once()[0]

    assert second.fetched == 1
    assert second.added == 0
    assert second.updated == 1
    assert db.count_jobs(conn) == 1


def test_pagination_stops_on_short_page(conn) -> None:
    adapter = FakeAdapter()
    adapter.script = [
        [make_job(f"p1_{i}") for i in range(3)],
        [make_job(f"p2_{i}") for i in range(1)],
    ]
    sched, _, _ = build_scheduler(conn, adapter)

    result = sched.sniff_platform("fake", page_size=3, max_pages=5)

    assert result.fetched == 4
    assert len(adapter.calls) == 2
    assert [c[2] for c in adapter.calls] == [1, 2]


def test_captcha_pauses_platform_and_skips_next_round(conn) -> None:
    adapter = FakeAdapter()
    adapter.script = [CaptchaRequired("403 验证码")]
    pauses: list[tuple[str, str]] = []
    sched, _, _ = build_scheduler(
        conn, adapter, on_captcha=lambda p, r: pauses.append((p, r))
    )

    first = sched.run_once()
    assert first[0].paused is True
    assert "风控" in first[0].error
    assert sched.is_paused("fake") is True
    assert pauses and pauses[0][0] == "fake"
    assert adapter.calls == [("", "", 1, 50)]

    # 下一轮直接跳过, 不再调用适配器
    second = sched.run_once()
    assert second[0].paused is True
    assert len(adapter.calls) == 1
    assert db.count_jobs(conn) == 0

    # 显式恢复后继续抓取
    assert sched.resume("fake") is True
    adapter.default = [make_job("after")]
    third = sched.run_once()
    assert third[0].paused is False
    assert third[0].added == 1
    assert len(adapter.calls) == 2


def test_unimplemented_platform_records_error(conn) -> None:
    class Stub(FakeAdapter):
        def search(self, keyword: str, city: str = "", page: int = 1, page_size: int = 50):
            raise NotImplementedError("还没做")

    sched, _, _ = build_scheduler(conn, Stub())
    result = sched.run_once()[0]

    assert result.error.startswith("平台未实现")
    assert result.paused is False


def test_network_error_recorded(conn) -> None:
    adapter = FakeAdapter()
    adapter.script = [httpx.ConnectError("boom")]
    sched, _, _ = build_scheduler(conn, adapter)

    result = sched.run_once()[0]
    assert result.error.startswith("网络错误")
    assert not sched.is_paused("fake")


def test_unexpected_adapter_exception_is_isolated(conn) -> None:
    class Weird(FakeAdapter):
        def search(self, keyword: str, city: str = "", page: int = 1, page_size: int = 50):
            raise RuntimeError("意料之外")

    sched, _, _ = build_scheduler(conn, Weird())
    result = sched.run_once()[0]

    assert result.error.startswith("适配器异常")
    assert result.paused is False


def test_adapter_construction_failure_is_reported(conn) -> None:
    def bad_factory(*args: Any, **kwargs: Any):
        raise RuntimeError("构造炸了")

    sched = Scheduler(
        conn,
        Config(),
        platforms=["fake"],
        adapter_factory=bad_factory,
        adapter_kwargs={},
    )
    result = sched.run_once()[0]

    assert result.error.startswith("适配器构造失败")
    assert result.fetched == 0


def test_unknown_platform_reports_value_error(conn) -> None:
    sched = Scheduler(conn, Config(), platforms=["nope"], adapter_kwargs={})
    result = sched.run_once()[0]
    assert "未知平台" in result.error


def test_run_forever_sleeps_between_rounds_only(conn) -> None:
    adapter = FakeAdapter()
    adapter.default = [make_job("a")]
    sched, sleeps, ticks = build_scheduler(conn, adapter)

    history = sched.run_forever(interval_minutes=2, iterations=3)

    assert len(history) == 3
    assert sleeps == [120.0, 120.0]
    assert ticks[0] == 240.0


def test_run_forever_respects_stop_event(conn) -> None:
    adapter = FakeAdapter()

    class Stop:
        def __init__(self) -> None:
            self.calls = 0

        def is_set(self) -> bool:
            self.calls += 1
            return self.calls > 2

    sched, _, _ = build_scheduler(conn, adapter)
    history = sched.run_forever(interval_minutes=1, stop_event=Stop())

    assert len(history) == 2


def test_run_round_timestamps_from_injected_clock(conn) -> None:
    adapter = FakeAdapter()
    adapter.default = [make_job("a")]
    sched, _, _ = build_scheduler(conn, adapter)

    run = sched.run_round()
    assert run.fetched == 1
    assert run.added == 1
    assert run.started_at == 0.0
    assert run.finished_at == 0.0
    assert sched.last_run_at == 0.0


def test_intents_drive_keyword_city_pairs(conn) -> None:
    adapter = FakeAdapter()
    sched, _, _ = build_scheduler(conn, adapter)

    results = sched.run_once(
        keyword="忽略我",
        city="忽略",
        intents=[Intent(keyword="Python", city="上海"), Intent(keyword="Go", city="北京")],
    )

    assert len(results) == 2
    assert [(c[0], c[1]) for c in adapter.calls] == [
        ("Python", "上海"),
        ("Go", "北京"),
    ]


def test_multiple_platforms_iterate_in_order(conn) -> None:
    adapters = {"fake": FakeAdapter(), "fake2": FakeAdapter()}
    sched = Scheduler(
        conn,
        Config(),
        platforms=["fake", "fake2"],
        adapter_factory=lambda platform, *a, **kw: adapters[platform],
        sleep=lambda _s: None,
        adapter_kwargs={},
    )

    results = sched.run_once()

    assert [r.platform for r in results] == ["fake", "fake2"]


def test_on_result_callback_fires(conn) -> None:
    seen: list[SniffResult] = []
    adapter = FakeAdapter()
    adapter.default = [make_job("a")]
    sched, _, _ = build_scheduler(conn, adapter, on_result=seen.append)

    sched.run_once()
    assert len(seen) == 1
    assert seen[0].added == 1


def test_pause_and_resume_return_values(conn) -> None:
    sched = Scheduler(conn, Config(), platforms=["fake"], adapter_kwargs={})
    assert sched.resume("fake") is False
    sched.pause("fake")
    assert sched.paused_platforms == {"fake": "触发风控"}
    assert sched.is_paused("fake") is True
    assert sched.resume("fake") is True


def test_module_level_run_once_helper(conn) -> None:
    class One(FakeAdapter):
        def __init__(self, *a: Any, **kw: Any) -> None:
            super().__init__(*a, **kw)
            self.default = [make_job("x")]

    import jobhunt.scheduler as mod

    original = mod.get_adapter
    mod.get_adapter = lambda platform, *a, **kw: One(*a, **kw)  # type: ignore[assignment]
    try:
        results = run_once(conn, Config(), platforms=["fake"], keyword="k")
    finally:
        mod.get_adapter = original

    assert results[0].added == 1
