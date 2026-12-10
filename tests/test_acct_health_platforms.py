"""健康分 (accounts/health.py) 与平台心跳配置 (accounts/platforms.py) 的测试."""

from __future__ import annotations

import httpx

from jobhunt.accounts import health, platforms
from jobhunt.accounts.models import Account


# ---------------------------------------------------------------------------
# health
# ---------------------------------------------------------------------------


def test_clamp() -> None:
    assert health.clamp(-5) == 0.0
    assert health.clamp(105) == 100.0
    assert health.clamp(50) == 50.0
    assert health.clamp("bad") == 0.0


def test_apply_result_ok_increases() -> None:
    assert health.apply_result(50.0, ok=True) == 51.0
    assert health.apply_result(100.0, ok=True) == 100.0


def test_apply_result_need_login_drops() -> None:
    assert health.apply_result(
        50.0, http_status=401, need_login=True
    ) == 20.0


def test_apply_result_captcha_drops() -> None:
    assert health.apply_result(50.0, captcha=True) == 30.0


def test_apply_result_server_error_drops() -> None:
    assert health.apply_result(50.0, http_status=503) == 42.0
    assert health.apply_result(50.0, http_status=404) == 42.0


def test_apply_event() -> None:
    assert health.apply_event(10.0, "login") == 11.0
    assert health.apply_event(50.0, "expired") == 20.0
    assert health.apply_event(50.0, "captcha") == 30.0
    assert health.apply_event(50.0, "limited") == 10.0
    assert health.apply_event(50.0, "unknown") == 50.0


def test_rank_key_orders_by_health_then_quota() -> None:
    high = Account(platform="x", id=2, health_score=90.0)
    low = Account(platform="x", id=1, health_score=20.0)
    ordered = sorted([low, high], key=health.rank_key, reverse=True)
    assert ordered == [high, low]

    same_score_rich = Account(
        platform="x",
        id=3,
        health_score=50.0,
        daily_quota={"search": 100, "detail": 100, "greet": 100, "apply": 100},
    )
    same_score_poor = Account(
        platform="x",
        id=4,
        health_score=50.0,
        daily_quota={"search": 1, "detail": 1, "greet": 1, "apply": 1},
    )
    ordered2 = sorted(
        [same_score_poor, same_score_rich], key=health.rank_key, reverse=True
    )
    assert ordered2[0] is same_score_rich


def test_is_healthy() -> None:
    assert health.is_healthy(50.0) is True
    assert health.is_healthy(10.0) is False


# ---------------------------------------------------------------------------
# platforms
# ---------------------------------------------------------------------------


def test_all_five_platforms_have_heartbeat() -> None:
    assert set(platforms.PLATFORMS) == {
        "job51",
        "zhipin",
        "zhaopin",
        "wuba58",
        "yupao",
    }
    for name in platforms.PLATFORMS:
        config = platforms.get_heartbeat(name)
        assert config is not None
        assert config.platform == name
        assert config.url.startswith("https://")
        assert config.layer == "L1"


def test_heartbeat_urls_match_doc() -> None:
    assert (
        platforms.get_heartbeat("zhipin").url  # type: ignore[union-attr]
        == "https://www.zhipin.com/wapi/zpuser/wap/getUserInfo.json"
    )
    assert (
        platforms.get_heartbeat("zhaopin").url  # type: ignore[union-attr]
        == "https://fe-api.zhaopin.com/c/i/user/detail"
    )
    assert (
        platforms.get_heartbeat("job51").url  # type: ignore[union-attr]
        == "https://cupid.51job.com/open/user-setting/user-info"
    )
    assert (
        platforms.get_heartbeat("wuba58").url  # type: ignore[union-attr]
        == "https://my.58.com/webpart/userbasicinfo"
    )
    yupao = platforms.get_heartbeat("yupao")
    assert yupao is not None
    assert yupao.method == "POST"
    assert "userBase/userCenter" in yupao.url


def test_get_heartbeat_case_insensitive() -> None:
    assert platforms.get_heartbeat(" ZHIPIN ") is not None
    assert platforms.get_heartbeat("nope") is None


def test_list_heartbeats_order() -> None:
    configs = platforms.list_heartbeats()
    assert [c.platform for c in configs] == list(platforms.PLATFORMS)


def _resp(status: int = 200, json_body: object = None, text: str = "") -> httpx.Response:
    if json_body is not None:
        return httpx.Response(status, json=json_body)
    return httpx.Response(status, text=text)


def test_zhipin_rule() -> None:
    rule = platforms.zhipin_login_rule
    assert rule(_resp(200, {"code": 0, "zpData": {"userId": 1}})) is True
    assert rule(_resp(200, {"code": 7, "message": "未登录"})) is False
    assert rule(_resp(401, {"code": 0, "zpData": {}})) is False
    assert rule(_resp(200, {"code": 0})) is False


def test_zhaopin_rule() -> None:
    rule = platforms.zhaopin_login_rule
    assert rule(_resp(200, {"code": 200, "data": {"userId": "u1"}})) is True
    assert rule(_resp(200, {"code": 200})) is False
    assert rule(_resp(200, {"code": 401, "message": "请登录"})) is False
    assert rule(_resp(403, {"data": {}})) is False


def test_job51_rule() -> None:
    rule = platforms.job51_login_rule
    assert rule(_resp(200, {"status": "1", "resultbody": {}})) is True
    assert rule(_resp(200, {"status": "0", "message": "未登录"})) is False
    assert rule(_resp(401, {"status": "1"})) is False


def test_wuba58_rule() -> None:
    rule = platforms.wuba58_login_rule
    assert rule(_resp(200, {"msgcount": 3})) is True
    assert rule(_resp(200, {"respCode": "0", "data": {}})) is True
    assert rule(_resp(200, {"respCode": "10001", "message": "未登录"})) is False


def test_yupao_rule() -> None:
    rule = platforms.yupao_login_rule
    assert rule(_resp(200, {"code": 0, "data": {"userId": 1}})) is True
    assert rule(_resp(200, {"code": 401, "msg": "token 失效"})) is False
    assert rule(_resp(200, {"code": 0})) is False


def test_captcha_marker_detection() -> None:
    assert platforms.has_captcha_marker("请完成验证码") is True
    assert platforms.has_captcha_marker("Geetest challenge") is True
    assert platforms.has_captcha_marker("dun.163.com") is True
    assert platforms.has_captcha_marker("一切正常") is False


def test_heartbeat_request_kwargs() -> None:
    config = platforms.get_heartbeat("job51")
    assert config is not None
    kwargs = config.request_kwargs()
    assert kwargs["headers"]["Referer"] == "https://we.51job.com/"
    assert "json" not in kwargs

    yupao = platforms.get_heartbeat("yupao")
    assert yupao is not None
    assert yupao.request_kwargs()["json"] == {}
