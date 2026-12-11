"""L1 轻量心跳 (保活).

职责 (对应 docs/ACCOUNTS.md 第 3 节):

1. 对单个账号发起一次**只读**登录态探测 (:func:`run_heartbeat`);
2. 响应里的 ``Set-Cookie`` 合并进凭证并作为新一版加密回写;
3. 判定未登录 (401/403/跳登录页) => 状态置 ``need_login`` 并写事件;
4. 命中验证码/风控 => 状态置 ``captcha`` 并写事件;
5. 提供 20-40 分钟随机抖动的调度计算 (:func:`next_delay_seconds`).

``sleep`` / ``clock`` / ``rng`` / ``client`` 全部可注入, 测试不联网、不真等.
"""

from __future__ import annotations

import random
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

import httpx

from . import health, platforms, store, yupao_sign

#: 心跳间隔下限 (分钟)
MIN_INTERVAL_MINUTES = 20.0
#: 心跳间隔上限 (分钟)
MAX_INTERVAL_MINUTES = 40.0

#: 心跳结果类别
RESULT_OK = "ok"
RESULT_NEED_LOGIN = "need_login"
RESULT_CAPTCHA = "captcha"
RESULT_LIMITED = "limited"
RESULT_ERROR = "error"


@dataclass
class HeartbeatResult:
    """一次心跳的结果."""

    account_id: int
    platform: str
    ok: bool = False
    kind: str = RESULT_ERROR
    http_status: int | None = None
    note: str = ""
    status: str = ""
    health_score: float = 0.0
    new_rev: int | None = None
    set_cookie: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        """转成可 JSON 序列化的字典 (不含凭证值)."""
        return {
            "account_id": self.account_id,
            "platform": self.platform,
            "ok": self.ok,
            "kind": self.kind,
            "http_status": self.http_status,
            "note": self.note,
            "status": self.status,
            "health_score": round(float(self.health_score), 1),
            "new_rev": self.new_rev,
            "set_cookie_fields": sorted(self.set_cookie),
        }


# ---------------------------------------------------------------------------
# 调度计算
# ---------------------------------------------------------------------------


def next_delay_seconds(rng: random.Random | None = None) -> float:
    """返回下一次心跳的等待秒数 (20-40 分钟随机抖动)."""
    gen = rng or random
    minutes = gen.uniform(MIN_INTERVAL_MINUTES, MAX_INTERVAL_MINUTES)
    return minutes * 60.0


def next_delay_minutes(rng: random.Random | None = None) -> float:
    """返回下一次心跳的等待分钟数 (20-40)."""
    gen = rng or random
    return gen.uniform(MIN_INTERVAL_MINUTES, MAX_INTERVAL_MINUTES)


def schedule(
    account_ids: list[int],
    *,
    now: float = 0.0,
    rng: random.Random | None = None,
) -> list[tuple[int, float]]:
    """给一批账号算下一次心跳时间 (均匀铺开, 避免同时打).

    :returns: ``[(account_id, 绝对时间戳)]``, 按时间升序.
    """
    gen = rng or random
    if not account_ids:
        return []
    slot = next_delay_seconds(gen) / max(1, len(account_ids))
    out: list[tuple[int, float]] = []
    cursor = float(now)
    for account_id in account_ids:
        cursor += slot
        out.append((account_id, cursor))
    return out


# ---------------------------------------------------------------------------
# Cookie 合并
# ---------------------------------------------------------------------------


def parse_set_cookie(resp: httpx.Response) -> dict[str, str]:
    """把响应里的 ``Set-Cookie`` 解析成 ``{name: value}``.

    同名 Cookie 多次出现时以最后一个为准; 值为空 (删除指令) 记为 ``''``.
    """
    out: dict[str, str] = {}
    try:
        headers = resp.headers.get_list("set-cookie")
    except AttributeError:  # pragma: no cover - 非 httpx 响应
        headers = []
    if not headers:
        raw = resp.headers.get("set-cookie", "")
        headers = [raw] if raw else []
    for line in headers:
        first, _, _rest = line.partition(";")
        name, sep, value = first.partition("=")
        if not sep:
            continue
        name = name.strip()
        if not name:
            continue
        out[name] = value.strip()
    return out


