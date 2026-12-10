"""OpenAI 兼容接口的薄封装, 默认指向本地 magpie 服务.

调用失败时先对主模型重试 ``retries`` 次, 仍失败则切换备用模型再试.
所有网络请求都可通过注入 ``httpx.Client`` 替换, 便于测试.
"""

from __future__ import annotations

import time
from typing import Any, Mapping, Sequence

import httpx

from ..config import (
    DEFAULT_LLM_FALLBACK_MODEL,
    DEFAULT_LLM_MODEL,
    DEFAULT_LLM_URL,
)


class LLMError(RuntimeError):
    """LLM 调用失败 (网络错误、非 2xx 或响应结构不合法)."""


def _extract_content(data: Any) -> str:
    """从 OpenAI 兼容响应中取出 ``choices[0].message.content``."""
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"LLM 响应结构异常: {data!r}") from exc
    if not isinstance(content, str) or not content.strip():
        raise LLMError("LLM 返回内容为空")
    return content.strip()


def _post_once(
    client: httpx.Client,
    url: str,
    payload: dict[str, Any],
    timeout: float,
) -> str:
    """发送一次请求并解析内容, 任何异常都转成 :class:`LLMError`."""
    resp = client.post(url, json=payload, timeout=timeout)
    if resp.status_code >= 400:
        body = (resp.text or "")[:200]
        raise LLMError(f"HTTP {resp.status_code}: {body}")
    try:
        data = resp.json()
    except ValueError as exc:
        raise LLMError(f"响应不是合法 JSON: {exc}") from exc
    return _extract_content(data)


def chat(
    messages: Sequence[Mapping[str, str]],
    *,
    client: httpx.Client | None = None,
    url: str = DEFAULT_LLM_URL,
    model: str = DEFAULT_LLM_MODEL,
    fallback_model: str = DEFAULT_LLM_FALLBACK_MODEL,
    timeout: float = 90.0,
    retries: int = 2,
    backoff: float = 0.5,
    extra: Mapping[str, Any] | None = None,
) -> str:
    """调用 OpenAI 兼容的 ``chat/completions`` 接口并返回文本内容.

    :param messages: OpenAI 格式消息列表.
    :param client: 可注入的 ``httpx.Client``; ``None`` 时内部创建并关闭.
    :param url: 接口地址.
    :param model: 主模型名.
    :param fallback_model: 主模型全部失败后使用的备用模型.
    :param timeout: 单次请求超时秒数.
    :param retries: 每个模型在首次失败后的重试次数.
    :param backoff: 重试退避基数 (秒), 测试可传 0.
    :param extra: 合并进请求体的额外字段.
    :raises LLMError: 所有模型与重试均失败.
    """
    if retries < 0:
        retries = 0

    models: list[str] = [model]
    if fallback_model and fallback_model != model:
        models.append(fallback_model)

    payload_messages = [dict(m) for m in messages]
    own_client = client is None
    http_client = client or httpx.Client(timeout=timeout)
    errors: list[str] = []

    try:
        for model_name in models:
            payload: dict[str, Any] = {
                "model": model_name,
                "messages": payload_messages,
                "temperature": 0.3,
            }
            if extra:
                payload.update(extra)

            for attempt in range(retries + 1):
                try:
                    return _post_once(http_client, url, payload, timeout)
                except (httpx.HTTPError, LLMError) as exc:
                    errors.append(f"{model_name}#{attempt + 1}: {exc}")
                    if attempt < retries and backoff > 0:
                        time.sleep(backoff * (2**attempt))
    finally:
        if own_client:
            http_client.close()

    raise LLMError("LLM 调用失败: " + " | ".join(errors))
