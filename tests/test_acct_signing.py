"""51job 请求签名与心跳请求准备逻辑 (离线, 不含任何真实凭证)."""

from __future__ import annotations

import hashlib
import hmac
import re

from jobhunt.accounts import platforms


def test_job51_sign_is_hmac_sha256_hex() -> None:
    path_query = "/open/vip/info?api_key=51job&timestamp=1700000000"
    sign = platforms.job51_sign(path_query)["sign"]
    expected = hmac.new(
        platforms._JOB51_SIGN_KEY.encode(), path_query.encode(), hashlib.sha256
    ).hexdigest()
    assert sign == expected
    assert re.fullmatch(r"[0-9a-f]{64}", sign)


def test_job51_sign_changes_with_timestamp() -> None:
    a = platforms.job51_sign("/x?api_key=51job&timestamp=1")["sign"]
    b = platforms.job51_sign("/x?api_key=51job&timestamp=2")["sign"]
    assert a != b


def test_job51_prepare_signs_final_url() -> None:
    cfg = platforms.get_heartbeat("job51")
    url, extra = cfg.prepare()
    assert "api_key=51job" in url and "timestamp=" in url
    path_query = url.split("cupid.51job.com", 1)[1]
    assert extra["sign"] == platforms.job51_sign(path_query)["sign"]


def test_platforms_without_signer_have_no_extra_headers() -> None:
    for name in ("zhipin", "zhaopin", "yupao"):
        url, extra = platforms.get_heartbeat(name).prepare()
        assert extra == {}
        assert url.startswith("https://")


def test_wuba58_page_rule() -> None:
    import httpx

    ok = httpx.Response(200, text='jQuery_1("<a class=\\"uc-uname\\">x</a>")')
    bad = httpx.Response(200, text="<html>login</html>")
    assert platforms.wuba58_page_login_rule(ok) is True
    assert platforms.wuba58_page_login_rule(bad) is False
    assert platforms.wuba58_page_login_rule(httpx.Response(401, text="uc-uname")) is False
