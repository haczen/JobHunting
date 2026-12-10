"""定时嗅探调度器.

职责:

* 按平台顺序执行一次或多次 ``search`` 抓取, 结果经 :func:`jobhunt.db.upsert_job`
  落库, 并统计新增/更新条数;
* 平台在账号库里有可用账号时, 通过 :class:`jobhunt.accounts.pool.SessionPool`
  租号, 用 :func:`jobhunt.accounts.store.load_credential` 解出明文凭证交给
  适配器 (明文只在本次请求内使用, 不写日志、不进 :class:`SniffResult`);
* 单平台触发 :class:`jobhunt.adapters.NotLoggedIn` 时把该账号置
  ``need_login`` 并写事件, 然后换下一个账号重试;
* 单平台触发 :class:`jobhunt.adapters.CaptchaRequired` 时把账号置
  ``captcha`` 并**暂停该平台**, 后续轮次直接跳过, 直到显式
  :meth:`Scheduler.resume`;
* 睡眠函数与时钟均可注入, 测试中不产生真实等待;
* 适配器通过 ``adapter_factory`` 注入, 便于用假适配器做离线测试.
"""

from __future__ import annotations

import random
import sqlite3
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

import httpx

from . import db
from .accounts import store as account_store
from .accounts.models import (
    NoAvailableAccount,
    PoolPaused,
    QuotaExceeded,
)
from .accounts.pool import Session, SessionPool
from .adapters import CaptchaRequired, NotLoggedIn, get_adapter
from .adapters.base import PlatformAdapter
from .config import Config
from .models import Intent, JobRaw

#: 默认嗅探平台 (其余平台多为占位适配器)
DEFAULT_PLATFORMS: tuple[str, ...] = ("job51",)

#: 单平台一次嗅探最多换几个账号重试
DEFAULT_MAX_ACCOUNT_TRIES = 3


@dataclass
class SniffResult:
    """单个 (平台, 关键词) 组合的一次抓取结果.

    ``account_id`` / ``account_alias`` 只是账号元数据, 不含任何凭证值.
    """

    platform: str
    keyword: str = ""
    city: str = ""
    fetched: int = 0
    added: int = 0
    updated: int = 0
    error: str = ""
    paused: bool = False
    account_id: int | None = None
    account_alias: str = ""

    @property
    def ok(self) -> bool:
        """是否无错误完成."""
        return not self.error

    def as_dict(self) -> dict[str, Any]:
        """转成可 JSON 序列化的字典 (绝不含凭证)."""
        return {
            "platform": self.platform,
            "keyword": self.keyword,
            "city": self.city,
            "fetched": self.fetched,
            "added": self.added,
            "updated": self.updated,
            "error": self.error,
            "paused": self.paused,
            "account_id": self.account_id,
            "account_alias": self.account_alias,
        }


@dataclass
class SniffRun:
    """一次完整轮次 (所有平台) 的汇总."""

    results: list[SniffResult] = field(default_factory=list)
    started_at: float = 0.0
    finished_at: float = 0.0

    @property
    def fetched(self) -> int:
        """本轮抓取条数合计."""
        return sum(r.fetched for r in self.results)

    @property
    def added(self) -> int:
        """本轮新增条数合计."""
        return sum(r.added for r in self.results)

    @property
    def updated(self) -> int:
        """本轮更新条数合计."""
        return sum(r.updated for r in self.results)

    @property
    def errors(self) -> list[SniffResult]:
        """本轮出错的结果."""
        return [r for r in self.results if r.error]


