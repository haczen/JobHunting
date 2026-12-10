"""后台保活 (心跳) 循环.

把 :mod:`jobhunt.accounts.keepalive` 的单次心跳包装成一个可长期运行的循环:

* 每轮用 :func:`jobhunt.accounts.keepalive.due_accounts` 找出到期账号;
* 逐个账号跑 L1 心跳, 账号之间按 20-40 分钟随机抖动错开;
* ``sleep`` / ``clock`` / ``client`` / ``rng`` 全部可注入, 测试不联网、不真等;
* ``stop_event`` 提供 ``is_set()`` 时每轮前检查, 支持优雅退出;
* 全局暂停开关 (:class:`jobhunt.accounts.pool.SessionPool` 的 ``pause_all``)
  打开时整轮跳过, 只保留等待.
"""

from __future__ import annotations

import random
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx

from .accounts import keepalive
from .accounts.keepalive import HeartbeatResult

#: 默认每轮之间等待的秒数来源 (20-40 分钟随机抖动)
DEFAULT_INTERVAL_SOURCE = keepalive.next_delay_seconds


@dataclass
class KeepaliveRound:
    """一轮保活的结果汇总."""

    results: list[HeartbeatResult] = field(default_factory=list)
    started_at: float = 0.0
    finished_at: float = 0.0
    skipped: bool = False
    note: str = ""

    @property
    def ok_count(self) -> int:
        """本轮成功数."""
        return sum(1 for r in self.results if r.ok)

    @property
    def account_ids(self) -> list[int]:
        """本轮实际心跳的账号 id."""
        return [r.account_id for r in self.results]


def _is_set(stop_event: Any | None) -> bool:
    """安全判断停止信号是否已置位."""
    if stop_event is None:
        return False
    is_set = getattr(stop_event, "is_set", None)
    if callable(is_set):
        try:
            return bool(is_set())
        except Exception:  # noqa: BLE001 - 停止信号异常按未停止处理
            return False
    return False


def _paused(pool: Any | None, is_paused: Callable[[], bool] | None) -> bool:
    """全局暂停开关是否生效."""
    if is_paused is not None:
        try:
            if is_paused():
                return True
        except Exception:  # noqa: BLE001
            pass
    if pool is not None:
        try:
            return bool(getattr(pool, "paused", False))
        except Exception:  # noqa: BLE001
            return False
    return False


def run_keepalive_loop(
    conn: sqlite3.Connection,
    key: str | bytes | None = None,
    *,
    stop_event: Any | None = None,
    sleep: Callable[[float], None] | None = None,
    clock: Callable[[], float] | None = None,
    client: httpx.Client | None = None,
    rng: random.Random | None = None,
    pool: Any | None = None,
    is_paused: Callable[[], bool] | None = None,
    interval_seconds: float | None = None,
    due_interval_seconds: float | None = None,
    interval_source: Callable[..., float] | None = None,
    on_round: Callable[[KeepaliveRound], None] | None = None,
    max_rounds: int | None = None,
) -> list[KeepaliveRound]:
    """保活主循环: 按随机抖动逐个账号心跳, 直到 ``stop_event`` 置位.

    :param conn: 账号库连接.
    :param key: Fernet 密钥; ``None`` 时读 ``JH_KEY``.
    :param stop_event: 停止信号 (提供 ``is_set()`` 即可).
    :param sleep: 睡眠函数, 测试可注入空实现.
    :param clock: 时钟函数, 返回**纪元秒** (用于 ``due_accounts`` 判到期).
    :param client: 可注入的 ``httpx.Client`` (测试用 MockTransport).
    :param rng: 随机源, 便于测试确定化.
    :param pool: 账号池; 其 ``paused`` 为真时整轮跳过.
    :param is_paused: 额外的全局暂停判断函数.
    :param interval_seconds: 固定轮次间隔 (覆盖随机抖动), 测试用.
    :param due_interval_seconds: 判到期的间隔; ``None`` 用 keepalive 默认值.
    :param interval_source: 间隔生成函数 (默认 20-40 分钟随机抖动).
    :param on_round: 每轮结束后的回调.
    :param max_rounds: 最多跑几轮, ``None`` 表示无限 (测试用有限值).
    :returns: 每轮 :class:`KeepaliveRound` 的列表.
    """
    do_sleep = sleep or time.sleep
    if sleep is None:
        wait = getattr(stop_event, "wait", None)
        if callable(wait):
            # 用 stop_event.wait 睡眠: 置位后立刻醒来, 支持优雅退出
            def do_sleep(seconds: float) -> None:  # type: ignore[misc]
                wait(max(0.0, float(seconds)))

    do_clock = clock or time.time
    gen = rng or random.Random()
    source = interval_source or DEFAULT_INTERVAL_SOURCE

    def _delay() -> float:
        if interval_seconds is not None:
            return max(0.0, float(interval_seconds))
        try:
            return max(0.0, float(source(gen)))
        except TypeError:  # 注入的 source 不接收 rng
            return max(0.0, float(source()))  # type: ignore[call-arg]

    history: list[KeepaliveRound] = []
    rounds = 0
    while max_rounds is None or rounds < max_rounds:
        if _is_set(stop_event):
            break

        started = do_clock()
        current = KeepaliveRound(started_at=started)

        if _paused(pool, is_paused):
            current.skipped = True
            current.note = "全局暂停中, 跳过本轮心跳"
        else:
            due = keepalive.due_accounts(
                conn,
                now_ts=do_clock(),
                interval_seconds=due_interval_seconds,
            )
            for index, account_id in enumerate(due):
                if _is_set(stop_event):
                    break
                if index:
                    # 账号之间错开, 避免同时打平台
                    do_sleep(_delay())
                try:
                    current.results.append(
                        keepalive.run_heartbeat(
                            conn,
                            account_id,
                            client=client,
                            key=key,
                            sleep=do_sleep,
                            clock=do_clock,
                        )
                    )
                except ValueError:
                    # 账号在循环途中被删掉: 跳过
                    continue

        current.finished_at = do_clock()
        history.append(current)
        if on_round is not None:
            on_round(current)

        rounds += 1
        if max_rounds is not None and rounds >= max_rounds:
            break
        if _is_set(stop_event):
            break
        do_sleep(_delay())

    return history
