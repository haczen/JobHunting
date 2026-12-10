"""平台适配器抽象基类与公共工具.

设计要点:

* 所有网络请求经 :meth:`PlatformAdapter._request`, 自动限速并识别风控;
* 限速通过构造参数 ``throttle_interval`` / ``throttle_jitter`` / ``sleep``
  注入, 测试里可完全禁用 (两个阈值都传 ``0.0``);
* 401 (未登录/凭证失效) 抛 :class:`NotLoggedIn`, 与风控区分开;
* 只有**明确的验证码特征** (403/405/429 或正文含 captcha/验证/geetest/dun
  等) 才抛 :class:`CaptchaRequired`.
"""

from __future__ import annotations

import random
import time
from abc import ABC, abstractmethod
from typing import Any, Callable

import httpx

from ..config import DEFAULT_USER_AGENT
from ..models import JobRaw

#: 两次请求之间的最小间隔 (秒)
DEFAULT_THROTTLE_INTERVAL = 1.5
#: 在最小间隔上叠加的随机抖动上限 (秒)
DEFAULT_THROTTLE_JITTER = 1.0

#: 命中即视为风控/验证码的 HTTP 状态码 (401 不在此列, 它是未登录)
_CAPTCHA_STATUS = (403, 405, 429)

#: 未登录 / 凭证失效的状态码
_NOT_LOGGED_IN_STATUS = (401,)

#: 正文里出现这些词即视为验证码/风控挑战 (任意内容类型)
_CAPTCHA_MARKERS = (
    "captcha",
    "验证码",
    "人机验证",
    "滑动验证",
    "安全验证",
    "访问过于频繁",
    "geetest",
    "dun.163",
    "yidun",
    "网易易盾",
)

#: 仅在非 JSON (页面) 正文里才算数的宽松验证词
_CAPTCHA_PAGE_MARKERS = ("验证", "滑块")

#: 正文里出现这些词即视为未登录/登录失效 (仅非 JSON 页面)
_NOT_LOGIN_MARKERS = (
    "未登录",
    "请登录",
    "请先登录",
    "登录失效",
    "登录已失效",
    "登录过期",
    "重新登录",
    "not login",
    "not logged",
)


class AdapterError(Exception):
    """适配器基础异常."""


class CaptchaRequired(AdapterError):
    """触发风控 (403 / 429 / 验证码页面), 调度器应暂停该平台."""


class NotLoggedIn(AdapterError):
    """未登录或登录态失效 (401 / 跳登录页), 应触发重新登录."""


