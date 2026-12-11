"""鱼泡 (yupao) 请求签名.

签名规则从站点前端 ``main-*.js`` 还原, 并用抓包里的真实请求逐条校验一致::

    params = 请求体 + {timestamp: <毫秒字符串>, nonce: <0..999999 字符串>}
    text   = 递归按 key 排序后拼成 "k=v&" + 固定盐
    sign   = SHA256(text).hexdigest()

本模块只做纯计算与请求组装, 不读数据库、不写日志、不落盘凭证.
"""

from __future__ import annotations

import hashlib
import json
import random
from typing import Any, Mapping

import httpx

API_ROOT = "https://yupao-prod.yupaowang.com"
USER_CENTER_PATH = "/account/v2/userBase/userCenter"
DEVICE_PATH = "/griffin/v1/shumeng/device/h5/fallback"

#: 前端 ``main`` 脚本里写死的签名盐 (站点常量, 非账号凭证)
SIGN_SALT = "*js1(Uc_m12j%hsn#1o%cn1"

#: 签名所需的固定请求头 (取自已验证的抓包, 均为版本/来源标识, 不含凭证)
BASE_HEADERS: dict[str, str] = {
    "reqsource": "YPZP",
    "business": "YPZP",
    "packageversion": "9.42.0",
    "packagename": "yp.pc",
    "runtime": "PC",
    "runtimeversion": "134.0.6998.205",
    "osversion": "10",
    "os": "MACOS",
    "hybird": "NO",
    "signVersion": "1",
    "request-source": "java",
    "Content-Type": "application/json",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.yupao.com",
    "Referer": "https://www.yupao.com/",
}


def _js_value(value: Any) -> str:
    """按 JavaScript 的隐式字符串化规则输出标量."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def serialize(params: Mapping[str, Any]) -> str:
    """把参数递归按 key 排序后拼成 ``k=v&`` 形式."""
    parts: list[str] = []
    for key in sorted(params):
        value = params[key]
        if isinstance(value, (dict, list)):
            text = json.dumps(value, separators=(",", ":"), ensure_ascii=False)
        else:
            text = _js_value(value)
        parts.append(f"{key}={text}&")
    return "".join(parts)


def sign(params: Mapping[str, Any], timestamp: str, nonce: str) -> str:
    """计算签名: ``SHA256(排序串 + 盐)`` 的小写十六进制."""
    merged = dict(params)
    merged["timestamp"] = timestamp
    merged["nonce"] = nonce
    return hashlib.sha256((serialize(merged) + SIGN_SALT).encode("utf-8")).hexdigest()


def make_nonce(rng: Any = None) -> str:
    """生成前端同款的 nonce: ``round(999999 * random())``."""
    source = rng or random
    return str(round(999999 * source.random()))


def make_timestamp(clock_ms: int) -> str:
    """把毫秒时间戳转成字符串 (前端用 ``Date.now()`` 的字符串形式)."""
    return str(int(clock_ms))


def build_headers(
    body: Mapping[str, Any],
    token: str,
    *,
    timestamp: str,
    nonce: str,
    device_id: str = "",
    ua: str = "",
    userrole: str = "",
) -> dict[str, str]:
    """组装带签名的请求头 (签名覆盖请求体 + timestamp + nonce)."""
    headers = dict(BASE_HEADERS)
    headers["timestamp"] = timestamp
    headers["nonce"] = nonce
    headers["sign"] = sign(body, timestamp, nonce)
    if token:
        headers["token"] = token
    if device_id:
        headers["deviceId"] = device_id
    if userrole:
        headers["userrole"] = userrole
    if ua:
        headers["User-Agent"] = ua
    return headers


def post_signed(
    client: httpx.Client,
    path: str,
    body: Mapping[str, Any],
    token: str,
    *,
    device_id: str = "",
    ua: str = "",
    userrole: str = "",
    now_ms: int,
    nonce: str,
    timeout: float = 20.0,
) -> httpx.Response:
    """发出一次带签名的 POST 请求."""
    timestamp = make_timestamp(now_ms)
    headers = build_headers(
        body, token, timestamp=timestamp, nonce=nonce,
        device_id=device_id, ua=ua, userrole=userrole,
    )
    return client.post(
        API_ROOT + path, headers=headers, json=dict(body), timeout=timeout
    )


def device_id_from_response(response: httpx.Response) -> str:
    """从设备接口响应里取出 ``deviceId``; 取不到返回空串."""
    try:
        payload = response.json()
    except (ValueError, TypeError):
        return ""
    if not isinstance(payload, dict):
        return ""
    data = payload.get("data")
    if not isinstance(data, dict):
        return ""
    value = data.get("deviceId")
    return str(value) if isinstance(value, str) else ""


def fetch_device_id(
    client: httpx.Client,
    token: str,
    *,
    now_ms: int,
    nonce: str,
    ua: str = "",
    timeout: float = 15.0,
) -> str:
    """向鱼泡设备接口申请一个新的 ``deviceId`` (失败返回空串)."""
    try:
        response = post_signed(
            client, DEVICE_PATH, {"pkg": "h5_mkbgqcxxpu"}, token,
            ua=ua, now_ms=now_ms, nonce=nonce, timeout=timeout,
        )
    except httpx.HTTPError:
        return ""
    return device_id_from_response(response)


def login_state(response: httpx.Response) -> tuple[bool, str]:
    """判断用户中心响应是否代表已登录, 返回 ``(是否通过, 说明)``.

    业务码会原样写进说明, 便于定位是令牌被拒 (401) 还是签名/参数不对 (400).
    """
    try:
        payload = response.json()
    except (ValueError, TypeError):
        return False, f"响应不是 JSON (HTTP {response.status_code})"
    if not isinstance(payload, dict):
        return False, "响应结构异常"
    code = payload.get("code")
    if str(code) == "0":
        data = payload.get("data")
        if isinstance(data, dict) and data:
            return True, "登录态有效"
        return False, "业务码 0 但未返回用户数据"
    return False, f"鱼泡业务码 {str(code)[:16]}"