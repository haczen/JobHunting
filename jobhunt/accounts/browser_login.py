"""隔离的 Obscura CDP 手动登录会话；凭证只由内部 capture 返回。"""
from __future__ import annotations

import base64
import json
import math
import os
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from urllib.parse import urlparse, urlunparse
from urllib.request import urlopen

from .importer import PLATFORM_COOKIES, PLATFORM_HEADERS, import_credential


class BrowserLoginError(Exception):
    """浏览器引擎通信失败（消息不包含底层数据）。"""


_URLS = {
    "job51": "https://we.51job.com/pc/my/myjob",
    "zhipin": "https://www.zhipin.com/web/user/",
    "zhaopin": "https://passport.zhaopin.com/login",
    "wuba58": "https://passport.58.com/login/",
    "yupao": "https://www.yupao.com/",
}
_DOMAINS = {
    "job51": ("51job.com",), "zhipin": ("zhipin.com",),
    "zhaopin": ("zhaopin.com", "zhaopin.cn"), "wuba58": ("58.com",),
    "yupao": ("yupao.com", "yupaowang.com"),
}
_KEYS = {"Enter", "Tab", "Backspace", "Escape", "ArrowUp", "ArrowDown",
         "ArrowLeft", "ArrowRight", "Delete", "Home", "End", "Space"}
_VIEWPORT = {"width": 1280, "height": 900}
_ERROR = "浏览器登录服务暂时不可用"


def _local_endpoint(endpoint):
    parsed = urlparse(endpoint)
    if parsed.scheme not in ("http", "ws") or parsed.hostname not in ("127.0.0.1", "localhost", "::1") or parsed.username or parsed.password or parsed.fragment:
        raise ValueError("CDP 地址必须是本机地址")
    if parsed.scheme == "ws" and not (parsed.path == "/devtools/browser" or parsed.path.startswith("/devtools/browser/")):
        raise ValueError("CDP 地址必须指向浏览器端点")
    return endpoint


def _browser_ws(endpoint):
    if endpoint.startswith("ws://"):
        return endpoint
    with urlopen(endpoint.rstrip("/") + "/json/version", timeout=20) as response:
        ws = json.load(response).get("webSocketDebuggerUrl", "")
    parsed = urlparse(ws)
    discovery = urlparse(endpoint)
    if parsed.hostname == "0.0.0.0" and parsed.port == discovery.port:
        ws = urlunparse(parsed._replace(netloc=f"127.0.0.1:{parsed.port}"))
    return _local_endpoint(ws)


class _CDP:
    def __init__(self, endpoint):
        import websocket
        self.ws = websocket.create_connection(_browser_ws(endpoint), timeout=40)
        self.events = deque(maxlen=200)
        self._id = 0

    def call(self, method, params=None, session_id=None):
        self._id += 1
        message = {"id": self._id, "method": method, "params": params or {}}
        if session_id:
            message["sessionId"] = session_id
        self.ws.send(json.dumps(message))
        while True:
            data = json.loads(self.ws.recv())
            if data.get("id") == self._id:
                if data.get("error"):
                    raise BrowserLoginError(_ERROR)
                return data.get("result") or {}
            if data.get("method") in ("Network.requestWillBeSent", "Network.requestWillBeSentExtraInfo"):
                self.events.append(data)

    def close(self):
        self.ws.close()


@dataclass
class _Session:
    platform: str
    client: object
    context: str
    target_session: str
    expires_at: float
    lock: object = field(default_factory=threading.RLock)


