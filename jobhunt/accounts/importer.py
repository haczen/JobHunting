"""导入登录态: 从 Cookie 串 / Token 头 / 抓包条目里只提取登录相关字段.

设计原则:

* 只按平台白名单保留字段 (见 docs/ACCOUNTS.md 第 2 节), 其余一律丢弃;
* 输出统一是凭证字典 ``{"cookies": {...}, "headers": {...}, "url_params": {...},
  "usertoken": "", "ua": "", "proxy": ""}``, 可直接交给
  :func:`jobhunt.vault.encrypt_dict` 落库;
* :func:`redact` 保证日志里永远看不到凭证值.

本模块不读写数据库, 不联网.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping
from urllib.parse import parse_qsl, urlparse

#: 每个平台允许保留的 Cookie 字段 (大小写不敏感匹配)
PLATFORM_COOKIES: dict[str, tuple[str, ...]] = {
    "zhipin": ("wt2", "__zp_stoken__", "zp_at", "bst"),
    "zhaopin": (
        "at",
        "rt",
        "c_user_id",
        "x-zp-client-id",
        "x-zp-device-sn",
    ),
    "job51": ("51job", "guid", "ps", "slife"),
    "wuba58": (
        "PPU",
        "58uname",
        "id58",
        "passportAccount",
        "58cooper",
        # 设备/会话类 Cookie, 实测缺少会被判未登录
        "www58com",
        "xxzlbbid",
        "xxzlclientid",
        "xxzlxxid",
        "wmda_new_uuid",
        "wmda_uuid",
        "wmda_report_times",
        "wmda_visited_projects",
        "wmda_session_id_10104579731767",
    ),
    "yupao": ("TOKEN", "USERID", "ROLE", "current_identity"),
}

#: 每个平台允许保留的请求头字段
PLATFORM_HEADERS: dict[str, tuple[str, ...]] = {
    "zhipin": ("zp_token", "token", "traceid"),
    "zhaopin": (
        "x-zp-client-id",
        "x-zp-device-sn",
        "x-zp-user-id",
        "x-zp-client-type",
        "x-zp-at",
        "x-zp-rt",
    ),
    # 实测: 51job 登录态在请求头里而不是 Cookie
    "job51": (
        "usertoken",
        "api_key",
        "user-token",
        "account-id",
        "uuid",
        "sign",
        "partner",
        "property",
        "from-domain",
        "language",
    ),
    "wuba58": ("x-requested-with",),
    # 鱼泡: 设备与身份头缺一不可 (sign/nonce/timestamp 为抓包时的值, 仅用于重放验证)
    "yupao": (
        "token",
        "uid",
        "userrole",
        "deviceid",
        "business",
        "hybird",
        "os",
        "osversion",
        "packagename",
        "packageversion",
        "reqsource",
        "request-source",
        "runtime",
        "runtimeversion",
        "signversion",
        "sign",
        "nonce",
        "timestamp",
    ),
}

#: 每个平台允许保留的 URL 查询参数
PLATFORM_URL_PARAMS: dict[str, tuple[str, ...]] = {
    "job51": ("api_key", "timestamp", "usertoken"),
    "zhaopin": (),
    "zhipin": (),
    "wuba58": (),
    "yupao": (),
}

#: 白名单字段里的"敏感值", 日志脱敏时统一打码
_SENSITIVE_NAMES: frozenset[str] = frozenset(
    {
        "cookie",
        "cookies",
        "set-cookie",
        "headers",
        "authorization",
        "token",
        "zp_token",
        "usertoken",
        "at",
        "rt",
        "ps",
        "wt2",
        "__zp_stoken__",
        "bst",
        "zp_at",
        "51job",
        "guid",
        "slife",
        "ppu",
        "id58",
        "passportaccount",
        "58cooper",
        "58uname",
        "userid",
        "role",
        "current_identity",
        "api_key",
    }
)

#: 凭证字典里允许出现的键
CRED_KEYS: tuple[str, ...] = (
    "cookies",
    "headers",
    "url_params",
    "usertoken",
    "ua",
    "proxy",
)

# ---------------------------------------------------------------------------
# 白名单工具
# ---------------------------------------------------------------------------


def _norm_platform(platform: str) -> str:
    """规整平台名 (小写, 去空白)."""
    return (platform or "").strip().lower()


def supported_platforms() -> list[str]:
    """返回支持导入的平台列表."""
    return sorted(PLATFORM_COOKIES)


def _canonical(names: Iterable[str], wanted: str) -> str | None:
    """在白名单里按大小写不敏感找 ``wanted``, 返回白名单中的原始写法."""
    low = wanted.strip().lower()
    for name in names:
        if name.lower() == low:
            return name
    return None


def is_login_field(platform: str, name: str, kind: str = "cookie") -> bool:
    """判断某字段是否属于该平台的登录字段白名单.

    :param kind: ``cookie`` / ``header`` / ``param``.
    """
    plat = _norm_platform(platform)
    if kind == "cookie":
        names = PLATFORM_COOKIES.get(plat, ())
    elif kind == "header":
        names = PLATFORM_HEADERS.get(plat, ())
    elif kind == "param":
        names = PLATFORM_URL_PARAMS.get(plat, ())
    else:
        return False
    return _canonical(names, name) is not None


# ---------------------------------------------------------------------------
# 解析
# ---------------------------------------------------------------------------


def parse_cookie_string(raw: str) -> dict[str, str]:
    """把 ``'a=1; b=2'`` 解析成字典 (保留空值, 忽略非法片段)."""
    out: dict[str, str] = {}
    if not raw:
        return out
    for chunk in str(raw).split(";"):
        part = chunk.strip()
        if not part or "=" not in part:
            continue
        name, _, value = part.partition("=")
        name = name.strip()
        if not name:
            continue
        out[name] = value.strip()
    return out


def _filter_cookies(platform: str, cookies: Mapping[str, Any]) -> dict[str, str]:
    """只保留该平台白名单内的 Cookie."""
    names = PLATFORM_COOKIES.get(_norm_platform(platform), ())
    out: dict[str, str] = {}
    for key, value in cookies.items():
        canon = _canonical(names, str(key))
        if canon is None:
            continue
        text = "" if value is None else str(value)
        if text:
            out[canon] = text
    return out


def _filter_headers(platform: str, headers: Mapping[str, Any]) -> dict[str, str]:
    """只保留该平台白名单内的请求头 (忽略 Cookie 头)."""
    names = PLATFORM_HEADERS.get(_norm_platform(platform), ())
    out: dict[str, str] = {}
    for key, value in headers.items():
        low = str(key).strip().lower()
        if low in ("cookie", "set-cookie"):
            continue
        canon = _canonical(names, str(key))
        if canon is None:
            continue
        text = "" if value is None else str(value)
        if text:
            out[canon] = text
    return out


def _filter_params(platform: str, params: Mapping[str, Any]) -> dict[str, str]:
    """只保留该平台白名单内的 URL 参数."""
    names = PLATFORM_URL_PARAMS.get(_norm_platform(platform), ())
    out: dict[str, str] = {}
    for key, value in params.items():
        canon = _canonical(names, str(key))
        if canon is None:
            continue
        text = "" if value is None else str(value)
        if text:
            out[canon] = text
    return out


def _header_get(headers: Mapping[str, Any], name: str) -> str:
    """大小写不敏感地取一个头."""
    low = name.lower()
    for key, value in headers.items():
        if str(key).strip().lower() == low:
            return "" if value is None else str(value)
    return ""


# ---------------------------------------------------------------------------
# 导入入口
# ---------------------------------------------------------------------------


def empty_credential() -> dict[str, Any]:
    """返回一份空的凭证骨架."""
    return {
        "cookies": {},
        "headers": {},
        "url_params": {},
        "usertoken": "",
        "ua": "",
        "proxy": "",
    }


def _merge_into(
    cred: dict[str, Any],
    platform: str,
    *,
    cookies: Mapping[str, Any] | None = None,
    headers: Mapping[str, Any] | None = None,
    params: Mapping[str, Any] | None = None,
) -> None:
    """把过滤后的字段并入凭证字典 (不覆盖已有值)."""
    if cookies:
        for k, v in _filter_cookies(platform, cookies).items():
            cred["cookies"].setdefault(k, v)
    if headers:
        for k, v in _filter_headers(platform, headers).items():
            cred["headers"].setdefault(k, v)
    if params:
        for k, v in _filter_params(platform, params).items():
            cred["url_params"].setdefault(k, v)


def import_from_cookie_string(
    platform: str,
    cookie: str,
    *,
    ua: str = "",
    proxy: str = "",
) -> dict[str, Any]:
    """从粘贴的 Cookie 串导入登录态.

    :param platform: 平台标识, 例如 ``'zhipin'``.
    :param cookie: ``'a=1; b=2'`` 形式的 Cookie 串.
    :param ua: 该账号固定 UA (可选).
    :param proxy: 该账号出口代理 (可选).
    """
    cred = empty_credential()
    cred["ua"] = ua or ""
    cred["proxy"] = proxy or ""
    _merge_into(cred, platform, cookies=parse_cookie_string(cookie))
    return cred


def import_from_headers(
    platform: str,
    headers: Mapping[str, Any],
    *,
    ua: str = "",
    proxy: str = "",
) -> dict[str, Any]:
    """从 Token 头字典导入登录态.

    ``Cookie`` 头会被解析后按白名单过滤; 其余头按平台头白名单过滤.
    """
    cred = empty_credential()
    cred["ua"] = ua or ""
    cred["proxy"] = proxy or ""
    cookie_header = _header_get(headers, "cookie")
    if cookie_header:
        _merge_into(
            cred, platform, cookies=parse_cookie_string(cookie_header)
        )
    _merge_into(cred, platform, headers=headers)

    usertoken = cred["headers"].get("usertoken", "")
    if usertoken:
        cred["usertoken"] = usertoken
    return cred


def _entry_headers(entry: Mapping[str, Any]) -> dict[str, Any]:
    """从抓包条目里取请求头 (兼容多种字段名)."""
    for key in ("request_headers", "headers", "requestHeaders"):
        value = entry.get(key)
        if isinstance(value, Mapping):
            return dict(value)
    return {}


def _entry_url(entry: Mapping[str, Any]) -> str:
    """从抓包条目里取 URL."""
    for key in ("url", "request_url", "requestUrl"):
        value = entry.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def import_from_entries(
    platform: str,
    entries: Iterable[Mapping[str, Any]],
    *,
    ua: str = "",
    proxy: str = "",
) -> dict[str, Any]:
    """从抓包条目列表导入登录态.

    每个条目形如 ``{"request_headers": {...}, "url": "https://..."}``;
    只有白名单内的 Cookie / 请求头 / URL 参数会被保留, 其余丢弃.
    """
    cred = empty_credential()
    cred["ua"] = ua or ""
    cred["proxy"] = proxy or ""

    for entry in entries or []:
        if not isinstance(entry, Mapping):
            continue
        headers = _entry_headers(entry)
        url = _entry_url(entry)
        cookie_header = _header_get(headers, "cookie")
        if cookie_header:
            _merge_into(
                cred, platform, cookies=parse_cookie_string(cookie_header)
            )
        _merge_into(cred, platform, headers=headers)
        if url:
            query = urlparse(url).query
            if query:
                params = dict(parse_qsl(query, keep_blank_values=False))
                _merge_into(cred, platform, params=params)

    usertoken = cred["headers"].get("usertoken", "")
    if usertoken:
        cred["usertoken"] = usertoken
    return cred


def import_credential(
    platform: str,
    *,
    cookie: str = "",
    headers: Mapping[str, Any] | None = None,
    entries: Iterable[Mapping[str, Any]] | None = None,
    ua: str = "",
    proxy: str = "",
) -> dict[str, Any]:
    """统一导入入口: 三种来源可叠加, 同名字段先到先得.

    :raises ValueError: 平台不支持导入.
    """
    plat = _norm_platform(platform)
    if plat not in PLATFORM_COOKIES:
        raise ValueError(
            f"平台不支持导入登录态: {platform!r}; 支持: {supported_platforms()}"
        )

    cred = empty_credential()
    cred["ua"] = ua or ""
    cred["proxy"] = proxy or ""

    if cookie:
        _merge_into(cred, plat, cookies=parse_cookie_string(cookie))
    if headers:
        cookie_header = _header_get(headers, "cookie")
        if cookie_header:
            _merge_into(
                cred, plat, cookies=parse_cookie_string(cookie_header)
            )
        _merge_into(cred, plat, headers=headers)
    if entries:
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            entry_headers = _entry_headers(entry)
            cookie_header = _header_get(entry_headers, "cookie")
            if cookie_header:
                _merge_into(
                    cred, plat, cookies=parse_cookie_string(cookie_header)
                )
            _merge_into(cred, plat, headers=entry_headers)
            url = _entry_url(entry)
            if url:
                query = urlparse(url).query
                if query:
                    params = dict(parse_qsl(query, keep_blank_values=False))
                    _merge_into(cred, plat, params=params)

    usertoken = cred["headers"].get("usertoken", "")
    if usertoken:
        cred["usertoken"] = usertoken
    return cred


def complete_login_headers(platform: str, credential: dict[str, Any]) -> dict[str, Any]:
    """补齐可从已导入 Cookie 推导的请求头，不修改调用方原字典。"""
    cred = dict(credential)
    if _norm_platform(platform) == "yupao":
        cookies = cred.get("cookies") or {}
        headers = dict(cred.get("headers") or {})
        token = next((value for name, value in cookies.items() if name.lower() == "token" and value), "")
        if token and not any(name.lower() == "token" and value for name, value in headers.items()):
            headers["token"] = token
        cred["headers"] = headers
    return cred


def has_login_material(cred: Mapping[str, Any] | None) -> bool:
    """判断凭证字典里是否至少有一个登录字段."""
    if not cred:
        return False
    if cred.get("cookies") or cred.get("headers") or cred.get("usertoken"):
        return True
    return bool(cred.get("url_params"))


# ---------------------------------------------------------------------------
# 脱敏
# ---------------------------------------------------------------------------

_MASK = "***"


def mask_value(value: str) -> str:
    """把单个值部分打码 (保留首尾各 1-2 位), 便于排障时定位是哪个凭证.

    短值 (<=4 字符) 整体打码.
    """
    text = str(value)
    if len(text) <= 4:
        return _MASK
    if len(text) <= 8:
        return f"{text[:1]}{_MASK}{text[-1:]}"
    return f"{text[:2]}{_MASK}{text[-2:]}"


def redact(obj: Any) -> Any:
    """对任意结构做脱敏, 返回同结构的新对象.

    * 字典: 值按敏感名决定打码 (敏感名整体打码, 其余递归);
    * 列表/元组: 逐项脱敏;
    * 字符串: 若形如 ``'a=1; b=2'`` 的 Cookie 串, 逐值打码; 否则原样返回.
    """
    if isinstance(obj, Mapping):
        out: dict[str, Any] = {}
        for key, value in obj.items():
            low = str(key).strip().lower()
            if low in _SENSITIVE_NAMES:
                out[key] = _MASK
            else:
                out[key] = redact(value)
        return out
    if isinstance(obj, (list, tuple)):
        return [redact(v) for v in obj]
    if isinstance(obj, str):
        if "=" in obj and ";" in obj:
            parts: list[str] = []
            for chunk in obj.split(";"):
                name, sep, _value = chunk.strip().partition("=")
                if sep and name.strip():
                    parts.append(f"{name.strip()}={_MASK}")
                elif chunk.strip():
                    parts.append(chunk.strip())
            return "; ".join(parts)
        return obj
    return obj


def redact_credential(cred: Mapping[str, Any] | None) -> dict[str, Any]:
    """把凭证字典脱敏成"只有字段名 + 是否有值"的结构, 用于日志."""
    if not cred:
        return {}
    out: dict[str, Any] = {}
    for section in ("cookies", "headers", "url_params"):
        block = cred.get(section) or {}
        if isinstance(block, Mapping) and block:
            out[section] = {str(k): _MASK for k in block}
    for key in ("usertoken", "ua", "proxy"):
        if cred.get(key):
            out[key] = _MASK if key == "usertoken" else str(cred[key])
    return out


def describe(platform: str, cred: Mapping[str, Any] | None) -> str:
    """生成一行"哪些登录字段已导入"的日志安全描述."""
    if not cred:
        return f"{platform}: 无凭证"
    parts: list[str] = []
    for section in ("cookies", "headers", "url_params"):
        block = cred.get(section) or {}
        if isinstance(block, Mapping) and block:
            parts.append(f"{section}={len(block)}")
    if cred.get("usertoken"):
        parts.append("usertoken=1")
    if cred.get("proxy"):
        parts.append("proxy=1")
    return f"{platform}: " + (", ".join(parts) if parts else "空")
