"""账号池: 选号 / 配额 / 串行锁 / 限速 / 全局暂停.

核心用法::

    pool = SessionPool(conn)
    with pool.lease("zhipin", "search") as sess:
        sess.credential       # 解密后的凭证 (只在 with 块内有效)
        sess.cookies          # 会话 Cookie 副本
        sess.write_back(...)  # 把新 Cookie 回写成一版新凭证

选号规则 (docs/ACCOUNTS.md 第 4 节):

* 排除 ``need_login`` / ``captcha`` / ``limited`` / ``disabled``;
* 按健康分 + 剩余配额排序;
* ``prefer`` 指定账号 id 或别名时优先命中 (仍受状态/配额约束);
* 单账号串行 (每账号一把 ``threading.Lock``), 多账号可并行;
* 同一账号两次取用之间加随机间隔 (间隔函数可注入);
* 每平台并发上限;
* 全局暂停开关打开时一律拒绝取号.
"""

from __future__ import annotations

import random
import sqlite3
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Mapping

from . import health, store
from .models import (
    Account,
    NoAvailableAccount,
    PoolPaused,
    QuotaExceeded,
)

#: 同一账号两次取用之间的默认最小间隔 (秒)
DEFAULT_MIN_INTERVAL = 1.5
#: 默认随机抖动上限 (秒)
DEFAULT_JITTER = 1.0
#: 每平台默认并发上限
DEFAULT_MAX_PER_PLATFORM = 2