class BrowserLoginManager:
    def __init__(self, endpoint=None, *, cdp_factory=None, clock=time.time, ttl=600, max_sessions=5):
        self.endpoint = _local_endpoint(endpoint or os.environ.get("JOBHUNT_OBSCURA_CDP", "http://127.0.0.1:9224"))
        self.cdp_factory = cdp_factory or _CDP
        self.clock = clock
        self.ttl = ttl
        self.max_sessions = max_sessions
        self._sessions = {}
        self._lock = threading.RLock()

    @staticmethod
    def _call(session, method, params=None, *, browser=False):
        return session.client.call(method, params, session_id=None if browser else session.target_session)

    def _dispose(self, session):
        with session.lock:
            try:
                if session.context:
                    self._call(session, "Target.disposeBrowserContext", {"browserContextId": session.context}, browser=True)
            except Exception:
                pass
            finally:
                try:
                    session.client.close()
                except Exception:
                    pass

    def _expire(self):
        for sid, session in list(self._sessions.items()):
            if self.clock() >= session.expires_at:
                self._sessions.pop(sid)
                self._dispose(session)

    def _get(self, session_id):
        with self._lock:
            self._expire()
            if session_id not in self._sessions:
                raise KeyError("登录会话不存在")
            return self._sessions[session_id]

    def health(self) -> dict:
        """仅探测浏览器 CDP 可达性，不创建页面或浏览器上下文。"""
        try:
            if self.cdp_factory is _CDP:
                _browser_ws(self.endpoint)
            else:
                client = self.cdp_factory(self.endpoint)
                try:
                    client.call("Browser.getVersion")
                finally:
                    client.close()
            return {"available": True, "engine": "obscura"}
        except Exception:
            return {"available": False, "engine": "obscura"}

    def start(self, platform: str) -> dict:
        """在独立浏览器上下文中打开固定平台官网，返回临时会话标识。"""
        if not isinstance(platform, str) or platform not in _URLS:
            raise ValueError("不支持的登录平台")
        with self._lock:
            self._expire()
            if len(self._sessions) >= self.max_sessions:
                raise ValueError("登录会话数量已达上限")
            client = None
            context = ""
            try:
                client = self.cdp_factory(self.endpoint)
                context = client.call("Target.createBrowserContext")["browserContextId"]
                if not context:
                    raise BrowserLoginError(_ERROR)
                target = client.call("Target.createTarget", {"url": "about:blank", "browserContextId": context})["targetId"]
                attached = client.call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
                session = _Session(platform, client, context, attached, self.clock() + self.ttl)
                self._call(session, "Network.enable")
                self._call(session, "Page.enable")
                self._call(session, "Emulation.setDeviceMetricsOverride", {**_VIEWPORT, "deviceScaleFactor": 1, "mobile": False})
                self._call(session, "Page.navigate", {"url": _URLS[platform]})
                sid = uuid.uuid4().hex
                self._sessions[sid] = session
                return {"session_id": sid, "platform": platform, "expires_at": session.expires_at,
                        "status": "pending", "viewport": dict(_VIEWPORT)}
            except Exception:
                if client is not None:
                    self._dispose(_Session(platform, client, context, "", 0))
                raise BrowserLoginError(_ERROR) from None

    def snapshot(self, session_id: str) -> dict:
        """返回不落盘的 PNG data URL 截图。"""
        session = self._get(session_id)
        with session.lock:
            try:
                image = self._call(session, "Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})["data"]
                return {"session_id": session_id, "status": "pending", "image": "data:image/png;base64," + image, **_VIEWPORT}
            except Exception:
                raise BrowserLoginError(_ERROR) from None

    def interact(self, session_id: str, action: dict) -> dict:
        """执行用户提供的单次点击、滚动、文字、按键或拖动操作。"""
        session = self._get(session_id)
        if not isinstance(action, dict) or len(action) != 1:
            raise ValueError("无效的浏览器操作")
        kind, args = next(iter(action.items()))
        if kind not in ("click", "scroll", "text", "key", "drag") or not isinstance(args, dict):
            raise ValueError("无效的浏览器操作")
        def coord(name, limit):
            value = args.get(name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= limit:
                raise ValueError("坐标超出视口")
            return value
        with session.lock:
            try:
                if kind in ("click", "scroll"):
                    x, y = coord("x", 1280), coord("y", 900)
                    if kind == "click":
                        for event in ("mousePressed", "mouseReleased"):
                            self._call(session, "Input.dispatchMouseEvent", {"type": event, "x": x, "y": y, "button": "left", "clickCount": 1})
                    else:
                        delta = args.get("deltaY")
                        if isinstance(delta, bool) or not isinstance(delta, (int, float)) or not math.isfinite(delta):
                            raise ValueError("无效的滚动距离")
                        self._call(session, "Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y, "deltaX": 0, "deltaY": delta})
                elif kind == "drag":
                    x1, y1 = coord("x1", 1280), coord("y1", 900)
                    x2, y2 = coord("x2", 1280), coord("y2", 900)
                    self._call(session, "Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x1, "y": y1})
                    self._call(session, "Input.dispatchMouseEvent", {"type": "mousePressed", "x": x1, "y": y1, "button": "left", "clickCount": 1})
                    for step in range(1, 11):
                        self._call(session, "Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x1 + (x2 - x1) * step / 10, "y": y1 + (y2 - y1) * step / 10, "button": "left", "buttons": 1})
                    self._call(session, "Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x2, "y": y2, "button": "left", "clickCount": 1})
                elif kind == "text":
                    text = args.get("text")
                    if not isinstance(text, str) or len(text) > 4096:
                        raise ValueError("输入文字超出限制")
                    try:
                        self._call(session, "Input.insertText", {"text": text})
                    except Exception:
                        expression = "(()=>{const e=document.activeElement;if(!e)return;const t=" + json.dumps(text, ensure_ascii=True) + ";e.value=(e.value||'')+t;e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}));})()"
                        evaluated = self._call(session, "Runtime.evaluate", {"expression": expression})
                        if evaluated.get("exceptionDetails"):
                            raise BrowserLoginError(_ERROR)
                else:
                    key = args.get("key")
                    if key not in _KEYS:
                        raise ValueError("无效的按键")
                    for event in ("keyDown", "keyUp"):
                        self._call(session, "Input.dispatchKeyEvent", {"type": event, "key": " " if key == "Space" else key})
                return {"ok": True}
            except (ValueError, KeyError, TypeError):
                raise ValueError("无效的浏览器操作") from None
            except Exception:
                raise BrowserLoginError(_ERROR) from None

    def capture(self, session_id: str) -> dict:
        """内部提取凭证；调用方应立即加密，勿返回 HTTP 响应。"""
        session = self._get(session_id)
        with session.lock:
            try:
                platform = session.platform
                allowed = _DOMAINS[platform]
                def valid(url):
                    parsed = urlparse(url)
                    host = (parsed.hostname or "").lower()
                    return parsed.scheme in ("http", "https") and any(host == d or host.endswith("." + d) for d in allowed)
                try:
                    cookies = self._call(session, "Storage.getCookies", {"browserContextId": session.context}, browser=True).get("cookies", [])
                except Exception:
                    cookies = self._call(session, "Network.getCookies", {"urls": ["https://" + d + "/" for d in allowed]}).get("cookies", [])
                cookie = "; ".join(f"{c['name']}={c['value']}" for c in reversed(cookies) if valid("https://" + str(c.get("domain", "")).lstrip(".") + "/") and c.get("name", "").lower() in {name.lower() for name in PLATFORM_COOKIES[platform]})
                observed = {}
                entries = []
                events = list(session.client.events)[-200:]
                for event in events:
                    if event.get("sessionId") != session.target_session:
                        continue
                    params = event.get("params", {})
                    rid = params.get("requestId")
                    if event.get("method") == "Network.requestWillBeSent":
                        request = params.get("request", {})
                        url = request.get("url", "")
                        if valid(url):
                            observed[rid] = url
                            entries.append({"url": url, "request_headers": request.get("headers", {})})
                    elif rid in observed:
                        entries.append({"url": observed[rid], "request_headers": params.get("headers", {})})
                expression = "(()=>({origin:location.origin,ua:navigator.userAgent,values:Object.fromEntries(" + json.dumps(list(PLATFORM_COOKIES[platform]) + list(PLATFORM_HEADERS[platform])) + ".map(k=>[k,localStorage.getItem(k)]).filter(([k,v])=>v!==null))}))()"
                result = self._call(session, "Runtime.evaluate", {"expression": expression, "returnByValue": True}).get("result", {}).get("value", {})
                if not isinstance(result, dict) or not valid(result.get("origin", "")):
                    result = {}
                values = result.get("values", {})
                entries.reverse()
                if isinstance(values, dict):
                    entries.append({"url": result.get("origin", ""), "request_headers": values})
                return import_credential(platform, cookie=cookie, entries=entries, ua=result.get("ua", ""))
            except Exception:
                raise BrowserLoginError(_ERROR) from None

    def close(self, session_id: str) -> None:
        """销毁指定会话的独立浏览器上下文及 CDP 连接。"""
        with self._lock:
            self._expire()
            session = self._sessions.pop(session_id, None)
            if session is None:
                raise KeyError("登录会话不存在")
            self._dispose(session)

    def close_all(self) -> None:
        """销毁所有仍存活的登录会话。"""
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
            for session in sessions:
                self._dispose(session)
