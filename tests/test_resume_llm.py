"""resume/llm.py 的离线测试 (httpx.MockTransport)."""

from __future__ import annotations

import json

import httpx
import pytest

from jobhunt.resume.llm import LLMError, chat

URL = "http://127.0.0.1:3425/v1/chat/completions"


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _ok(content: str) -> httpx.Response:
    return httpx.Response(
        200, json={"choices": [{"message": {"content": content}}]}
    )


def test_chat_success() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["payload"] = json.loads(request.content)
        return _ok("  改写结果  ")

    with _client(handler) as client:
        result = chat(
            [{"role": "user", "content": "hi"}],
            client=client,
            model="primary",
            fallback_model="backup",
        )

    assert result == "改写结果"
    assert seen["url"] == URL
    assert seen["payload"]["model"] == "primary"
    assert seen["payload"]["messages"] == [{"role": "user", "content": "hi"}]


def test_chat_retries_primary_then_succeeds() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["model"])
        if len(calls) < 3:
            return httpx.Response(500, text="boom")
        return _ok("ok")

    with _client(handler) as client:
        result = chat(
            [{"role": "user", "content": "x"}],
            client=client,
            model="primary",
            fallback_model="backup",
            retries=2,
            backoff=0.0,
        )

    assert result == "ok"
    assert calls == ["primary", "primary", "primary"]


def test_chat_falls_back_to_secondary_model() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        calls.append(model)
        if model == "primary":
            return httpx.Response(503, text="unavailable")
        return _ok("from backup")

    with _client(handler) as client:
        result = chat(
            [{"role": "user", "content": "x"}],
            client=client,
            model="primary",
            fallback_model="backup",
            retries=1,
            backoff=0.0,
        )

    assert result == "from backup"
    assert calls == ["primary", "primary", "backup"]


def test_chat_all_attempts_fail() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    with _client(handler) as client:
        with pytest.raises(LLMError):
            chat(
                [{"role": "user", "content": "x"}],
                client=client,
                model="primary",
                fallback_model="backup",
                retries=1,
                backoff=0.0,
            )


def test_chat_invalid_response_shape() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": []})

    with _client(handler) as client:
        with pytest.raises(LLMError):
            chat(
                [{"role": "user", "content": "x"}],
                client=client,
                model="primary",
                fallback_model="backup",
                retries=0,
                backoff=0.0,
            )
