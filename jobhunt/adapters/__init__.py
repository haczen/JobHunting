"""适配器注册表.

:func:`get_adapter` 是唯一对外入口, 按平台名返回适配器实例.
未实现平台返回占位适配器, 调用其方法会抛 ``NotImplementedError``.
"""

from __future__ import annotations

from typing import Any

import httpx

from .base import AdapterError, CaptchaRequired, NotLoggedIn, PlatformAdapter
from .job51 import Job51Adapter
from .stubs import Wuba58Adapter, YupaoAdapter, ZhaopinAdapter, ZhipinAdapter

__all__ = [
    "ADAPTERS",
    "AdapterError",
    "CaptchaRequired",
    "NotLoggedIn",
    "PlatformAdapter",
    "get_adapter",
]

#: 平台名 -> 适配器类
ADAPTERS: dict[str, type[PlatformAdapter]] = {
    "job51": Job51Adapter,
    "zhipin": ZhipinAdapter,
    "zhaopin": ZhaopinAdapter,
    "wuba58": Wuba58Adapter,
    "yupao": YupaoAdapter,
}


def get_adapter(
    platform: str,
    credential: dict[str, Any] | None = None,
    client: httpx.Client | None = None,
    **kwargs: Any,
) -> PlatformAdapter:
    """按平台名构造适配器.

    :param platform: 平台标识, 大小写不敏感, 例如 ``'job51'``.
    :param credential: 解密后的凭证字典 (noauth 平台可为 ``None``).
    :param client: 可注入的 ``httpx.Client`` (测试用 MockTransport).
    :param kwargs: 透传给适配器构造函数的额外参数
        (``throttle_interval`` / ``throttle_jitter`` / ``sleep`` 等).
    :raises ValueError: 平台名不受支持.
    """
    key = (platform or "").strip().lower()
    cls = ADAPTERS.get(key)
    if cls is None:
        raise ValueError(
            f"未知平台: {platform!r}; 支持: {sorted(ADAPTERS)}"
        )
    return cls(credential, client, **kwargs)
