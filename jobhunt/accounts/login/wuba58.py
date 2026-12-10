"""58 同城：已见二维码获取和短信初始化/发送/提交；扫码轮询待补抓。"""
from __future__ import annotations

from typing import Any, Mapping

from ..models import LoginChallenge, LoginMethod, LoginStatus
from .base import LoginFlow

ROOT = "https://passport.58.com"


class Wuba58LoginFlow(LoginFlow):
    platform = "wuba58"

    def login_methods(self) -> list[LoginMethod]:
        return [LoginMethod(kind="qrcode", label="App 扫码", fields=["clientId", "listenerId", "scene", "source", "psdk-d", "psdk-v"], implemented=False, note="扫码图片参数与轮询需补抓"),
                LoginMethod(kind="sms", label="短信验证码", fields=["mobile", "init_params", "send_params", "login_params"], implemented=False, note="登录成功判据及凭证提取需补抓"),
                LoginMethod(kind="password", label="账号密码", implemented=False, note="提交接口需补抓"),
                LoginMethod(kind="import", label="导入登录态")]

    def login_start(self, method: str, params: Mapping[str, Any]) -> LoginChallenge:
        if method == "qrcode":
            query = self._require(params, "clientId", "listenerId", "scene", "source", "psdk-d", "psdk-v")
            result = self._request("GET", ROOT + "/keepalive/qrcode/imgurl", params=query).json()
            if "imgId" not in result:
                return self._new(method, "failed", message="二维码获取失败")
            image_query = dict(params.get("img_params") or {})
            if not image_query:
                # subject 的生成规则不在规格中；仅展示已取得的 url。
                return self._new(method, "pending", {"url": result.get("url", ""), "imgId": result["imgId"]}, "二维码图片 subject 参数需补抓")
            image_query.update(imgId=result["imgId"])
            self._require(image_query, "subject", "scene", "source")
            image = self._request("GET", ROOT + "/keepalive/qrcode/img", params=image_query)
            return self._new(method, "pending", {"url": result.get("url", ""), "imgId": result["imgId"], "image": image.content})
        if method == "sms":
            phone = self._require(params, "mobile")["mobile"]
            self._sms_allowed(phone)
            init_query = self._require(params, "init_params")["init_params"]
            init = self._request("GET", ROOT + "/58/mobile/init", params=init_query).json()
            data = init.get("data") or {}
            if not data.get("token"):
                return self._new(method, "failed", message="短信初始化失败")
            # getcode 的 psid、设备参数等没有生成规则，必须由调用方提供已知值。
            query = dict(self._require(params, "send_params")["send_params"])
            query.update(mobile=phone, token=data["token"])
            self._require(query, "path", "codetype", "source", "psid", "psdk-d", "psdk-v")
            sent = self._request("GET", ROOT + "/58/mobile/getcode", params=query).json()
            if not (sent.get("data") or {}).get("tokencode"):
                return self._new(method, "failed", message="短信发送失败")
            self._sms_sent(phone)
            return self._new(method, "need_input", {"fields": ["mobilecode"]},
                private={"mobile": phone, "token": data["token"], "tokencode": sent["data"]["tokencode"],
                         "login_params": params.get("login_params")})
        raise NotImplementedError("该方式需补抓")

    def login_submit(self, challenge_id: str, user_input: Mapping[str, Any]) -> LoginStatus:
        challenge = self._get(challenge_id)
        if challenge.status == "failed":
            return self._status(challenge)
        if challenge.method != "sms":
            self._todo("58 扫码轮询")
        state = self._private[challenge_id]
        code = self._require(user_input, "mobilecode")["mobilecode"]
        if not state.get("login_params"):
            self._todo("58 短信登录附加参数")
        query = dict(state["login_params"])
        query.update(mobile=state["mobile"], mobilecode=code, token=state["token"], tokencode=state["tokencode"])
        self._require(query, "source", "path", "domain", "psid", "psdk-d", "psdk-v")
        result = self._request("GET", ROOT + "/58/mobile/pc/login", params=query).json()
        # 规格仅见 data.action/facetype，未见成功判据或下发凭证。
        if result.get("code") not in (0, "0"):
            return self._change(challenge, "failed", message="短信登录未通过")
        self._todo("58 短信登录成功判据")

    def login_poll(self, challenge_id: str) -> LoginStatus:
        challenge = self._get(challenge_id)
        if challenge.status == "pending" and challenge.method == "qrcode":
            self._todo("58 二维码轮询接口")
        return self._status(challenge)
