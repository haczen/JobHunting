"""五个平台的登录流程入口。凭证只在 success 回执 data['credential'] 中返回。"""
from __future__ import annotations

from typing import Any

import httpx

from ..models import LoginMethod
from .base import LoginFlow
from .job51 import Job51LoginFlow
from .wuba58 import Wuba58LoginFlow
from .yupao import YupaoLoginFlow
from .zhaopin import ZhaopinLoginFlow
from .zhipin import ZhipinLoginFlow

FLOWS: dict[str, type[LoginFlow]] = {
    "wuba58": Wuba58LoginFlow,
    "zhipin": ZhipinLoginFlow,
    "zhaopin": ZhaopinLoginFlow,
    "yupao": YupaoLoginFlow,
    "job51": Job51LoginFlow,
}


def get_login_flow(platform: str, client: httpx.Client | None = None, **kwargs: Any) -> LoginFlow:
    """创建独立的登录流程实例；传入 MockTransport 客户端可离线测试。"""
    key = (platform or "").strip().lower()
    if key not in FLOWS:
        raise ValueError("未知登录平台")
    return FLOWS[key](client=client, **kwargs)


def supported_methods(platform: str) -> list[LoginMethod]:
    """展示支持的方式，未实现的方式通过 display() 标明「需补抓」。"""
    flow = get_login_flow(platform)
    try:
        return flow.login_methods()
    finally:
        flow.close()


__all__ = ["LoginFlow", "get_login_flow", "supported_methods", "FLOWS"]
