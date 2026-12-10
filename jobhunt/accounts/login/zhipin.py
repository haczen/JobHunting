"""Boss 直聘：网易易盾挑战由用户本人完成，未记录加密账号生成算法。"""
from __future__ import annotations

from typing import Any, Mapping

from ..models import LoginChallenge, LoginMethod, LoginStatus
from .base import LoginFlow

ROOT = "https://www.zhipin.com/wapi/zppassport"


class ZhipinLoginFlow(LoginFlow):
    platform = "zhipin"

    def login_methods(self) -> list[LoginMethod]:
        return [LoginMethod(kind="sms", label="短信验证码", fields=["encryptedAccount", "regionCode", "send_fields", "login_fields"], requires_captcha=True, implemented=False, note="动态加密账号和设备参数尚待自动生成；请用上方平台登录页"),
                LoginMethod(kind="qrcode", label="App 扫码", implemented=False), LoginMethod(kind="password", label="账号密码", implemented=False),
                LoginMethod(kind="import", label="导入登录态")]

    def login_start(self, method: str, params: Mapping[str, Any]) -> LoginChallenge:
        if method != "sms":
            raise NotImplementedError("该方式需补抓")
        self._require(params, "encryptedAccount", "regionCode")
        phone = str(params.get("mobile", params["encryptedAccount"]))
        self._sms_allowed(phone)
        result = self._request("GET", ROOT + "/captcha/getTypeV2").json()
        captcha = result.get("zpData") or {}
        return self._new("sms", "need_captcha", {"captchaType": captcha.get("captchaType"),
            "captchaName": captcha.get("captchaName"), "wyCaptchaId": captcha.get("wyCaptchaId"),
            "wyCaptchaType": captcha.get("wyCaptchaType"), "randKey": captcha.get("randKey"),
            "fields": ["validate"]}, private={"params": dict(params), "phone": phone, "phase": "captcha"})

    def login_submit(self, challenge_id: str, user_input: Mapping[str, Any]) -> LoginStatus:
        challenge = self._get(challenge_id)
        if challenge.status == "failed":
            return self._status(challenge)
        state = self._private[challenge_id]
        params = state["params"]
        if state["phase"] == "captcha":
            validate = self._require(user_input, "validate")["validate"]
            self._sms_allowed(state["phone"])
            # pk/smsType/purpose/version 的值以及加密算法未记录，只接受调用方提供的值。
            fields = self._require(params, "send_fields")["send_fields"]
            body = self._require(fields, "pk", "smsType", "purpose", "version")
            body.update(encryptedAccount=params["encryptedAccount"], regionCode=params["regionCode"], validate=validate)
            result = self._request("POST", ROOT + "/send/smsCodeByWy", data=body).json()
            token = (result.get("zpData") or {}).get("token")
            if not token:
                return self._change(challenge, "failed", message="短信发送失败")
            self._sms_sent(state["phone"])
            state.update(phase="code", validate=validate, token=token)
            return self._change(challenge, "need_input", {"fields": ["phoneCode"]})
        code = self._require(user_input, "phoneCode")["phoneCode"]
        fields = self._require(params, "login_fields")["login_fields"]
        body = self._require(fields, "pk", "smsType", "purpose", "channel", "appId", "loginSource", "fp", "environment")
        body.update(encryptedAccount=params["encryptedAccount"], regionCode=params["regionCode"], phoneCode=code, validate=state["validate"])
        result = self._request("POST", ROOT + "/login/phoneByWy", data=body).json()
        if result.get("code") not in (0, "0"):
            return self._change(challenge, "failed", message="短信登录未通过")
        self._request("POST", ROOT + "/set/zpToken")
        wt = self._request("GET", ROOT + "/get/wt").json()
        wt2 = (wt.get("zpData") or {}).get("wt2")
        if not wt2:
            return self._change(challenge, "failed", message="登录凭证获取失败")
        self.client.cookies.set("wt2", wt2)
        return self._success(challenge)
