"""账号域模型 (accounts/models.py) 的单元测试."""

from __future__ import annotations

from jobhunt.accounts.models import (
    ACCOUNT_STATUSES,
    DEFAULT_DAILY_QUOTA,
    LOGIN_STATES,
    Account,
    AccountError,
    LoginChallenge,
    LoginMethod,
    LoginStatus,
    NoAvailableAccount,
    PoolPaused,
    QuotaExceeded,
)


def test_account_defaults() -> None:
    account = Account(platform="zhipin", alias="boss-主号")
    assert account.status == "active"
    assert account.health_score == 100.0
    assert account.daily_quota["search"] == DEFAULT_DAILY_QUOTA["search"]
    assert account.used_today == {}
    assert account.tags == []
    assert account.has_credential is False
    assert account.is_usable() is True


def test_account_quota_helpers() -> None:
    account = Account(
        platform="job51",
        daily_quota={"search": 10, "detail": 5, "greet": 2, "apply": 1},
        used_today={"search": 4, "detail": 5},
    )
    assert account.quota_for("search") == 10
    assert account.used_for("search") == 4
    assert account.remaining("search") == 6
    assert account.remaining("detail") == 0
    assert account.remaining("apply") == 1
    assert account.remaining_total() == 9
    # 超用也不会出现负数
    assert Account(
        platform="x", daily_quota={"search": 1}, used_today={"search": 9}
    ).remaining("search") == 0


def test_account_usable_statuses() -> None:
    assert Account(platform="x", status="active").is_usable()
    assert Account(platform="x", status="expiring").is_usable()
    for status in ("need_login", "captcha", "limited", "disabled"):
        assert not Account(platform="x", status=status).is_usable()


def test_account_public_has_no_credential() -> None:
    account = Account(platform="zhipin", alias="a", has_credential=True)
    data = account.public()
    assert data["alias"] == "a"
    assert data["has_credential"] is True
    for key in ("cred_blob", "credential", "cookies", "headers"):
        assert key not in data
    assert set(data["remaining"]) == {"search", "detail", "greet", "apply"}


def test_status_constants() -> None:
    assert set(ACCOUNT_STATUSES) == {
        "active",
        "expiring",
        "need_login",
        "captcha",
        "limited",
        "disabled",
    }
    assert LOGIN_STATES == (
        "pending",
        "need_captcha",
        "need_input",
        "success",
        "failed",
    )


def test_login_method_display() -> None:
    method = LoginMethod(kind="sms", label="短信验证码", fields=["phone"])
    assert method.display() == "短信验证码"
    assert method.implemented is True

    todo = LoginMethod(kind="password", label="账号密码", implemented=False)
    assert todo.display() == "账号密码 (需补抓)"


def test_login_challenge_and_status() -> None:
    challenge = LoginChallenge(
        challenge_id="c1", platform="zhipin", method="qrcode"
    )
    assert challenge.status == "pending"
    assert challenge.payload == {}

    pending = LoginStatus.pending("c1")
    assert pending.status == "pending"
    assert pending.ok is False
    assert pending.finished is False

    captcha = LoginStatus.need_captcha("c1", {"type": "geetest"})
    assert captcha.status == "need_captcha"
    assert captcha.data["type"] == "geetest"

    need_input = LoginStatus.need_input("c1", ["code"])
    assert need_input.data["fields"] == ["code"]

    ok = LoginStatus.success("c1", "登录成功")
    assert ok.ok is True and ok.finished is True

    failed = LoginStatus.failed("c1", "验证码错误")
    assert failed.finished is True
    assert failed.message == "验证码错误"


def test_account_exceptions_hierarchy() -> None:
    assert issubclass(QuotaExceeded, AccountError)
    assert issubclass(NoAvailableAccount, AccountError)
    assert issubclass(PoolPaused, AccountError)