@dataclass
class Session:
    """一次租用得到的会话 (只在 ``with`` 块内有效)."""

    account: Account
    purpose: str
    #: 明文凭证: 只在 ``with`` 块内使用, ``repr`` 里不出现
    credential: dict[str, Any] = field(default_factory=dict, repr=False)
    _pool: "SessionPool | None" = field(default=None, repr=False)
    _released: bool = field(default=False, repr=False)

    # -- 便捷属性 ------------------------------------------------------
    @property
    def account_id(self) -> int:
        """账号 id."""
        return int(self.account.id or 0)

    @property
    def platform(self) -> str:
        """平台标识."""
        return self.account.platform

    @property
    def alias(self) -> str:
        """账号别名."""
        return self.account.alias

    @property
    def cookies(self) -> dict[str, str]:
        """当前凭证里的 Cookie 副本."""
        cookies = self.credential.get("cookies") or {}
        return dict(cookies) if isinstance(cookies, Mapping) else {}

    @property
    def headers(self) -> dict[str, str]:
        """当前凭证里的请求头副本."""
        headers = self.credential.get("headers") or {}
        return dict(headers) if isinstance(headers, Mapping) else {}

    @property
    def ua(self) -> str:
        """账号固定 UA."""
        return self.account.ua or str(self.credential.get("ua") or "")

    @property
    def proxy(self) -> str:
        """账号出口代理."""
        return self.account.proxy or str(self.credential.get("proxy") or "")

    # -- 回写 ----------------------------------------------------------
    def write_back(
        self,
        new_cookies: Mapping[str, str] | None = None,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> int | None:
        """把新 Cookie/请求头合并进凭证并加密存为新一版.

        :returns: 新版本号; 池未绑定或无可写内容时返回 ``None``.
        """
        if self._pool is None:
            return None
        changed = False
        if new_cookies:
            cookies = dict(self.credential.get("cookies") or {})
            for name, value in new_cookies.items():
                if value:
                    cookies[str(name)] = str(value)
                    changed = True
            self.credential["cookies"] = cookies
        if headers:
            merged = dict(self.credential.get("headers") or {})
            for name, value in headers.items():
                if value:
                    merged[str(name)] = str(value)
                    changed = True
            self.credential["headers"] = merged
        if not changed:
            return None
        return self._pool._save(self.account_id, self.credential)

    def mark_ok(self) -> None:
        """标记本次使用成功 (加分 + 刷新 last_ok)."""
        if self._pool is not None:
            self._pool._mark_ok(self.account_id)

    def mark_failed(self, *, refund: bool = True) -> None:
        """标记本次使用失败 (退配额 + 减分)."""
        if self._pool is not None:
            self._pool._mark_failed(
                self.account_id, self.purpose, refund=refund
            )

    def as_dict(self) -> dict[str, Any]:
        """返回不含凭证的会话描述 (日志/响应安全)."""
        return {
            "account_id": self.account_id,
            "platform": self.platform,
            "alias": self.alias,
            "purpose": self.purpose,
            "health_score": round(float(self.account.health_score), 1),
        }


class SessionPool:
    """多账号会话池."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        *,
        key: str | bytes | None = None,
        rng: random.Random | None = None,
        interval: Callable[[], float] | None = None,
        clock: Callable[[], float] | None = None,
        sleep: Callable[[float], None] | None = None,
        max_per_platform: int = DEFAULT_MAX_PER_PLATFORM,
        keep_revs: int = store.DEFAULT_KEEP_REVS,
        min_interval: float = DEFAULT_MIN_INTERVAL,
        jitter: float = DEFAULT_JITTER,
    ) -> None:
        """初始化.

        :param conn: 账号库连接 (会自动建表).
        :param key: Fernet 密钥; ``None`` 读 ``JH_KEY``.
        :param rng: 随机源, 便于测试确定化.
        :param interval: 两次取用之间的等待秒数生成函数 (默认 ``min_interval + jitter``).
        :param clock: 单调时钟函数.
        :param sleep: 睡眠函数.
        :param max_per_platform: 每平台并发上限 (``<=0`` 表示不限).
        :param keep_revs: 每个账号保留的凭证版本数.
        """
        self.conn = conn
        self.key = key
        self._rng = rng or random.Random()
        self._sleep = sleep or time.sleep
        self._clock = clock or time.monotonic
        self.max_per_platform = int(max_per_platform)
        self.keep_revs = int(keep_revs)
        self._min_interval = float(min_interval)
        self._jitter = float(jitter)
        self._interval = interval or self._default_interval

        self._paused = False
        self._pause_reason = ""

        self._lock = threading.Lock()
        self._account_locks: dict[int, threading.Lock] = {}
        self._last_used: dict[int, float] = {}
        self._platform_in_use: dict[str, int] = {}
        self._usage: dict[int, int] = {}

        store.init_account_tables(conn)

    # ------------------------------------------------------------------
    # 配置 / 暂停
    # ------------------------------------------------------------------
    def _default_interval(self) -> float:
        """默认等待间隔: 最小间隔 + 随机抖动."""
        return self._min_interval + self._rng.uniform(0.0, self._jitter)

    @property
    def paused(self) -> bool:
        """全局是否暂停."""
        return self._paused

    @property
    def pause_reason(self) -> str:
        """全局暂停原因."""
        return self._pause_reason

    def pause_all(self, reason: str = "") -> None:
        """一键暂停所有自动动作."""
        self._paused = True
        self._pause_reason = reason or "手动暂停"

    def resume_all(self) -> bool:
        """恢复所有自动动作, 返回之前是否处于暂停."""
        was = self._paused
        self._paused = False
        self._pause_reason = ""
        return was

    # ------------------------------------------------------------------
    # 选号
    # ------------------------------------------------------------------
    def _account_lock(self, account_id: int) -> threading.Lock:
        """取 (或新建) 某账号的串行锁."""
        with self._lock:
            lock = self._account_locks.get(account_id)
            if lock is None:
                lock = threading.Lock()
                self._account_locks[account_id] = lock
            return lock

    def candidates(
        self, platform: str, purpose: str
    ) -> list[Account]:
        """返回该平台下当前可用的账号, 已按优先级排序."""
        accounts = [
            a
            for a in store.list_accounts(self.conn, platform=platform)
            if a.is_usable() and a.id is not None
        ]
        usable: list[Account] = []
        for account in accounts:
            remaining = store.remaining_quota(self.conn, account)
            if remaining.get(purpose, 0) > 0:
                usable.append(account)
        return sorted(usable, key=health.rank_key, reverse=True)

    def _pick(
        self, platform: str, purpose: str, prefer: Any
    ) -> Account:
        """按优先级挑一个账号 (不做配额扣减)."""
        candidates = self.candidates(platform, purpose)
        if not candidates:
            raise NoAvailableAccount(
                f"平台 {platform} 没有可用于 {purpose} 的账号"
            )

        if prefer is not None:
            preferred = self._match_prefer(candidates, prefer)
            if preferred is not None:
                return preferred
            raise NoAvailableAccount(
                f"指定账号不可用: {prefer!r} (平台 {platform}, 用途 {purpose})"
            )

        # 优先挑当前未被占用的账号, 减少串行等待
        with self._lock:
            free = [
                a
                for a in candidates
                if not self._account_locks.get(int(a.id or 0), threading.Lock()).locked()
            ]
        return (free or candidates)[0]

    @staticmethod
    def _match_prefer(
        candidates: list[Account], prefer: Any
    ) -> Account | None:
        """在候选里按 id / 别名匹配 ``prefer``."""
        if isinstance(prefer, Account):
            for account in candidates:
                if account.id == prefer.id:
                    return account
            return None
        text = str(prefer).strip()
        if not text:
            return None
        if text.isdigit():
            want = int(text)
            for account in candidates:
                if int(account.id or 0) == want:
                    return account
        for account in candidates:
            if account.alias == text:
                return account
        return None

    # ------------------------------------------------------------------
    # 租用
    # ------------------------------------------------------------------
    @contextmanager
    def lease(
        self,
        platform: str,
        purpose: str,
        prefer: Any = None,
        *,
        amount: int = 1,
    ) -> Iterator[Session]:
        """租用一个账号会话 (上下文管理器).

        :param platform: 平台标识.
        :param purpose: 用途 (``search`` / ``detail`` / ``greet`` / ``apply``).
        :param prefer: 优先账号 (id 或别名).
        :param amount: 本次占用配额数.
        :raises PoolPaused: 全局暂停中.
        :raises NoAvailableAccount: 没有可用账号.
        :raises QuotaExceeded: 选中账号配额不足.
        """
        if self._paused:
            raise PoolPaused(f"账号池已暂停: {self._pause_reason}")

        account = self._pick(platform, purpose, prefer)
        account_id = int(account.id or 0)

        # 每平台并发上限
        with self._lock:
            in_use = self._platform_in_use.get(platform, 0)
            if self.max_per_platform > 0 and in_use >= self.max_per_platform:
                raise NoAvailableAccount(
                    f"平台 {platform} 并发已达上限 {self.max_per_platform}"
                )
            self._platform_in_use[platform] = in_use + 1

        lock = self._account_lock(account_id)
        acquired = False
        try:
            # 单账号串行
            lock.acquire()
            acquired = True

            # 同一账号的随机间隔
            self._wait_interval(account_id)

            # 配额扣减
            try:
                store.consume_quota(
                    self.conn, account_id, purpose, max(1, int(amount))
                )
            except ValueError as exc:
                raise QuotaExceeded(str(exc)) from exc

            credential = store.load_credential(
                self.conn, account_id, key=self.key
            ) or {}

            session = Session(
                account=account,
                purpose=purpose,
                credential=credential,
                _pool=self,
            )
            with self._lock:
                self._usage[account_id] = self._usage.get(account_id, 0) + 1
            try:
                yield session
            finally:
                session._released = True
                self._last_used[account_id] = self._clock()
        finally:
            if acquired:
                lock.release()
            with self._lock:
                self._platform_in_use[platform] = max(
                    0, self._platform_in_use.get(platform, 1) - 1
                )

    def _wait_interval(self, account_id: int) -> None:
        """同一账号两次取用之间睡眠补齐间隔."""
        last = self._last_used.get(account_id)
        if last is None:
            return
        wait = self._interval()
        elapsed = self._clock() - last
        if elapsed < wait:
            self._sleep(wait - elapsed)

    # ------------------------------------------------------------------
    # 内部回写 / 计分
    # ------------------------------------------------------------------
    def _save(
        self, account_id: int, credential: Mapping[str, Any]
    ) -> int:
        """加密保存一版凭证."""
        return store.save_credential(
            self.conn,
            account_id,
            dict(credential),
            key=self.key,
            keep=self.keep_revs,
        )

    def _mark_ok(self, account_id: int) -> None:
        """成功: 加分 + 刷新 last_ok."""
        store.mark_ok(self.conn, account_id)

    def _mark_failed(
        self, account_id: int, purpose: str, *, refund: bool = True
    ) -> None:
        """失败: 退配额 + 减分."""
        if refund:
            store.release_quota(self.conn, account_id, purpose)
        account = store.get_account(self.conn, account_id)
        if account is None:
            return
        new_score = health.apply_result(
            account.health_score, ok=False, http_status=None
        )
        store.update_account(self.conn, account_id, health_score=new_score)

    # ------------------------------------------------------------------
    # 观测
    # ------------------------------------------------------------------
    def stats(self) -> dict[str, Any]:
        """返回账号池运行状态 (不含凭证)."""
        accounts = store.list_accounts(self.conn)
        by_status: dict[str, int] = {}
        for account in accounts:
            by_status[account.status] = by_status.get(account.status, 0) + 1
        with self._lock:
            in_use = dict(self._platform_in_use)
            usage = dict(self._usage)
        return {
            "paused": self._paused,
            "pause_reason": self._pause_reason,
            "accounts": len(accounts),
            "by_status": by_status,
            "in_use": in_use,
            "usage": usage,
            "max_per_platform": self.max_per_platform,
        }
