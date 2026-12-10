"""健康分计算.

健康分是一个 ``0..100`` 的浮点数, 账号池按它排序选号:

* 成功心跳小幅加分 (慢慢回到 100);
* 网络错误/5xx 小幅减分;
* 未登录 (401/403) 大幅减分;
* 被验证码/限流拦截 更大幅减分.

本模块是纯函数集合, 不碰数据库.
"""

from __future__ import annotations

from typing import Any

HEALTH_MIN = 0.0
HEALTH_MAX = 100.0
HEALTH_INITIAL = 100.0

#: 一次成功心跳的加分
GAIN_OK = 1.0
#: 一次 5xx / 网络错误的减分
PENALTY_SERVER = 8.0
#: 一次未登录 (401/403) 的减分
PENALTY_NEED_LOGIN = 30.0
#: 一次验证码/限流的减分
PENALTY_CAPTCHA = 20.0
#: 平台限制 (limited) 的减分
PENALTY_LIMITED = 40.0


def clamp(value: float) -> float:
    """把分数限制在 ``0..100``."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return HEALTH_MIN
    return max(HEALTH_MIN, min(HEALTH_MAX, num))


def apply_result(
    score: float,
    *,
    ok: bool = False,
    http_status: int | None = None,
    captcha: bool = False,
    need_login: bool = False,
) -> float:
    """按一次心跳结果计算新健康分.

    :param score: 当前分数.
    :param ok: 是否成功.
    :param http_status: 响应状态码.
    :param captcha: 是否命中验证码.
    :param need_login: 是否判定为未登录.
    """
    current = clamp(score)
    if ok:
        return clamp(current + GAIN_OK)
    if captcha:
        return clamp(current - PENALTY_CAPTCHA)
    if need_login:
        return clamp(current - PENALTY_NEED_LOGIN)
    if http_status is not None and 500 <= int(http_status) < 600:
        return clamp(current - PENALTY_SERVER)
    if http_status is not None and int(http_status) >= 400:
        return clamp(current - PENALTY_SERVER)
    return clamp(current - GAIN_OK)


def apply_event(score: float, kind: str) -> float:
    """按事件类型调整健康分.

    ``kind`` 取值: ``login`` / ``refresh`` / ``expired`` / ``captcha`` /
    ``limited`` / ``ok``.
    """
    current = clamp(score)
    kind = (kind or "").strip().lower()
    if kind in ("login", "refresh", "ok"):
        return clamp(current + GAIN_OK)
    if kind == "expired":
        return clamp(current - PENALTY_NEED_LOGIN)
    if kind == "captcha":
        return clamp(current - PENALTY_CAPTCHA)
    if kind == "limited":
        return clamp(current - PENALTY_LIMITED)
    return current


def rank_key(account: Any) -> tuple[float, float, int]:
    """选号排序键: 健康分高、剩余配额多、id 小的优先.

    用于 ``sorted(accounts, key=rank_key, reverse=True)``.
    """
    remaining = 0
    try:
        remaining = int(account.remaining_total())
    except AttributeError:
        remaining = 0
    score = clamp(getattr(account, "health_score", HEALTH_INITIAL))
    account_id = getattr(account, "id", None)
    return (score, float(remaining), -int(account_id or 0))


def is_healthy(score: float, threshold: float = 40.0) -> bool:
    """健康分是否高于阈值."""
    return clamp(score) >= float(threshold)
