"""适配器基类 / 注册表 / 限速 的单元测试."""

from __future__ import annotations

import httpx
import pytest

from jobhunt.adapters import ADAPTERS, get_adapter
from jobhunt.adapters.base import (
    CaptchaRequired,
    NotLoggedIn,
    PlatformAdapter,
)
from jobhunt.models import JobRaw


class _DummyAdapter(PlatformAdapter):
    """测试用最小适配器."""

    platform = "dummy"

    def search(
        self,
        keyword: str,
        city: str = "",
        page: int = 1,
        page_size: int = 50,
    ) -> list[JobRaw]:
        return []


def test_captcha_is_exception() -> None:
    assert issubclass(CaptchaRequired, Exception)


def test_throttle_first_call_no_wait() -> None:
    sleeps: list[float] = []
    adapter = _DummyAdapter(
        None,
        None,
        throttle_interval=1.0,
        throttle_jitter=0.0,
        sleep=sleeps.append,
    )
    adapter._throttle()
    assert sleeps == []


def test_throttle_second_call_sleeps() -> None:
    sleeps: list[float] = []
    adapter = _DummyAdapter(
        None,
        None,
        throttle_interval=1.0,
        throttle_jitter=0.0,
        sleep=sleeps.append,
    )
    adapter._throttle()
    adapter._throttle()
    assert len(sleeps) == 1
    assert sleeps[0] > 0.0


def test_throttle_disabled() -> None:
    sleeps: list[float] = []
    adapter = _DummyAdapter(
        None,
        None,
        throttle_interval=0.0,
        throttle_jitter=0.0,
        sleep=sleeps.append,
    )
    adapter._throttle()
    adapter._throttle()
    assert sleeps == []
    assert adapter.throttle_enabled is False


def test_get_adapter_registry() -> None:
    adapter = get_adapter("JOB51")
    assert isinstance(adapter, ADAPTERS["job51"])
    adapter.close()


def test_get_adapter_unknown_platform() -> None:
    with pytest.raises(ValueError):
        get_adapter("no-such-platform")


def test_stub_adapter_raises() -> None:
    stub = get_adapter("zhipin")
    with pytest.raises(NotImplementedError):
        stub.search("python")
    with pytest.raises(NotImplementedError):
        stub.greet("1", "hello")
    assert stub.session_check() is False


def test_captcha_on_403() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="forbidden")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = _DummyAdapter(
        None, client, throttle_interval=0.0, throttle_jitter=0.0
    )
    with pytest.raises(CaptchaRequired):
        adapter.get("https://example.com/x")


def test_not_logged_in_on_401() -> None:
    """401 是"未登录", 不是验证码/风控."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"code": 401, "message": "unauthorized"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = _DummyAdapter(
        None, client, throttle_interval=0.0, throttle_jitter=0.0
    )
    with pytest.raises(NotLoggedIn):
        adapter.get("https://example.com/x")


def test_not_logged_in_is_adapter_error_subclass() -> None:
    from jobhunt.adapters.base import AdapterError

    assert issubclass(NotLoggedIn, AdapterError)
    assert issubclass(CaptchaRequired, AdapterError)
    assert not issubclass(NotLoggedIn, CaptchaRequired)


def test_json_with_captcha_marker_is_captcha() -> None:
    """JSON 响应里明确出现 captcha 也要判为验证码."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"code": 1001, "message": "请完成验证码", "type": "captcha"},
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = _DummyAdapter(
        None, client, throttle_interval=0.0, throttle_jitter=0.0
    )
    with pytest.raises(CaptchaRequired):
        adapter.get("https://example.com/x")


def test_json_business_field_not_mistaken_for_captcha() -> None:
    """JSON 业务字段里出现"验证"字样不算验证码."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"code": 0, "data": {"needVerify": False, "msg": "验证手机号"}}
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = _DummyAdapter(
        None, client, throttle_interval=0.0, throttle_jitter=0.0
    )
    resp = adapter.get("https://example.com/x")
    assert resp.status_code == 200


def test_captcha_on_marker_page() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>请输入验证码</html>")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = _DummyAdapter(
        None, client, throttle_interval=0.0, throttle_jitter=0.0
    )
    with pytest.raises(CaptchaRequired):
        adapter.get("https://example.com/x")


def test_default_headers_applied_to_injected_client() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["ua"] = request.headers.get("user-agent", "")
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    adapter = _DummyAdapter(
        None, client, throttle_interval=0.0, throttle_jitter=0.0
    )
    adapter.get("https://example.com/x")
    assert captured["ua"]
