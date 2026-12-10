"""账号域数据模型 (扩展版).

本模块只放**纯数据模型**, 不碰数据库与网络:

* :class:`Account` —— 在 :class:`jobhunt.models.Account` 基础上补齐账号页需要的字段
  (别名/状态/健康分/每日配额/代理/UA/标签/最近成功时间等);
* :class:`LoginMethod` —— 平台声明的登录方式;
* :class:`LoginChallenge` —— 登录挑战 (二维码/短信/人机验证);
* :class:`LoginStatus` —— 挑战的当前状态 (pending/need_captcha/need_input/success/failed).

凭证**永远不放在**这些模型里: 加密密文只存在于 :mod:`jobhunt.accounts.store`
的 ``accounts.cred_blob`` / ``account_sessions.cred_blob`` 列.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

#: 账号状态取值 (见 docs/ACCOUNTS.md 第 2 节)
AccountStatus = Literal[
    "active",  # 正常
    "expiring",  # 即将失效
    "need_login",  # 需重新登录
    "captcha",  # 被验证码拦截, 暂停
    "limited",  # 被平台限制
    "disabled",  # 用户停用
]

#: 所有合法状态
ACCOUNT_STATUSES: tuple[str, ...] = (
    "active",
    "expiring",
    "need_login",
    "captcha",
    "limited",
    "disabled",
)

#: 可以参与选号的状态 (其余一律排除)
USABLE_STATUSES: tuple[str, ...] = ("active", "expiring")

#: 每日配额维度, 与 docs/CONTRACT.md 的能力矩阵一致
QUOTA_PURPOSES: tuple[str, ...] = ("search", "detail", "greet", "apply")

#: 新账号的默认每日配额
DEFAULT_DAILY_QUOTA: dict[str, int] = {
    "search": 60,
    "detail": 200,
    "greet": 20,
    "apply": 10,
}

#: 登录方式标识
LoginMethodKind = Literal["sms", "password", "qrcode", "import", "relay"]

#: 登录挑战状态
LoginState = Literal["pending", "need_captcha", "need_input", "success", "failed"]

LOGIN_STATES: tuple[str, ...] = (
    "pending",
    "need_captcha",
    "need_input",
    "success",
    "failed",
)


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------


class AccountError(Exception):
    """账号域基础异常."""


class QuotaExceeded(AccountError):
    """账号今日配额已用尽."""


class NoAvailableAccount(AccountError):
    """没有可用账号 (全部被排除或配额耗尽)."""


class PoolPaused(AccountError):
    """账号池处于全局暂停状态."""


# ---------------------------------------------------------------------------
# 账号
# ---------------------------------------------------------------------------


class Account(BaseModel):
    """账号 (不含任何明文凭证).

    ``has_credential`` 只表示"库里是否已存密文", 不携带密文本身.
    """

    model_config = ConfigDict(extra="ignore")

    id: int | None = None
    platform: str
    alias: str = ""
    status: str = "active"
    health_score: float = 100.0
    daily_quota: dict[str, int] = Field(
        default_factory=lambda: dict(DEFAULT_DAILY_QUOTA)
    )
    used_today: dict[str, int] = Field(default_factory=dict)
    used_date: str = ""
    proxy: str = ""
    ua: str = ""
    tags: list[str] = Field(default_factory=list)
    last_ok: str = ""
    last_check: str = ""
    expires_hint: str = ""
    login_method: str = ""
    note: str = ""
    created_at: str = ""
    updated_at: str = ""
    has_credential: bool = False

    # -- 便捷方法 ------------------------------------------------------
    def quota_for(self, purpose: str) -> int:
        """返回某用途的每日配额 (未配置返回 0)."""
        return int(self.daily_quota.get(purpose, 0) or 0)

    def used_for(self, purpose: str) -> int:
        """返回某用途今日已用量."""
        return int(self.used_today.get(purpose, 0) or 0)

    def remaining(self, purpose: str) -> int:
        """返回某用途今日剩余配额 (不会为负)."""
        return max(0, self.quota_for(purpose) - self.used_for(purpose))

    def remaining_total(self) -> int:
        """返回所有用途剩余配额之和."""
        return sum(self.remaining(p) for p in QUOTA_PURPOSES)

    def is_usable(self) -> bool:
        """状态是否允许参与选号."""
        return self.status in USABLE_STATUSES

    def public(self) -> dict[str, Any]:
        """返回可直接下发给前端的字段 (绝不含凭证)."""
        return {
            "id": self.id,
            "platform": self.platform,
            "alias": self.alias,
            "status": self.status,
            "health_score": round(float(self.health_score), 1),
            "daily_quota": dict(self.daily_quota),
            "used_today": dict(self.used_today),
            "remaining": {
                p: self.remaining(p) for p in QUOTA_PURPOSES
            },
            "proxy": self.proxy,
            "ua": self.ua,
            "tags": list(self.tags),
            "last_ok": self.last_ok,
            "last_check": self.last_check,
            "expires_hint": self.expires_hint,
            "login_method": self.login_method,
            "has_credential": self.has_credential,
        }


# ---------------------------------------------------------------------------
# 登录
# ---------------------------------------------------------------------------


class LoginMethod(BaseModel):
    """平台声明的一种登录方式."""

    model_config = ConfigDict(extra="ignore")

    kind: str
    label: str = ""
    fields: list[str] = Field(default_factory=list)
    requires_captcha: bool = False
    implemented: bool = True
    note: str = ""

    def display(self) -> str:
        """给控制台用的展示名 (未实现时注明需补抓)."""
        name = self.label or self.kind
        if not self.implemented:
            return f"{name} (需补抓)"
        return name


class LoginChallenge(BaseModel):
    """一次登录挑战 (短信已发/二维码待扫/需要人机验证)."""

    model_config = ConfigDict(extra="ignore")

    challenge_id: str
    platform: str = ""
    method: str = ""
    status: str = "pending"
    payload: dict[str, Any] = Field(default_factory=dict)
    message: str = ""
    expires_at: str = ""


class LoginStatus(BaseModel):
    """登录挑战的状态回执.

    ``status`` 取值见 :data:`LOGIN_STATES`.
    """

    model_config = ConfigDict(extra="ignore")

    status: str = "pending"
    challenge_id: str = ""
    platform: str = ""
    message: str = ""
    data: dict[str, Any] = Field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """是否已登录成功."""
        return self.status == "success"

    @property
    def finished(self) -> bool:
        """挑战是否已结束 (成功或失败)."""
        return self.status in ("success", "failed")

    # -- 构造便捷方法 --------------------------------------------------
    @classmethod
    def pending(cls, challenge_id: str = "", message: str = "") -> "LoginStatus":
        """等待用户操作/轮询中."""
        return cls(
            status="pending", challenge_id=challenge_id, message=message
        )

    @classmethod
    def need_captcha(
        cls, challenge_id: str = "", data: dict[str, Any] | None = None
    ) -> "LoginStatus":
        """需要用户本人完成人机验证."""
        return cls(
            status="need_captcha",
            challenge_id=challenge_id,
            message="需要本人完成人机验证",
            data=dict(data or {}),
        )

    @classmethod
    def need_input(
        cls, challenge_id: str = "", fields: list[str] | None = None
    ) -> "LoginStatus":
        """需要用户补充输入 (验证码/密码)."""
        return cls(
            status="need_input",
            challenge_id=challenge_id,
            message="需要用户输入",
            data={"fields": list(fields or [])},
        )

    @classmethod
    def success(
        cls, challenge_id: str = "", message: str = ""
    ) -> "LoginStatus":
        """登录成功."""
        return cls(
            status="success", challenge_id=challenge_id, message=message
        )

    @classmethod
    def failed(
        cls, challenge_id: str = "", reason: str = ""
    ) -> "LoginStatus":
        """登录失败."""
        return cls(
            status="failed", challenge_id=challenge_id, message=reason
        )