class Scheduler:
    """多平台定时嗅探调度器."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        config: Config | None = None,
        *,
        platforms: Sequence[str] | None = None,
        adapter_factory: Callable[..., PlatformAdapter] | None = None,
        sleep: Callable[[float], None] | None = None,
        clock: Callable[[], float] | None = None,
        client: httpx.Client | None = None,
        on_captcha: Callable[[str, str], None] | None = None,
        on_result: Callable[[SniffResult], None] | None = None,
        adapter_kwargs: dict[str, Any] | None = None,
        pool: SessionPool | None = None,
        key: str | bytes | None = None,
        use_accounts: bool = True,
        max_account_tries: int = DEFAULT_MAX_ACCOUNT_TRIES,
        rng: random.Random | None = None,
    ) -> None:
        """初始化调度器.

        :param conn: 已打开的 SQLite 连接.
        :param config: 应用配置, ``None`` 时用默认值.
        :param platforms: 参与嗅探的平台列表, ``None`` 时用 ``DEFAULT_PLATFORMS``.
        :param adapter_factory: 适配器工厂, 签名同
            :func:`jobhunt.adapters.get_adapter`; ``None`` 时用真实注册表.
        :param sleep: 睡眠函数 (测试可注入空实现).
        :param clock: 单调时钟函数, 用于记录轮次时间戳.
        :param client: 可注入的 ``httpx.Client`` (测试用 MockTransport).
        :param on_captcha: 平台被暂停时的回调 ``(platform, reason)``.
        :param on_result: 每次 ``SniffResult`` 产出时的回调.
        :param adapter_kwargs: 透传给适配器构造函数的额外参数;
            ``None`` 时按配置生成限速参数并复用 ``sleep``.
        :param pool: 账号池; ``None`` 且 ``use_accounts`` 为真时按需自建.
        :param key: 凭证解密密钥 (Fernet); ``None`` 时读 ``JH_KEY``.
        :param use_accounts: 是否允许租号; ``False`` 时恒为匿名模式.
        :param max_account_tries: 登录失效时最多换几个账号重试.
        :param rng: 随机源, 便于测试确定化.
        """
        self.conn = conn
        self.config = config or Config()
        self.platforms: list[str] = list(platforms or DEFAULT_PLATFORMS)
        self._factory = adapter_factory or get_adapter
        self._sleep = sleep or time.sleep
        self._clock = clock or time.monotonic
        self._client = client
        self._on_captcha = on_captcha
        self._on_result = on_result
        self._paused: dict[str, str] = {}
        self.last_run_at: float | None = None

        self._pool = pool
        self._key = key
        self._rng = rng
        self.use_accounts = bool(use_accounts)
        self.max_account_tries = max(1, int(max_account_tries))

        if adapter_kwargs is None:
            self._adapter_kwargs: dict[str, Any] = {
                "throttle_interval": float(self.config.throttle_min_interval),
                "throttle_jitter": float(self.config.throttle_jitter),
                "sleep": self._sleep,
            }
        else:
            self._adapter_kwargs = dict(adapter_kwargs)

    # ------------------------------------------------------------------
    # 暂停 / 恢复
    # ------------------------------------------------------------------
    @property
    def paused_platforms(self) -> dict[str, str]:
        """当前被暂停的平台及原因 (副本)."""
        return dict(self._paused)

    def is_paused(self, platform: str) -> bool:
        """判断平台是否处于暂停状态."""
        return platform in self._paused

    def pause(self, platform: str, reason: str = "") -> None:
        """暂停某个平台并触发回调."""
        self._paused[platform] = reason or "触发风控"
        if self._on_captcha is not None:
            self._on_captcha(platform, self._paused[platform])

    def resume(self, platform: str) -> bool:
        """解除暂停, 返回之前是否处于暂停状态."""
        return self._paused.pop(platform, None) is not None

    # ------------------------------------------------------------------
    # 账号池
    # ------------------------------------------------------------------
    @property
    def pool(self) -> SessionPool | None:
        """当前账号池 (可能为 ``None``)."""
        return self._pool

    def _ensure_pool(self) -> SessionPool | None:
        """按需构造账号池; 不允许租号时返回 ``None``."""
        if not self.use_accounts:
            return None
        if self._pool is None:
            self._pool = SessionPool(
                self.conn,
                key=self._key,
                rng=self._rng,
                sleep=self._sleep,
                clock=self._clock,
            )
        return self._pool

    def _has_accounts(self, platform: str) -> bool:
        """账号库里是否有该平台当前可租的账号 (全局暂停时视为没有)."""
        pool = self._ensure_pool()
        if pool is None:
            return False
        try:
            if getattr(pool, "paused", False):
                return False
            return bool(pool.candidates(platform, "search"))
        except Exception:  # noqa: BLE001 - 账号层异常不阻断匿名嗅探
            return False

    def _credential_for(self, session: Session) -> dict[str, Any]:
        """解密租到的账号凭证 (失败时退回会话内已解密副本)."""
        credential: dict[str, Any] | None = None
        try:
            credential = account_store.load_credential(
                self.conn, session.account_id, key=self._key
            )
        except Exception:  # noqa: BLE001 - 解密失败按空凭证处理
            credential = None
        if not credential:
            credential = dict(session.credential or {})
        return credential

    # ------------------------------------------------------------------
    # 适配器
    # ------------------------------------------------------------------
    def make_adapter(
        self,
        platform: str,
        credential: dict[str, Any] | None = None,
    ) -> PlatformAdapter:
        """按平台构造适配器 (匿名模式 ``credential`` 为 ``None``)."""
        return self._factory(
            platform, credential, client=self._client, **self._adapter_kwargs
        )

    # ------------------------------------------------------------------
    # 单平台嗅探
    # ------------------------------------------------------------------
    def sniff_platform(
        self,
        platform: str,
        keyword: str = "",
        city: str = "",
        page_size: int = 50,
        max_pages: int = 1,
    ) -> SniffResult:
        """抓取单个平台的一到多页职位并落库.

        :param platform: 平台标识.
        :param keyword: 搜索关键词, 空表示平台默认推荐流.
        :param city: 城市过滤 (部分平台忽略).
        :param page_size: 每页条数.
        :param max_pages: 最多翻页数 (>=1).
        :returns: :class:`SniffResult`.
        """
        result = SniffResult(platform=platform, keyword=keyword, city=city)

        if self.is_paused(platform):
            result.error = f"平台已暂停: {self._paused[platform]}"
            result.paused = True
            self._emit(result)
            return result

        self._run_platform(
            result,
            page_size=max(1, int(page_size)),
            max_pages=max(1, int(max_pages)),
        )
        self._emit(result)
        return result

    def _run_platform(
        self, result: SniffResult, *, page_size: int, max_pages: int
    ) -> None:
        """执行单平台抓取, 处理租号 / 换号重试 / 风控暂停.

        每次 ``pool.lease(..., 'search')`` 都会扣减一次 search 配额; 凭证
        明文只在适配器实例内存在, 不写日志也不进 :class:`SniffResult`.
        """
        platform = result.platform
        tried_accounts: list[int] = []

        while True:
            session: Session | None = None
            credential: dict[str, Any] | None = None
            want_account = (
                self._has_accounts(platform)
                and len(tried_accounts) < self.max_account_tries
            )

            with ExitStack() as stack:
                if want_account:
                    pool = self._ensure_pool()
                    try:
                        if pool is not None:
                            session = stack.enter_context(
                                pool.lease(platform, "search")
                            )
                    except (NoAvailableAccount, PoolPaused, QuotaExceeded):
                        # 账号层暂时没号: 退回匿名模式, 不影响嗅探
                        session = None

                if session is not None:
                    result.account_id = session.account_id
                    result.account_alias = session.alias
                    credential = self._credential_for(session)
                else:
                    result.account_id = None
                    result.account_alias = ""

                try:
                    adapter = self.make_adapter(platform, credential)
                except ValueError as exc:
                    result.error = str(exc)
                    return
                except Exception as exc:  # noqa: BLE001 - 构造失败不终止整轮
                    result.error = f"适配器构造失败: {exc}"
                    return

                try:
                    self._search_pages(
                        adapter,
                        result,
                        page_size=page_size,
                        max_pages=max_pages,
                    )
                except NotLoggedIn as exc:
                    detail = str(exc)
                    if session is not None:
                        self._mark_need_login(session.account_id, detail)
                        tried_accounts.append(session.account_id)
                        if len(tried_accounts) < self.max_account_tries:
                            continue  # 换下一个账号重试
                    result.error = f"登录态失效: {detail}"
                    return
                except CaptchaRequired as exc:
                    self.pause(platform, str(exc))
                    result.error = f"触发风控: {exc}"
                    result.paused = True
                    if session is not None:
                        self._mark_captcha(session.account_id, str(exc))
                    return
                except Exception as exc:  # noqa: BLE001 - 单平台异常不影响其他平台
                    self._record_adapter_error(result, exc)
                    return

                if session is not None:
                    session.mark_ok()
                return

    def _search_pages(
        self,
        adapter: PlatformAdapter,
        result: SniffResult,
        *,
        page_size: int,
        max_pages: int,
    ) -> None:
        """翻页抓取并入库; 异常向上抛给 :meth:`_run_platform` 归类."""
        for page in range(1, max_pages + 1):
            jobs: list[JobRaw] = adapter.search(
                result.keyword,
                city=result.city,
                page=page,
                page_size=page_size,
            )
            if not jobs:
                return

            for job in jobs:
                result.fetched += 1
                self._judge_before(job)
                try:
                    is_new = db.upsert_job(self.conn, job)
                except sqlite3.Error as exc:
                    result.error = f"入库失败: {exc}"
                    continue
                self._judge_after(job)
                if is_new:
                    result.added += 1
                else:
                    result.updated += 1

            if len(jobs) < page_size:
                return

    def _record_adapter_error(
        self, result: SniffResult, exc: BaseException
    ) -> None:
        """把适配器异常映射成结果里的错误文案."""
        if isinstance(exc, NotImplementedError):
            result.error = f"平台未实现: {exc}"
        elif isinstance(exc, httpx.HTTPError):
            result.error = f"网络错误: {exc}"
        else:
            result.error = f"适配器异常: {exc}"

    def _mark_need_login(self, account_id: int, detail: str) -> None:
        """把账号置 ``need_login`` 并写事件."""
        try:
            account_store.set_status(
                self.conn,
                int(account_id),
                "need_login",
                detail=detail,
                event_kind="expired",
            )
        except Exception:  # noqa: BLE001 - 状态回写失败不影响重试
            pass

    def _mark_captcha(self, account_id: int, detail: str) -> None:
        """把账号置 ``captcha`` 并写事件."""
        try:
            account_store.set_status(
                self.conn,
                int(account_id),
                "captcha",
                detail=detail,
                event_kind="captcha",
            )
        except Exception:  # noqa: BLE001
            pass

    def _judge_before(self, job: Any) -> None:
        """入库前记录岗位状态变化 (下架后重现); 判断层异常不影响嗅探."""
        try:
            from .judge.snapshots import init_judge_tables, observe_status

            if not getattr(self, "_judge_ready", False):
                init_judge_tables(self.conn)
                self._judge_ready = True
            observe_status(self.conn, job)
        except Exception:  # noqa: BLE001 - 判断层仅作增强
            pass

    def _judge_after(self, job: Any) -> None:
        """入库后写岗位快照 (内容未变不重复写)."""
        try:
            from .judge.snapshots import record_snapshot

            record_snapshot(self.conn, job)
        except Exception:  # noqa: BLE001
            pass

    def _emit(self, result: SniffResult) -> None:
        """触发结果回调 (若有)."""
        if self._on_result is not None:
            self._on_result(result)

    # ------------------------------------------------------------------
    # 轮次
    # ------------------------------------------------------------------
    def run_once(
        self,
        keyword: str = "",
        city: str = "",
        page_size: int = 50,
        max_pages: int = 1,
        intents: Sequence[Intent] | None = None,
    ) -> list[SniffResult]:
        """跑一轮: 每个平台 × 每个 (关键词, 城市) 组合各抓一次.

        :param intents: 求职意向列表; 非空时优先使用其关键词/城市组合,
            忽略 ``keyword`` / ``city`` 参数.
        :returns: 每个 (平台, 组合) 一条 :class:`SniffResult`.
        """
        pairs: list[tuple[str, str]] = []
        for intent in intents or []:
            pairs.append((intent.keyword or "", intent.city or ""))
        if not pairs:
            pairs.append((keyword or "", city or ""))

        results: list[SniffResult] = []
        for platform in self.platforms:
            for kw, ct in pairs:
                results.append(
                    self.sniff_platform(
                        platform,
                        keyword=kw,
                        city=ct,
                        page_size=page_size,
                        max_pages=max_pages,
                    )
                )
        self.last_run_at = self._clock()
        return results

    def run_round(self, **run_kwargs: Any) -> SniffRun:
        """跑一轮并返回带时间戳的 :class:`SniffRun` 汇总."""
        started = self._clock()
        results = self.run_once(**run_kwargs)
        return SniffRun(
            results=results, started_at=started, finished_at=self._clock()
        )

    def run_forever(
        self,
        *,
        interval_minutes: float | None = None,
        iterations: int | None = None,
        stop_event: Any | None = None,
        **run_kwargs: Any,
    ) -> list[list[SniffResult]]:
        """常驻循环, 每轮之间睡眠 ``interval_minutes``.

        :param interval_minutes: 轮次间隔分钟; ``None`` 时取配置值.
        :param iterations: 最大轮数, ``None`` 表示无限循环 (测试用有限值).
        :param stop_event: 可选事件对象, 提供 ``is_set()`` 时每轮前检查.
        :param run_kwargs: 透传给 :meth:`run_once`.
        :returns: 每轮结果列表的列表.
        """
        interval = (
            float(interval_minutes)
            if interval_minutes is not None
            else float(self.config.sniff_interval_minutes)
        )
        history: list[list[SniffResult]] = []
        rounds = 0
        while iterations is None or rounds < iterations:
            if stop_event is not None:
                is_set = getattr(stop_event, "is_set", None)
                if callable(is_set) and is_set():
                    break
            history.append(self.run_once(**run_kwargs))
            rounds += 1
            if iterations is not None and rounds >= iterations:
                break
            self._sleep(max(0.0, interval * 60.0))
        return history


def run_once(
    conn: sqlite3.Connection,
    config: Config | None = None,
    *,
    platforms: Sequence[str] | None = None,
    keyword: str = "",
    city: str = "",
    page_size: int = 50,
    max_pages: int = 1,
) -> list[SniffResult]:
    """便捷函数: 用默认参数跑一轮嗅探."""
    scheduler = Scheduler(conn, config, platforms=platforms)
    return scheduler.run_once(
        keyword=keyword, city=city, page_size=page_size, max_pages=max_pages
    )
