"""登录协议离线测试：全部请求使用 httpx.MockTransport。"""
import httpx
import pytest

from jobhunt.accounts.login import get_login_flow, supported_methods


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_methods_and_job51_no_guess():
    for platform in ("wuba58", "zhipin", "zhaopin", "yupao", "job51"):
        methods = supported_methods(platform)
        assert {m.kind for m in methods} >= {"sms", "qrcode", "import"}
        assert all("需补抓" in m.display() for m in methods if not m.implemented)
    flow = get_login_flow("job51", client=client(lambda r: pytest.fail("不应发送请求")))
    challenge = flow.login_start("sms", {"mobile": "SECRET_PHONE"})
    assert challenge.status == "need_input" and "login.php" in challenge.message
    with pytest.raises(NotImplementedError, match="需补抓"):
        flow.login_submit(challenge.challenge_id, {"code": "SECRET_CODE"})


def test_wuba_qr_and_sms_cooldown():
    urls = []
    def handler(req):
        urls.append(req.url.path)
        if req.url.path.endswith("imgurl"):
            return httpx.Response(200, json={"imgId": 7, "url": "https://example.test/qr", "expire": 60})
        if req.url.path.endswith("/init"):
            return httpx.Response(200, json={"data": {"token": "init-token"}})
        if req.url.path.endswith("getcode"):
            assert req.url.params["mobile"] == "SECRET_PHONE"
            return httpx.Response(200, json={"data": {"tokencode": "sms-token"}})
        return httpx.Response(200, content=b"image")
    flow = get_login_flow("wuba58", client=client(handler), clock=lambda: 1000)
    qr = flow.login_start("qrcode", {"clientId": "c", "listenerId": "l", "scene": "s", "source": "src", "psdk-d": "d", "psdk-v": "v", "img_params": {"subject": "subject", "scene": "s", "source": "src"}})
    assert qr.status == "pending" and qr.payload["image"] == b"image"
    with pytest.raises(NotImplementedError, match="轮询"):
        flow.login_poll(qr.challenge_id)
    sms = flow.login_start("sms", {"mobile": "SECRET_PHONE", "init_params": {"source": "src"},
        "send_params": {"path": "p", "codetype": "c", "source": "s", "psid": "p", "psdk-d": "d", "psdk-v": "v"}})
    assert sms.status == "need_input"
    assert "SECRET_PHONE" not in repr(sms)
    with pytest.raises(ValueError, match="冷却") as exc:
        flow.login_start("sms", {"mobile": "SECRET_PHONE"})
    assert "SECRET_PHONE" not in str(exc.value)
    with pytest.raises(NotImplementedError):
        flow.login_submit(sms.challenge_id, {"mobilecode": "SECRET_CODE"})
    assert urls == ["/keepalive/qrcode/imgurl", "/keepalive/qrcode/img", "/58/mobile/init", "/58/mobile/getcode"]


def test_zhipin_captcha_sms_and_credentials():
    paths = []
    def handler(req):
        paths.append(req.url.path)
        if req.url.path.endswith("getTypeV2"):
            return httpx.Response(200, json={"zpData": {"captchaType": 2, "wyCaptchaId": "cid"}})
        if req.url.path.endswith("smsCodeByWy"):
            assert "SECRET_VALIDATE" in req.content.decode()
            return httpx.Response(200, json={"zpData": {"token": "t"}})
        if req.url.path.endswith("phoneByWy"):
            assert "SECRET_CODE" in req.content.decode()
            return httpx.Response(200, json={"code": 0, "zpData": {}})
        if req.url.path.endswith("/get/wt"):
            return httpx.Response(200, json={"zpData": {"wt2": "secret-wt2"}})
        return httpx.Response(200, json={"code": 0})
    flow = get_login_flow("zhipin", client=client(handler), clock=lambda: 1000)
    start = flow.login_start("sms", {"encryptedAccount": "ENCRYPTED", "regionCode": "+86",
        "send_fields": {"pk": "p", "smsType": "s", "purpose": "p", "version": "v"},
        "login_fields": {"pk": "p", "smsType": "s", "purpose": "p", "channel": "c", "appId": "a", "loginSource": "l", "fp": "f", "environment": "e"}})
    assert start.status == "need_captcha" and start.payload["wyCaptchaId"] == "cid"
    pending = flow.login_submit(start.challenge_id, {"validate": "SECRET_VALIDATE"})
    assert pending.status == "need_input" and "SECRET_VALIDATE" not in repr(pending)
    done = flow.login_submit(start.challenge_id, {"phoneCode": "SECRET_CODE"})
    assert done.ok and done.data["credential"]["cookies"]["wt2"] == "secret-wt2"
    assert len(paths) == 5