def merge_cookies(
    credential: Mapping[str, Any], new_cookies: Mapping[str, str]
) -> dict[str, Any]:
    """把新 Cookie 合并进凭证 (值非空才覆盖), 返回新字典."""
    merged = dict(credential or {})
    cookies = dict(merged.get("cookies") or {})
    for name, value in new_cookies.items():
        if value:
            cookies[str(name)] = str(value)
    merged["cookies"] = cookies
    return merged


# ---------------------------------------------------------------------------
# 心跳
# ---------------------------------------------------------------------------


def _build_client(
    client: httpx.Client | None, timeout: float = 30.0
) -> tuple[httpx.Client, bool]:
    """返回 (客户端, 是否本次新建)."""
    if client is not None:
        return client, False
    return httpx.Client(timeout=timeout), True


def _cookie_header(credential: Mapping[str, Any]) -> str:
    """把凭证里的 Cookie 拼成请求头."""
    cookies = credential.get("cookies") or {}
    if not isinstance(cookies, Mapping):
        return ""
    return "; ".join(f"{k}={v}" for k, v in cookies.items() if v)


def _auth_headers(
    config: platforms.HeartbeatConfig,
    credential: Mapping[str, Any],
    ua: str,
) -> dict[str, str]:
    """组装请求头: 配置头 + 凭证头 + UA + Cookie."""
    headers: dict[str, str] = {}
    headers.update({str(k): str(v) for k, v in config.headers.items()})
    cred_headers = credential.get("headers") or {}
    if isinstance(cred_headers, Mapping):
        for key, value in cred_headers.items():
            if value:
                headers[str(key)] = str(value)
    if ua:
        headers["User-Agent"] = ua
    cookie = _cookie_header(credential)
    if cookie:
        headers["Cookie"] = cookie
    if config.referer:
        headers.setdefault("Referer", config.referer)
    return headers


def _classify(
    config: platforms.HeartbeatConfig, resp: httpx.Response
) -> tuple[str, str]:
    """把响应归类成 ``(kind, note)``."""
    text = ""
    try:
        text = resp.text or ""
    except Exception:  # noqa: BLE001 - 流式响应读失败
        text = ""
    if platforms.has_captcha_marker(text):
        return RESULT_CAPTCHA, "命中验证码/风控"
    if resp.status_code == 429:
        return RESULT_LIMITED, "被限流 (429)"
    if resp.status_code in (401, 403):
        return RESULT_NEED_LOGIN, f"未登录 (HTTP {resp.status_code})"
    if resp.status_code >= 500:
        return RESULT_ERROR, f"服务端错误 (HTTP {resp.status_code})"
    if resp.status_code >= 400:
        return RESULT_ERROR, f"请求失败 (HTTP {resp.status_code})"
    if config.is_logged_in(resp):
        return RESULT_OK, "登录态有效"
    if config.platform == "yupao":
        try:
            payload = resp.json()
            if isinstance(payload, dict):
                code = payload.get("code")
                if isinstance(code, (int, str)):
                    return RESULT_NEED_LOGIN, f"鱼泡业务码 {str(code)[:24]}：登录态未通过"
        except (ValueError, TypeError):
            pass
    return RESULT_NEED_LOGIN, "响应判定为未登录"


def _yupao_token(credential: Mapping[str, Any]) -> str:
    """从凭证里取出鱼泡登录令牌 (优先请求头, 其次 Cookie)."""
    for section in ("headers", "cookies"):
        values = credential.get(section) or {}
        if not isinstance(values, Mapping):
            continue
        for name, value in values.items():
            if str(name).lower() == "token" and value:
                return str(value)
    return ""


