"""导入登录态 (accounts/importer.py) 的单元测试: 白名单过滤 + 脱敏."""

from __future__ import annotations

import pytest

from jobhunt.accounts import importer


def test_supported_platforms() -> None:
    assert importer.supported_platforms() == [
        "job51",
        "wuba58",
        "yupao",
        "zhaopin",
        "zhipin",
    ]


def test_parse_cookie_string() -> None:
    parsed = importer.parse_cookie_string(" a=1; b=2 ; broken; c= ")
    assert parsed == {"a": "1", "b": "2", "c": ""}
    assert importer.parse_cookie_string("") == {}


def test_import_cookie_keeps_only_whitelist() -> None:
    raw = (
        "wt2=secret_wt2; __zp_stoken__=secret_stoken; zp_at=secret_at;"
        " bst=secret_bst; other=DROP_ME; _track=DROP_ME_TOO"
    )
    cred = importer.import_from_cookie_string("zhipin", raw)
    assert set(cred["cookies"]) == {"wt2", "__zp_stoken__", "zp_at", "bst"}
    assert cred["cookies"]["wt2"] == "secret_wt2"
    assert "other" not in cred["cookies"]
    assert cred["headers"] == {}
    assert importer.has_login_material(cred) is True


def test_import_cookie_case_insensitive_and_ua_proxy() -> None:
    cred = importer.import_from_cookie_string(
        "wuba58", "ppu=x; 58uname=n; ID58=i", ua="UA-X", proxy="http://p"
    )
    assert cred["cookies"] == {"PPU": "x", "58uname": "n", "id58": "i"}
    assert cred["ua"] == "UA-X"
    assert cred["proxy"] == "http://p"


def test_import_headers_picks_token_and_cookie_header() -> None:
    headers = {
        "token": "secret_token",
        "Content-Type": "application/json",
        "User-Agent": "DROP",
        "Cookie": "TOKEN=cookie_token; USERID=u1; junk=drop",
    }
    cred = importer.import_from_headers("yupao", headers)
    assert cred["headers"] == {"token": "secret_token"}
    assert cred["cookies"] == {"TOKEN": "cookie_token", "USERID": "u1"}


def test_import_headers_usertoken_for_job51() -> None:
    cred = importer.import_from_headers(
        "job51", {"usertoken": "ut-1", "api_key": "51job"}
    )
    assert cred["headers"]["usertoken"] == "ut-1"
    assert cred["usertoken"] == "ut-1"


def test_import_from_entries_extracts_url_params() -> None:
    entries = [
        {
            "url": "https://cupid.51job.com/open/x?api_key=51job&timestamp=1&junk=2",
            "request_headers": {
                "Cookie": "51job=abc; guid=g1; junk=nope",
                "usertoken": "ut-2",
                "Accept": "application/json",
            },
        },
        {
            "url": "https://cupid.51job.com/open/y?api_key=other",
            "request_headers": {"Cookie": "ps=p1; slife=s1"},
        },
    ]
    cred = importer.import_from_entries("job51", entries)
    assert cred["cookies"] == {
        "51job": "abc",
        "guid": "g1",
        "ps": "p1",
        "slife": "s1",
    }
    assert cred["url_params"]["api_key"] == "51job"
    assert cred["url_params"]["timestamp"] == "1"
    assert cred["headers"]["usertoken"] == "ut-2"
    assert cred["usertoken"] == "ut-2"


def test_import_credential_merges_all_sources() -> None:
    cred = importer.import_credential(
        "zhaopin",
        cookie="at=a1; rt=r1",
        headers={"x-zp-client-id": "cid", "Cookie": "at=a2; c_user_id=u1"},
        entries=[{"url": "https://x/y", "request_headers": {"at": "a3"}}],
    )
    # 先到先得: cookie 参数先写入 at=a1
    assert cred["cookies"]["at"] == "a1"
    assert cred["cookies"]["rt"] == "r1"
    assert cred["cookies"]["c_user_id"] == "u1"
    assert cred["headers"]["x-zp-client-id"] == "cid"


def test_import_unknown_platform_raises() -> None:
    with pytest.raises(ValueError):
        importer.import_credential("no-such", cookie="a=1")


def test_is_login_field() -> None:
    assert importer.is_login_field("zhipin", "wt2", "cookie")
    assert importer.is_login_field("zhipin", "WT2", "cookie")
    assert not importer.is_login_field("zhipin", "nope", "cookie")
    assert importer.is_login_field("yupao", "token", "header")
    assert importer.is_login_field("job51", "api_key", "param")
    assert not importer.is_login_field("zhipin", "x", "weird")


def test_redact_masks_sensitive_values() -> None:
    payload = {
        "cookies": {"wt2": "super_secret_value", "zp_at": "another"},
        "headers": {"token": "tok-123"},
        "token": "tok-999",
        "ua": "Mozilla/5.0",
        "count": 3,
    }
    safe = importer.redact(payload)
    # 敏感名 (cookie/token/...) 整体打码
    assert safe["cookies"] == "***"
    assert safe["headers"] == "***"
    assert safe["token"] == "***"
    assert safe["ua"] == "Mozilla/5.0"
    assert safe["count"] == 3
    assert "tok-123" not in repr(safe)
    assert "tok-999" not in repr(safe)
    assert "super_secret_value" not in repr(safe)


def test_redact_cookie_string() -> None:
    safe = importer.redact("wt2=secret; zp_at=secret2")
    assert safe == "wt2=***; zp_at=***"


def test_redact_credential_never_leaks_values() -> None:
    cred = importer.import_from_cookie_string(
        "zhipin", "wt2=SECRET_WT2; zp_at=SECRET_AT"
    )
    cred["usertoken"] = "SECRET_TOKEN"
    cred["proxy"] = "http://127.0.0.1:8080"
    safe = importer.redact_credential(cred)
    text = repr(safe)
    assert "SECRET_WT2" not in text
    assert "SECRET_AT" not in text
    assert "SECRET_TOKEN" not in text
    assert set(safe["cookies"]) == {"wt2", "zp_at"}
    # 代理不是凭证, 保留原值便于排障
    assert safe["proxy"] == "http://127.0.0.1:8080"


def test_describe_is_log_safe() -> None:
    cred = importer.import_from_cookie_string("zhipin", "wt2=SECRET")
    text = importer.describe("zhipin", cred)
    assert "SECRET" not in text
    assert "cookies=1" in text
    assert "无凭证" in importer.describe("zhipin", None)


def test_has_login_material() -> None:
    assert importer.has_login_material(None) is False
    assert importer.has_login_material(importer.empty_credential()) is False
    assert (
        importer.has_login_material({"cookies": {"wt2": "x"}}) is True
    )
    assert importer.has_login_material({"usertoken": "u"}) is True
