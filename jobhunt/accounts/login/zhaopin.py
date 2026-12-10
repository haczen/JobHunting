"""智联：密钥/验证/短信接口；加密算法和验证码传递细节待补抓。"""
from __future__ import annotations

from typing import Any, Mapping

from ..models import LoginChallenge, LoginMethod, LoginStatus
from .base import LoginFlow

ROOT = "https://passport.zhaopin.com"


class ZhaopinLoginFlow(LoginFlow):
    platform = "zhaopin"

    def login_methods(self) -> list[LoginMethod]:
        return [LoginMethod(kind="sms", label="短信验证码", fields=["mobile", "appId", "verify_params", "sms_params", "login_params"], requires_captcha=True, implemented=False, note="短信登录提交字段需补抓"),
                LoginMethod(kind="password", label="账号密码", implemented=False, note="仅见公钥，提交接口需补抓"),
                LoginMethod(kind="qrcode", label="App 扫码", implemented=False), LoginMethod(kind="import", label="导入登录态")]

    def login_start(self, method: str, params: Mapping[str, Any]) -> LoginChallenge:
        if method != "sms":
            raise NotImplementedError("该方式需补抓")
        phone = self._require(params, "mobile", "appId")["mobile"]
        self._sms_allowed(phone)
        key = self._request("POST", ROOT + "/common/getEncryptKey", json={"appId": params["appId"]}).json().get("data") or {}
        if not key.get("encryptRequestId"):
            return self._new(method, "failed", message="加密密钥获取失败")
        if not params.get("encryptMobile"):
            # TODO: encryptKey 加密手机号码的算法未记录，不猜测。
            self._todo("智联 encryptMobile 加密算法")
        query = dict(self._require(params, "verify_params")["verify_params"])
        query.update(mobile=phone, encryptMobile=params["encryptMobile"], encryptRequestId=key["encryptRequestId"])
        self._require(query, "scene", "countryCode", "verifyType", "appID")
        verify = self._request("GET", ROOT + "/passportService/verify/init", params=query).json()
        data = verify.get("data") or {}
        if not data.get("validateId"):
            return self._new(method, "failed", message="验证初始化失败")
        state = {"params": dict(params), "verify": data, "request_id": key["encryptRequestId"], "phone": phone}
        if data.get("needVerify"):
            return self._new(method, "need_captcha", {"geetestData": data.get("geetestData", {}),
                "validateId": data["validateId"], "fields": ["validateData"]}, private=state)
        return self._send_sms(state)

    def _send_sms(self, state: dict[str, Any], validate_data: Any = None) -> LoginChallenge:
        params = state["params"]
        query = dict(self._require(params, "sms_params")["sms_params"])
        query.update(encryptMobile=params["encryptMobile"], encryptRequestId=state["request_id"],
                     validateId=state["verify"]["validateId"], sessionId=state["verify"].get("sessionId", ""))
        if validate_data is not None:
            query["validateData"] = validate_data
        self._require(query, "scene", "countryCode", "verifyType", "appID")
        result = self._request("GET", ROOT + "/v4/sms/init", params=query).json()
        validate_id = (result.get("data") or {}).get("validateId")
        if not validate_id:
            return self._new("sms", "failed", message="短信发送失败")
        self._sms_sent(state["phone"])
        state.update(validate_id=validate_id, validate_data=validate_data)
        return self._new("sms", "need_input", {"fields": ["code"]}, private=state)

    def login_submit(self, challenge_id: str, user_input: Mapping[str, Any]) -> LoginStatus:
        challenge = self._get(challenge_id)
        if challenge.status == "failed":
            return self._status(challenge)
        state = self._private[challenge_id]
        if challenge.status == "need_captcha":
            data = self._require(user_input, "validateData")["validateData"]
            self._sms_allowed(state["phone"])
            next_challenge = self._send_sms(state, data)
            # 保持原 challenge_id，避免控制台切换挑战。
            self.challenges.pop(next_challenge.challenge_id)
            self._private.pop(next_challenge.challenge_id)
            if next_challenge.status == "failed":
                return self._change(challenge, "failed", message=next_challenge.message)
            return self._change(challenge, "need_input", {"fields": ["code"]})
        self._require(user_input, "code")
        # 规格里 loginAndRegister 请求体为 null，短信验证码的传递位置未见。
        self._todo("智联 loginAndRegister 短信验证码传递位置")
