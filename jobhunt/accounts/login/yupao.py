"""鱼泡：短信/滑块及扫码起始接口；扫码轮询与动态签名待补抓。"""
from __future__ import annotations

from typing import Any, Mapping

from ..models import LoginChallenge, LoginMethod, LoginStatus
from .base import LoginFlow

ROOT = "https://yupao-prod.yupaowang.com"


class YupaoLoginFlow(LoginFlow):
    platform = "yupao"

    def login_methods(self) -> list[LoginMethod]:
        return [LoginMethod(kind="sms", label="短信验证码", fields=["tel", "biz", "headers"], requires_captcha=True,
                            note="滑块由本人完成，签名头需调用方提供"),
                LoginMethod(kind="qrcode", label="App 扫码", fields=["headers"], implemented=False, note="扫码轮询接口需补抓"),
                LoginMethod(kind="password", label="账号密码", implemented=False), LoginMethod(kind="import", label="导入登录态")]

    def login_start(self, method: str, params: Mapping[str, Any]) -> LoginChallenge:
        if method not in ("sms", "qrcode"):
            raise NotImplementedError("该方式需补抓")
        headers = self._require(params, "headers")["headers"]
        # TODO: sign/nonce/timestamp 的计算方法未见，头由调用方提供。
        self._require(headers, "sign", "nonce", "timestamp", "deviceId")
        if method == "qrcode":
            data = self._request("POST", ROOT + "/account/v1/login/app/qrCodeV2", json={}, headers=headers).json().get("data") or {}
            if not data.get("qrCode"):
                return self._new(method, "failed", message="二维码获取失败")
            return self._new(method, "pending", {"qrCodeImg": data.get("qrCodeImg"), "qrCode": data["qrCode"]})
        body = self._require(params, "tel", "biz")
        self._sms_allowed(body["tel"])
        response = self._request("POST", ROOT + "/reach/v1/verifyCode/loginIgnore/send", json=body, headers=headers).json()
        data = response.get("data") or {}
        if not data.get("verifyToken"):
            return self._new(method, "failed", message="短信发送失败")
        self._sms_sent(body["tel"])
        return self._new(method, "need_captcha", {"fields": ["lotNumber", "code"],
            "sendInterval": data.get("sendInterval"), "remainingSendTimes": data.get("remainingSendTimes")},
            private={"tel": body["tel"], "verifyToken": data["verifyToken"], "headers": dict(headers)})

    def login_submit(self, challenge_id: str, user_input: Mapping[str, Any]) -> LoginStatus:
        challenge = self._get(challenge_id)
        if challenge.status == "failed":
            return self._status(challenge)
        if challenge.method != "sms":
            self._todo("鱼泡扫码轮询接口")
        fields = self._require(user_input, "lotNumber", "code")
        state = self._private[challenge_id]
        body = {"tel": state["tel"], "code": fields["code"], "verifyToken": state["verifyToken"], "lotNumber": fields["lotNumber"]}
        result = self._request("POST", ROOT + "/account/v1/login/codeLoginWithSlider", json=body, headers=state["headers"]).json()
        token = (result.get("data") or {}).get("token")
        if not token:
            return self._change(challenge, "failed", message="登录未通过")
        # 登录响应 token 已见；直接按 importer 白名单构造统一凭证。
        return self._success(challenge, headers={**state["headers"], "token": token})

    def login_poll(self, challenge_id: str) -> LoginStatus:
        challenge = self._get(challenge_id)
        if challenge.method == "qrcode" and challenge.status == "pending":
            self._todo("鱼泡 qrCodeV2 后续轮询接口")
        return self._status(challenge)
