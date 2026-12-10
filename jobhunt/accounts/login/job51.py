"""51job：只登记 login.php，登录类型和验证码传递方式待确认。"""
from __future__ import annotations

from typing import Any, Mapping

from ..models import LoginChallenge, LoginMethod, LoginStatus
from .base import LoginFlow


class Job51LoginFlow(LoginFlow):
    platform = "job51"

    def login_methods(self) -> list[LoginMethod]:
        return [LoginMethod(kind="sms", label="短信登录", implemented=False, note="login.php 登录类型待确认，需补抓"),
                LoginMethod(kind="password", label="账号密码", implemented=False, note="login.php 登录类型待确认，需补抓"),
                LoginMethod(kind="qrcode", label="扫码", implemented=False), LoginMethod(kind="import", label="导入登录态")]

    def login_start(self, method: str, params: Mapping[str, Any]) -> LoginChallenge:
        if method not in ("sms", "password"):
            raise NotImplementedError("该方式需补抓")
        return self._new(method, "need_input", {"fields": [], "endpoint": "POST https://login.51job.com/login.php"},
            "login.php 的登录类型及请求参数取值待确认，需补抓")

    def login_submit(self, challenge_id: str, user_input: Mapping[str, Any]) -> LoginStatus:
        challenge = self._get(challenge_id)
        if challenge.status == "failed":
            return self._status(challenge)
        self._todo("51job login.php 登录类型及提交细节")