class PlatformAdapter(ABC):
    """平台适配器抽象基类."""

    #: 平台标识, 子类必须覆盖
    platform: str = ""

    def __init__(
        self,
        credential: dict[str, Any] | None = None,
        client: httpx.Client | None = None,
        *,
        throttle_interval: float | None = None,
        throttle_jitter: float | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        """初始化适配器.

        :param credential: 解密后的凭证字典, ``None`` 视为空.
        :param client: 可注入的 HTTP 客户端; ``None`` 时懒加载默认客户端.
        :param throttle_interval: 请求最小间隔秒; ``None`` 用默认值.
        :param throttle_jitter: 随机抖动上限秒; ``None`` 用默认值.
        :param sleep: 睡眠函数, 便于测试注入; ``None`` 用 ``time.sleep``.
        """
        self.credential: dict[str, Any] = credential or {}
        self._client = client
        self._owns_client = client is None
        self.throttle_interval = (
            DEFAULT_THROTTLE_INTERVAL
            if throttle_interval is None
            else float(throttle_interval)
        )
        self.throttle_jitter = (
            DEFAULT_THROTTLE_JITTER
            if throttle_jitter is None
            else float(throttle_jitter)
        )
        self._sleep: Callable[[float], None] = sleep or time.sleep
        self._last_request_at: float | None = None

    # ------------------------------------------------------------------
    # 客户端
    # ------------------------------------------------------------------
    @property
    def client(self) -> httpx.Client:
        """返回 HTTP 客户端, 必要时惰性构造."""
        if self._client is None:
            self._client = httpx.Client(
                headers=self.default_headers(), timeout=30.0
            )
        return self._client

    def default_headers(self) -> dict[str, str]:
        """默认请求头 (子类可覆盖以追加 Referer 等)."""
        return {"User-Agent": DEFAULT_USER_AGENT}

    def close(self) -> None:
        """关闭由本适配器持有的客户端 (注入的客户端不会被关闭)."""
        if self._owns_client and self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self) -> "PlatformAdapter":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # ------------------------------------------------------------------
    # 限速与请求
    # ------------------------------------------------------------------
    @property
    def throttle_enabled(self) -> bool:
        """是否启用限速."""
        return self.throttle_interval > 0 or self.throttle_jitter > 0

    def _throttle(self) -> None:
        """距上次请求不足间隔则睡眠补齐."""
        if not self.throttle_enabled:
            self._last_request_at = time.monotonic()
            return

        if self._last_request_at is not None:
            now = time.monotonic()
            wait = self.throttle_interval + random.uniform(
                0.0, self.throttle_jitter
            )
            elapsed = now - self._last_request_at
            if elapsed < wait:
                self._sleep(wait - elapsed)
        self._last_request_at = time.monotonic()

    def _looks_like_captcha(self, resp: httpx.Response) -> bool:
        """判断响应是否为风控/验证码页面.

        只有明确的验证码特征才算: 403/405/429, 或正文含 captcha / 验证码 /
        geetest / dun 等关键词. 401 属于"未登录", 由
        :meth:`_looks_like_not_logged_in` 处理, 不在这里判为风控.
        """
        if resp.status_code in _CAPTCHA_STATUS:
            return True
        content_type = resp.headers.get("content-type", "")
        text = (resp.text or "").lower()

        if any(marker in text for marker in _CAPTCHA_MARKERS):
            return True

        # JSON 响应只认强特征, 避免业务字段里出现"验证"就误判
        if "json" in content_type:
            return False
        return any(marker in text for marker in _CAPTCHA_PAGE_MARKERS)

    def _looks_like_not_logged_in(self, resp: httpx.Response) -> bool:
        """判断响应是否为"未登录/登录失效"."""
        if resp.status_code in _NOT_LOGGED_IN_STATUS:
            return True
        content_type = resp.headers.get("content-type", "")
        if "json" in content_type:
            return False
        text = (resp.text or "").lower()
        return any(marker in text for marker in _NOT_LOGIN_MARKERS)

    def _request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        """发起一次受控请求 (限速 + 风控/未登录识别)."""
        headers = dict(self.default_headers())
        extra_headers = kwargs.pop("headers", None)
        if extra_headers:
            headers.update(extra_headers)

        self._throttle()
        try:
            resp = self.client.request(method, url, headers=headers, **kwargs)
        except httpx.HTTPError as exc:  # 网络层异常直接向上抛
            raise exc
        if self._looks_like_captcha(resp):
            raise CaptchaRequired(
                f"{self.platform or 'adapter'} 触发风控: HTTP {resp.status_code}"
            )
        if self._looks_like_not_logged_in(resp):
            raise NotLoggedIn(
                f"{self.platform or 'adapter'} 未登录: HTTP {resp.status_code}"
            )
        return resp

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        """受控 GET."""
        return self._request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        """受控 POST."""
        return self._request("POST", url, **kwargs)

    # ------------------------------------------------------------------
    # 平台接口
    # ------------------------------------------------------------------
    @abstractmethod
    def search(
        self,
        keyword: str,
        city: str = "",
        page: int = 1,
        page_size: int = 50,
    ) -> list[JobRaw]:
        """按关键词搜索职位."""
        raise NotImplementedError

    def detail(self, job_id: str) -> JobRaw:
        """抓取单个职位详情."""
        raise NotImplementedError

    def session_check(self) -> bool:
        """检查凭证/会话是否有效."""
        return False

    def greet(self, job_id: str, text: str) -> bool:
        """向 HR 打招呼 (需登录态)."""
        raise NotImplementedError
