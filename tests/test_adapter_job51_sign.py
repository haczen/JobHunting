"""51job 适配器的签名与错误处理回归测试 (全部走 httpx.MockTransport, 不联网).

背景: 真实接口要求请求头带 ``sign = HMAC-SHA256(路径?查询串)``, 缺失时返回
HTTP 400 / status 110011. 旧实现既不签名, 又把 400 当成"没有数据"静默吞掉.
"""

from __future__ import annotations

from typing import Any, Callable

import httpx
import pytest

from jobhunt.accounts.platforms import job51_sign
from jobhunt.adapters import AdapterError
from jobhunt.adapters.job51 import Job51Adapter


def make_adapter(
    handler: Callable[[httpx.Request], httpx.Response]
) -> Job51Adapter:
    """构造一个禁用限速、使用 MockTransport 的适配器."""
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return Job51Adapter(
        None, client, throttle_interval=0.0, throttle_jitter=0.0
    )


def _expected_sign(request: httpx.Request) -> str:
    """按实际发出的 "路径?查询串" 重新计算签名."""
    path_query = request.url.raw_path.decode("ascii")
    return job51_sign(path_query)["sign"]


def test_search_sends_valid_sign_header() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["sign"] = request.headers.get("sign", "")
        seen["expected"] = _expected_sign(request)
        return httpx.Response(
            200, json={"status": "1", "resultbody": {"jobList": {"items": []}}}
        )

    make_adapter(handler).search("python", city="上海", page=1, page_size=10)

    assert seen["sign"], "请求缺少 sign 头"
    assert seen["sign"] == seen["expected"]


def test_search_http_400_raises_instead_of_empty() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"status": 110011, "message": "鉴权失败，签名错误", "resultbody": None},
        )

    with pytest.raises(AdapterError) as info:
        make_adapter(handler).search("python")

    text = str(info.value)
    assert "400" in text
    assert "110011" in text


def test_search_http_500_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="server error")

    with pytest.raises(AdapterError):
        make_adapter(handler).search("python")


def test_hr_card_sends_valid_sign_header() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["sign"] = request.headers.get("sign", "")
        seen["expected"] = _expected_sign(request)
        return httpx.Response(
            200,
            json={"status": "1", "resultbody": {"hrInfoVO": {"hrName": "张女士"}}},
        )

    card = make_adapter(handler).hr_card("hr_1001", job_id="100001")

    assert seen["sign"], "HR 名片请求缺少 sign 头"
    assert seen["sign"] == seen["expected"]
    assert isinstance(card, dict)