def _yupao_heartbeat(
    conn: sqlite3.Connection,
    account_id: int,
    client: httpx.Client,
    credential: Mapping[str, Any],
    ua: str,
    key: Any,
    timeout: float,
) -> tuple[httpx.Response | None, str, Mapping[str, Any]]:
    """鱼泡专用心跳: 补 deviceId, 按站点算法签名后请求用户中心."""
    token = _yupao_token(credential)
    if not token:
        return None, "缺少鱼泡登录令牌", credential

    headers = credential.get("headers") or {}
    device_id = str(headers.get("deviceId") or "") if isinstance(headers, Mapping) else ""
    rng = random.SystemRandom()
    now_ms = int(time.time() * 1000)
    updated: Mapping[str, Any] = credential
    if not device_id:
        device_id = yupao_sign.fetch_device_id(
            client, token, now_ms=now_ms, nonce=yupao_sign.make_nonce(rng),
            ua=ua, timeout=timeout,
        )
        if device_id:
            merged = dict(credential)
            merged_headers = dict(headers) if isinstance(headers, Mapping) else {}
            merged_headers["deviceId"] = device_id
            merged["headers"] = merged_headers
            try:
                store.save_credential(conn, account_id, merged, key=key)
                updated = merged
            except Exception:  # noqa: BLE001 - 写回失败不影响本次心跳
                updated = merged

    try:
        response = yupao_sign.post_signed(
            client,
            yupao_sign.USER_CENTER_PATH,
            {"token": token},
            token,
            device_id=device_id,
            ua=ua,
            userrole=str(headers.get("userrole") or "2") if isinstance(headers, Mapping) else "2",
            now_ms=now_ms,
            nonce=yupao_sign.make_nonce(rng),
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        return None, f"网络错误: {type(exc).__name__}", updated
    return response, "", updated


def run_heartbeat(
    conn: sqlite3.Connection,
    account_id: int | Any,
    *,
    client: httpx.Client | None = None,
    key: str | bytes | None = None,
    sleep: Callable[[float], None] | None = None,
    clock: Callable[[], float] | None = None,
    timeout: float = 30.0,
) -> HeartbeatResult:
    """对一个账号执行一次 L1 心跳.

    :param conn: 账号库连接.
    :param account_id: 账号 id 或 :class:`jobhunt.accounts.models.Account`.
    :param client: 可注入的 ``httpx.Client`` (测试用 MockTransport).
    :param key: Fernet 密钥; ``None`` 读 ``JH_KEY``.
    :param sleep: 保留参数 (L1 内部不睡眠, 便于注入).
    :param clock: 时钟函数 (未用, 保持签名一致).
    :returns: :class:`HeartbeatResult`.
    """
    _ = (sleep, clock)

    account = (
        account_id
        if hasattr(account_id, "platform")
        else store.get_account(conn, int(account_id))
    )
    if account is None:
        raise ValueError(f"账号不存在: {account_id!r}")

    aid = int(account.id or 0)
    platform = platforms.normalize_platform(account.platform)
    config = platforms.get_heartbeat(platform)
    if config is None:
        result = HeartbeatResult(
            account_id=aid,
            platform=platform,
            ok=False,
            kind=RESULT_ERROR,
            note=f"平台无心跳配置: {platform}",
            status=account.status,
            health_score=account.health_score,
        )
        store.log_keepalive(
            conn, aid, layer="L1", ok=False, note=result.note
        )
        return result

    credential = store.load_credential(conn, aid, key=key) or {}
    ua = account.ua or str(credential.get("ua") or "")
    headers = _auth_headers(config, credential, ua)

    http_client, owned = _build_client(client, timeout)
    resp: httpx.Response | None = None
    error_note = ""
    request_kwargs = config.request_kwargs()
    if platform == "yupao":
        resp, error_note, credential = _yupao_heartbeat(
            conn, aid, http_client, credential, ua, key, timeout,
        )
    else:
        try:
            req_url, sign_headers = config.prepare()
            headers.update(sign_headers)
            resp = http_client.request(
                config.method,
                req_url,
                headers=headers,
                json=request_kwargs.get("json"),
            )
        except httpx.HTTPError as exc:
            error_note = f"网络错误: {type(exc).__name__}"
    if owned:
        http_client.close()

    result = HeartbeatResult(
        account_id=aid,
        platform=platform,
        status=account.status,
        health_score=account.health_score,
    )

    if resp is None:
        new_score = health.apply_result(
            account.health_score, ok=False, http_status=None
        )
        store.update_account(
            conn, aid, health_score=new_score, last_check=store.now_iso()
        )
        store.log_keepalive(
            conn, aid, layer="L1", ok=False, note=error_note
        )
        result.kind = RESULT_ERROR
        result.note = error_note
        result.health_score = new_score
        result.status = account.status
        return result

    kind, note = _classify(config, resp)
    set_cookie = parse_set_cookie(resp)
    result.http_status = resp.status_code
    result.kind = kind
    result.note = note
    result.set_cookie = set_cookie
    result.ok = kind == RESULT_OK

    # 1) Set-Cookie 回写 (无论登录是否有效都先合并, 失效时也可能下发清理指令)
    if set_cookie:
        merged = merge_cookies(credential, set_cookie)
        result.new_rev = store.save_credential(
            conn, aid, merged, key=key
        )

    # 2) 健康分 + 状态
    new_score = health.apply_result(
        account.health_score,
        ok=kind == RESULT_OK,
        http_status=resp.status_code,
        captcha=kind == RESULT_CAPTCHA,
        need_login=kind == RESULT_NEED_LOGIN,
    )
    result.health_score = new_score

    if kind == RESULT_OK:
        store.update_account(
            conn,
            aid,
            health_score=new_score,
            last_ok=store.now_iso(),
            last_check=store.now_iso(),
        )
        result.status = account.status
        # 之前被判未登录、现在心跳通过: 恢复为 active (验证码/限流状态不自动恢复)
        if account.status == "need_login":
            store.set_status(
                conn, aid, "active", detail="心跳恢复", event_kind="login"
            )
            result.status = "active"
    elif kind == RESULT_CAPTCHA:
        store.set_status(
            conn,
            aid,
            "captcha",
            detail=note,
            event_kind="captcha",
        )
        store.update_account(conn, aid, health_score=new_score)
        result.status = "captcha"
    elif kind == RESULT_NEED_LOGIN:
        store.set_status(
            conn, aid, "need_login", detail=note, event_kind="expired"
        )
        store.update_account(conn, aid, health_score=new_score)
        result.status = "need_login"
    elif kind == RESULT_LIMITED:
        store.set_status(
            conn, aid, "limited", detail=note, event_kind="limited"
        )
        store.update_account(conn, aid, health_score=new_score)
        result.status = "limited"
    else:
        store.update_account(
            conn, aid, health_score=new_score, last_check=store.now_iso()
        )
        result.status = account.status

    store.log_keepalive(
        conn,
        aid,
        layer="L1",
        ok=result.ok,
        http_status=resp.status_code,
        note=note,
    )
    return result


def run_heartbeats(
    conn: sqlite3.Connection,
    account_ids: list[int] | None = None,
    **kwargs: Any,
) -> list[HeartbeatResult]:
    """对一批账号依次心跳 (``account_ids`` 为空时取全部可用账号)."""
    ids = account_ids
    if ids is None:
        ids = [
            int(a.id)
            for a in store.list_accounts(conn)
            if a.is_usable() and a.id is not None
        ]
    return [run_heartbeat(conn, aid, **kwargs) for aid in ids]


def due_accounts(
    conn: sqlite3.Connection,
    *,
    now_ts: float,
    interval_seconds: float | None = None,
    platform: str | None = None,
) -> list[int]:
    """返回当前该心跳的账号 id 列表.

    以 ``last_check`` 为基准, 距上次检查超过 ``interval_seconds`` 的算到期;
    从未检查过的账号立即到期.
    """
    from datetime import datetime, timezone

    interval = (
        float(interval_seconds)
        if interval_seconds is not None
        else MIN_INTERVAL_MINUTES * 60.0
    )
    out: list[int] = []
    for account in store.list_accounts(conn, platform=platform):
        if not account.is_usable() or account.id is None:
            continue
        if not account.last_check:
            out.append(int(account.id))
            continue
        try:
            last = datetime.fromisoformat(account.last_check)
        except ValueError:
            out.append(int(account.id))
            continue
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        if now_ts - last.timestamp() >= interval:
            out.append(int(account.id))
    return out
