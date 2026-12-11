"""五个平台的 L1 只读心跳配置.

每个平台一条"登录态探测"请求 (URL 取自 docs/ACCOUNTS.md 第 3 节 L1),
外加一个"是否仍处于登录态"的判定函数. 这些接口都是只读的:

* Boss 直聘   GET  https://www.zhipin.com/wapi/zpuser/wap/getUserInfo.json
* 智联招聘   GET  https://fe-api.zhaopin.com/c/i/user/detail
* 51job      GET  https://cupid.51job.com/open/user-setting/user-info
* 58 同城    GET  https://message.58.com/api/msgcount
* 鱼泡网     POST https://yupao-prod.yupaowang.com/account/v2/userBase/userCenter

本模块只描述"怎么问"和"怎么判断", 不发请求; 发请求在
:mod:`jobhunt.accounts.keepalive`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

import httpx

#: 页面/JSON 里出现这些词即视为验证码/人机验证
CAPTCHA_MARKERS: tuple[str, ...] = (
    "captcha",
    "验证码",
    "人机验证",
    "滑动验证",
    "安全验证",
    "geetest",
    "yidun",
    "dun.163",
    "网易易盾",
)

#: 出现这些词即视为"未登录/登录失效"
NOT_LOGIN_MARKERS: tuple[str, ...] = (
    "未登录",
    "请登录",
    "请先登录",
    "登录失效",
    "登录已失效",
    "登录过期",
    "重新登录",
    "not login",
    "not logged",
    "unauthorized",
)

#: 心跳可能出现的"成功"code 取值
_OK_CODES: tuple[Any, ...] = (0, 200, "0", "200", "1", 1)


def _as_text(value: Any) -> str:
    """把任意值转成可比较的小写文本."""
    if value is None:
        return ""
    return str(value).strip()


def _iter_text(data: Any, depth: int = 0) -> list[str]:
    """把 JSON 里的字符串字段扁平化成列表 (限深, 避免大对象)."""
    out: list[str] = []
    if depth > 3:
        return out
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, (str, int, float)) and not isinstance(
                value, bool
            ):
                out.append(f"{key}={_as_text(value)}")
            elif isinstance(value, (dict, list)):
                out.extend(_iter_text(value, depth + 1))
    elif isinstance(data, list):
        for item in data[:20]:
            out.extend(_iter_text(item, depth + 1))
    return out


def _has_marker(data: Any, markers: tuple[str, ...]) -> bool:
    """判断 JSON 结构里是否出现任一关键词."""
    blob = " ".join(_iter_text(data)).lower()
    return any(marker.lower() in blob for marker in markers)


def _json_of(resp: httpx.Response) -> Any:
    """尝试解析 JSON, 失败返回 ``None``."""
    try:
        return resp.json()
    except Exception:  # noqa: BLE001 - 非 JSON 统一降级
        return None


def _code_of(data: Any) -> Any:
    """取响应里的状态码字段."""
    if not isinstance(data, dict):
        return None
    for key in ("code", "status", "respCode", "errno", "errorCode"):
        if key in data:
            return data[key]
    return None


def _ok_code(value: Any) -> bool:
    """状态码是否属于成功集合."""
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    return value in _OK_CODES


def base_login_rule(resp: httpx.Response) -> bool:
    """通用登录态判定: 200 + JSON + 无"未登录"标记."""
    if resp.status_code in (401, 403):
        return False
    if resp.status_code >= 400:
        return False
    data = _json_of(resp)
    if data is None:
        return False
    if _has_marker(data, NOT_LOGIN_MARKERS):
        return False
    if isinstance(data, dict):
        if "code" in data and not _ok_code(data.get("code")):
            return False
        if "status" in data and not _ok_code(data.get("status")):
            return False
    return True


def zhipin_login_rule(resp: httpx.Response) -> bool:
    """Boss: ``code == 0`` 且返回 ``zpData`` 才算登录."""
    if resp.status_code in (401, 403):
        return False
    data = _json_of(resp)
    if not isinstance(data, dict):
        return False
    if _has_marker(data, NOT_LOGIN_MARKERS):
        return False
    if data.get("code") not in (0, "0"):
        return False
    return isinstance(data.get("zpData"), (dict, list))


def zhaopin_login_rule(resp: httpx.Response) -> bool:
    """智联: 200 且 JSON 里有 ``data`` / 用户字段."""
    if resp.status_code in (401, 403):
        return False
    data = _json_of(resp)
    if not isinstance(data, dict):
        return False
    if _has_marker(data, NOT_LOGIN_MARKERS):
        return False
    if "code" in data and not _ok_code(data.get("code")):
        return False
    return any(k in data for k in ("data", "result", "user", "userId", "id"))


def job51_login_rule(resp: httpx.Response) -> bool:
    """51job: ``status == '1'`` 且无未登录标记."""
    if resp.status_code in (401, 403):
        return False
    data = _json_of(resp)
    if not isinstance(data, dict):
        return False
    if _has_marker(data, NOT_LOGIN_MARKERS):
        return False
    status = data.get("status")
    return str(status) == "1"


def wuba58_login_rule(resp: httpx.Response) -> bool:
    """58: 200 且返回消息数/用户信息之一."""
    if resp.status_code in (401, 403):
        return False
    data = _json_of(resp)
    if not isinstance(data, dict):
        return False
    if _has_marker(data, NOT_LOGIN_MARKERS):
        return False
    code = _code_of(data)
    if code is not None and not _ok_code(code):
        return False
    return any(
        k in data for k in ("msgcount", "respCode", "data", "result", "userInfo")
    )


def yupao_login_rule(resp: httpx.Response) -> bool:
    """鱼泡: ``code == 0`` 且返回用户中心数据."""
    if resp.status_code in (401, 403):
        return False
    data = _json_of(resp)
    if not isinstance(data, dict):
        return False
    if _has_marker(data, NOT_LOGIN_MARKERS):
        return False
    code = data.get("code")
    if code is not None and not _ok_code(code):
        return False
    return any(k in data for k in ("data", "result", "userInfo", "userBase"))


def _job51_params() -> dict[str, Any]:
    """51job 接口必需的 api_key 与秒级时间戳."""
    import time

    return {"api_key": "51job", "timestamp": int(time.time())}


#: 51job 前端公开 JS 里写死的 HMAC 密钥 (站点常量, 非账号凭证; 抓包 8/8 条签名验证一致)
_JOB51_SIGN_KEY = "abfc8f9dcf8c3f3d8aa294ac5f2cf2cc7767e5592590f39c3f503271dd68562b"


def job51_sign(path_query: str) -> dict[str, str]:
    """51job: ``sign = HMAC-SHA256(路径+查询串, 站点密钥)`` (十六进制)."""
    import hashlib
    import hmac

    digest = hmac.new(
        _JOB51_SIGN_KEY.encode(), path_query.encode(), hashlib.sha256
    ).hexdigest()
    return {"sign": digest}


def _wuba58_params() -> dict[str, Any]:
    """58 个人信息面板的 JSONP 回调与毫秒时间戳."""
    import time

    ms = int(time.time() * 1000)
    return {"callback": f"jQuery_{ms}", "_": ms}


def wuba58_page_login_rule(resp: httpx.Response) -> bool:
    """58: 个人信息面板里出现用户名区块才算登录 (响应是 JSONP 包着的 HTML)."""
    if resp.status_code in (401, 403) or resp.status_code >= 400:
        return False
    try:
        text = resp.text or ""
    except Exception:  # noqa: BLE001
        return False
    return "uc-uname" in text or "uc-user-info" in text


@dataclass(frozen=True)
class HeartbeatConfig:
    """一个平台的只读心跳配置."""

    platform: str
    method: str
    url: str
    referer: str = ""
    headers: Mapping[str, str] = field(default_factory=dict)
    json_body: Any = None
    layer: str = "L1"
    note: str = ""
    login_rule: Callable[[httpx.Response], bool] = base_login_rule
    #: 每次请求动态生成的查询参数 (如时间戳、JSONP 回调名)
    params_factory: Callable[[], Mapping[str, Any]] | None = None
    #: 按最终 "路径?查询串" 计算额外请求头 (如 51job 的 sign)
    signer: Callable[[str], Mapping[str, str]] | None = None

    def build_params(self) -> dict[str, Any]:
        """生成本次请求的查询参数 (无则空字典)."""
        if self.params_factory is None:
            return {}
        return dict(self.params_factory())

    def prepare(self) -> tuple[str, dict[str, str]]:
        """返回 ``(完整 URL, 签名头)``: 先拼查询串, 再按它计算签名."""
        from urllib.parse import urlencode, urlparse

        url = self.url
        params = self.build_params()
        if params:
            url = url + ("&" if "?" in url else "?") + urlencode(params)
        extra: dict[str, str] = {}
        if self.signer is not None:
            parsed = urlparse(url)
            path_query = parsed.path + ("?" + parsed.query if parsed.query else "")
            extra = {str(k): str(v) for k, v in self.signer(path_query).items()}
        return url, extra

    def request_kwargs(self) -> dict[str, Any]:
        """返回传给 ``httpx.Client.request`` 的额外参数 (不含 cookies)."""
        kwargs: dict[str, Any] = {}
        headers = dict(self.headers)
        if self.referer:
            headers.setdefault("Referer", self.referer)
        if headers:
            kwargs["headers"] = headers
        if self.json_body is not None:
            kwargs["json"] = self.json_body
        return kwargs

    def is_logged_in(self, resp: httpx.Response) -> bool:
        """按平台规则判断响应是否代表已登录."""
        return bool(self.login_rule(resp))


HEARTBEATS: dict[str, HeartbeatConfig] = {
    "zhipin": HeartbeatConfig(
        platform="zhipin",
        method="GET",
        url="https://www.zhipin.com/wapi/zpuser/wap/getUserInfo.json",
        referer="https://www.zhipin.com/web/geek/job",
        note="Boss 用户信息 (只读)",
        login_rule=zhipin_login_rule,
    ),
    "zhaopin": HeartbeatConfig(
        platform="zhaopin",
        method="GET",
        url="https://fe-api.zhaopin.com/c/i/user/detail",
        referer="https://www.zhaopin.com/",
        headers={"Accept": "application/json, text/plain, */*"},
        note="智联用户详情 (只读)",
        login_rule=zhaopin_login_rule,
    ),
    "job51": HeartbeatConfig(
        platform="job51",
        method="GET",
        url="https://cupid.51job.com/open/user-setting/user-info",
        referer="https://we.51job.com/",
        headers={"Accept": "application/json, text/plain, */*"},
        note="51job 用户设置 (只读)",
        login_rule=job51_login_rule,
        params_factory=_job51_params,
        signer=job51_sign,
    ),
    "wuba58": HeartbeatConfig(
        platform="wuba58",
        method="GET",
        url="https://my.58.com/webpart/userbasicinfo",
        referer="https://my.58.com/",
        note="58 个人信息面板 (只读, JSONP 内含用户名)",
        login_rule=wuba58_page_login_rule,
        params_factory=_wuba58_params,
    ),
    "yupao": HeartbeatConfig(
        platform="yupao",
        method="POST",
        url="https://yupao-prod.yupaowang.com/account/v2/userBase/userCenter",
        referer="https://www.yupao.com/",
        headers={"Content-Type": "application/json", "Origin": "https://www.yupao.com"},
        json_body={},
        note="鱼泡用户中心 (只读)",
        login_rule=yupao_login_rule,
    ),
}

#: 平台顺序 (控制台展示用)
PLATFORMS: tuple[str, ...] = ("job51", "zhipin", "zhaopin", "wuba58", "yupao")


def normalize_platform(platform: str) -> str:
    """规整平台名 (小写, 去空白)."""
    return (platform or "").strip().lower()


def get_heartbeat(platform: str) -> HeartbeatConfig | None:
    """按平台取心跳配置; 未知平台返回 ``None``."""
    return HEARTBEATS.get(normalize_platform(platform))


def list_heartbeats() -> list[HeartbeatConfig]:
    """按固定顺序返回全部心跳配置."""
    return [HEARTBEATS[p] for p in PLATFORMS if p in HEARTBEATS]


def has_captcha_marker(text: str) -> bool:
    """文本里是否含验证码特征."""
    low = (text or "").lower()
    return any(marker.lower() in low for marker in CAPTCHA_MARKERS)