def test_zhaopin_geetest_handoff_and_missing_code_mapping():
    paths = []
    def handler(req):
        paths.append(req.url.path)
        if req.url.path.endswith("getEncryptKey"):
            return httpx.Response(200, json={"data": {"encryptKey": "public", "encryptRequestId": "rid"}})
        if req.url.path.endswith("verify/init"):
            assert req.url.params["encryptRequestId"] == "rid"
            return httpx.Response(200, json={"data": {"validateId": "vid", "sessionId": "sid", "needVerify": True, "geetestData": {"gt": "g"}}})
        assert req.url.path.endswith("sms/init")
        assert req.url.params["validateData"] == "USER_SOLVED"
        return httpx.Response(200, json={"data": {"validateId": "sms-id"}})
    flow = get_login_flow("zhaopin", client=client(handler), clock=lambda: 1000)
    params = {"mobile": "SECRET_PHONE", "appId": "app", "encryptMobile": "encrypted",
              "verify_params": {"scene": "login", "countryCode": "86", "verifyType": "v", "appID": "app"},
              "sms_params": {"scene": "login", "countryCode": "86", "verifyType": "v", "appID": "app"}}
    start = flow.login_start("sms", params)
    assert start.status == "need_captcha" and start.payload["geetestData"] == {"gt": "g"}
    assert flow.login_submit(start.challenge_id, {"validateData": "USER_SOLVED"}).status == "need_input"
    with pytest.raises(NotImplementedError, match="验证码传递位置"):
        flow.login_submit(start.challenge_id, {"code": "SECRET_CODE"})
    assert len(paths) == 3


def test_yupao_sms_qr_and_token():
    paths = []
    def handler(req):
        paths.append(req.url.path)
        if req.url.path.endswith("qrCodeV2"):
            return httpx.Response(200, json={"data": {"qrCode": "qr", "qrCodeImg": "img"}})
        if req.url.path.endswith("/send"):
            return httpx.Response(200, json={"data": {"verifyToken": "verify", "sendInterval": 60}})
        assert req.url.path.endswith("codeLoginWithSlider")
        assert b"SECRET_CODE" in req.content
        return httpx.Response(200, json={"data": {"token": "SECRET_TOKEN"}})
    flow = get_login_flow("yupao", client=client(handler), clock=lambda: 1000)
    headers = {"sign": "signed", "nonce": "nonce", "timestamp": "1000", "deviceId": "device"}
    qr = flow.login_start("qrcode", {"headers": headers})
    assert qr.payload["qrCode"] == "qr"
    with pytest.raises(NotImplementedError, match="轮询"):
        flow.login_poll(qr.challenge_id)
    sms = flow.login_start("sms", {"headers": headers, "tel": "SECRET_PHONE", "biz": "login"})
    assert sms.status == "need_captcha" and "SECRET_PHONE" not in repr(sms)
    done = flow.login_submit(sms.challenge_id, {"lotNumber": "USER_SOLVED", "code": "SECRET_CODE"})
    assert done.ok and done.data["credential"]["headers"]["token"] == "SECRET_TOKEN"
    assert len(paths) == 3


def test_expiry_and_daily_limit_no_network():
    now = [1000.0]
    flow = get_login_flow("job51", client=client(lambda r: pytest.fail("network")), clock=lambda: now[0], ttl=10)
    ch = flow.login_start("sms", {})
    now[0] += 10
    assert flow.login_poll(ch.challenge_id).status == "failed"
    flow = get_login_flow("wuba58", client=client(lambda r: pytest.fail("network")), clock=lambda: now[0], sms_cooldown=0, sms_daily_limit=1)
    flow._sms_sent("SECRET_PHONE")
    with pytest.raises(ValueError, match="上限") as exc:
        flow.login_start("sms", {"mobile": "SECRET_PHONE"})
    assert "SECRET_PHONE" not in str(exc.value)
