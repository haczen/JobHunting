"""登录挑战公共生命周期。仅使用已记录的协议字段；HTTP 客户端可注入。"""
from __future__ import annotations

import time
import uuid
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

import httpx

from ...config import DEFAULT_USER_AGENT
from ..importer import import_credential
from ..models import LoginChallenge, LoginMethod, LoginStatus


class LoginFlow(ABC):
    platform: str = ""

    def __init__(self, client: httpx.Client | None = None, *, clock: Callable[[], float] = time.time,
                 ttl: float = 300, sms_cooldown: float = 60, sms_daily_limit: int = 10) -> None:
        self.client = client if client is not None else httpx.Client(
            timeout=30,
            headers={
                "User-Agent": DEFAULT_USER_AGENT,
                "Accept": "application/json, text/plain, */*",
            },
            follow_redirects=True,
        )
        self._owns_client = client is None
        self.clock = clock
        self.ttl = ttl
        self.sms_cooldown = sms_cooldown
        self.sms_daily_limit = sms_daily_limit
        self.challenges: dict[str, LoginChallenge] = {}
        self._private: dict[str, dict[str, Any]] = {}
        self._sms: dict[str, list[float]] = {}

    def close(self) -> None:
        if self._owns_client:
            self.client.close()

    @abstractmethod
    def login_methods(self) -> list[LoginMethod]:
        """列出实际支持及待补抓方式。"""

    @abstractmethod
    def login_start(self, method: str, params: Mapping[str, Any]) -> LoginChallenge:
        """开始挑战。"""

    @abstractmethod
    def login_submit(self, challenge_id: str, user_input: Mapping[str, Any]) -> LoginStatus:
        """提交用户输入。"""

    def login_poll(self, challenge_id: str) -> LoginStatus:
        return self._status(self._get(challenge_id))

    def _new(self, method: str, status: str, payload: Mapping[str, Any] | None = None,
             message: str = "", private: Mapping[str, Any] | None = None) -> LoginChallenge:
        cid = uuid.uuid4().hex
        challenge = LoginChallenge(challenge_id=cid, platform=self.platform, method=method,
            status=status, payload=dict(payload or {}), message=message,
            expires_at=datetime.fromtimestamp(self.clock() + self.ttl, timezone.utc).isoformat())
        self.challenges[cid] = challenge
        self._private[cid] = dict(private or {})
        return challenge

    def _get(self, challenge_id: str) -> LoginChallenge:
        challenge = self.challenges.get(challenge_id)
        if challenge is None:
            raise ValueError("登录挑战不存在")
        if self.clock() >= datetime.fromisoformat(challenge.expires_at).timestamp() and challenge.status not in ("success", "failed"):
            challenge.status = "failed"
            challenge.message = "登录挑战已过期"
            self._private.pop(challenge_id, None)
        return challenge

    def _status(self, challenge: LoginChallenge) -> LoginStatus:
        return LoginStatus(status=challenge.status, challenge_id=challenge.challenge_id,
            platform=self.platform, message=challenge.message, data=dict(challenge.payload))

    def _change(self, challenge: LoginChallenge, status: str, payload: Mapping[str, Any] | None = None,
                message: str = "") -> LoginStatus:
        challenge.status = status
        challenge.payload = dict(payload or {})
        challenge.message = message
        return self._status(challenge)

    def _success(self, challenge: LoginChallenge, *, headers: Mapping[str, Any] | None = None) -> LoginStatus:
        """凭证仅在成功回执中出现；调用方须立即加密存储，勿公开回执。"""
        cred = import_credential(self.platform, headers=headers or {},
            cookie="; ".join(f"{k}={v}" for k, v in self.client.cookies.items()),
            ua=str(self.client.headers.get("user-agent") or ""))
        self._private.pop(challenge.challenge_id, None)
        return self._change(challenge, "success", {"credential": cred})

    def _request(self, method: str, url: str, *, params: Mapping[str, Any] | None = None,
                 data: Mapping[str, Any] | None = None, json: Mapping[str, Any] | None = None,
                 headers: Mapping[str, str] | None = None) -> httpx.Response:
        # 不将 URL/响应/请求体/底层异常带到异常文本（手机号、验证码可能在查询串中）。
        try:
            return self.client.request(method, url, params=params, data=data, json=json, headers=headers)
        except httpx.HTTPError:
            raise RuntimeError("登录请求失败") from None

    def _sms_allowed(self, phone: str) -> None:
        now = self.clock()
        history = [t for t in self._sms.get(phone, []) if now - t < 86400]
        if history and now - history[-1] < self.sms_cooldown:
            raise ValueError("短信发送冷却中")
        if len(history) >= self.sms_daily_limit:
            raise ValueError("今日短信发送已达上限")
        self._sms[phone] = history

    def _sms_sent(self, phone: str) -> None:
        self._sms.setdefault(phone, []).append(self.clock())

    @staticmethod
    def _require(data: Mapping[str, Any], *keys: str) -> dict[str, Any]:
        if any(not data.get(key) for key in keys):
            raise ValueError("缺少登录流程必需的输入字段")
        return {key: data[key] for key in keys}

    @staticmethod
    def _todo(step: str) -> None:
        raise NotImplementedError(f"{step}: 请求生成/后续步骤需补抓")
