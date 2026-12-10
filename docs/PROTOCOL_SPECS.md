# ??????(??)

??: ??????/??/???/????/????, ??????, ???? Cookie/Token/????????????


## ????: 51job


### GET https://login.51job.com/login.php  -> HTTP 200
- query???: lang, url
- ????(???): Cookie, Upgrade-Insecure-Requests
- ?????: null
- ????: "non-json(len=18460)"
- ???? Set-Cookie: ?

### POST https://vapi.51job.com/open.php  -> HTTP 200
- query???: apiversion, clientid, module
- ????(???): Client-Time, Content-Type, From-Domain, IP, Property, UUID
- ?????: {"data": {"digestmod": "str(len=3)"}, "sign": "str(len=32)"}
- ????: {"status": "str(len=1)", "message": "str(len=2)", "resultbody": {"success": "str(len=1)", "gt": "str(len=32)", "challenge": "str(len=32)", "new_captcha": "str(len=1)"}}
- ???? Set-Cookie: ?

### POST https://login.51job.com/login.php  -> HTTP 302
- query???: lang, url, property, distinct_id
- ????(???): Content-Type, Cookie, Upgrade-Insecure-Requests
- ?????: {"lang": "str", "action": "str", "from_domain": "str", "property": "str", "distinct_id": "str", "selectednatonid": "str", "loginname_encrypt": "str", "phonecode": "str", "isread": "str"}
- ????: "null"
- ???? Set-Cookie: ?

### POST https://oauth.51job.com/ajax/get_token.php  -> HTTP 200
- query???: fromdomain
- ????(???): Cookie
- ?????: null
- ????: {"status": "str(len=1)", "message": "str(len=2)", "resultBody": {"accountId": "str(len=9)", "token": "str(len=40)", "uuid": "str(len=32)", "partner": "str(len=0)", "userType": "str(len=3)", "identityType": "str(len=3)", "mobilephone": "str(len=11)"}}
- ???? Set-Cookie: ?

### GET https://cupid.51job.com/open/user-setting/user-info  -> HTTP 200
- query???: api_key, timestamp
- ????(???): From-Domain, LANGUAGE, account-id, partner, property, sign, user-token, uuid
- ?????: null
- ????: {"status": "str(len=1)", "message": "str(len=2)", "resultbody": {"pureMobilePhone": "str(len=24)", "mosaicPureMobilePhone": "str(len=11)", "mosaicMobilePhone": "str(len=11)", "nation": {"code": "str(len=2)", "value": "str(len=2)"}, "mosaicEmail": "str(len=17)", "emailStatus": "str(len=1)"}}
- ???? Set-Cookie: ?

### GET https://cupid.51job.com/open/vip/info  -> HTTP 200
- query???: api_key, timestamp
- ????(???): From-Domain, LANGUAGE, account-id, partner, property, sign, user-token, uuid
- ?????: null
- ????: {"status": "str(len=1)", "message": "str(len=2)", "resultbody": {"isVip": "bool"}}
- ???? Set-Cookie: ?

## ????: 58\u540c\u57ce


### GET https://passport.58.com/sec/58/bootpage/sec-6  -> HTTP 200
- query???: entranceid, source, path
- ????(???): Cookie, Upgrade-Insecure-Requests
- ?????: null
- ????: "non-json(len=854)"
- ???? Set-Cookie: ?

### POST https://passport.58.com/sec/58/guide/pc/challengeinit  -> HTTP 200
- query???: ?
- ????(???): Content-Type, Cookie, Upgrade-Insecure-Requests
- ?????: {"type": "str", "psdk-d": "str", "psdk-v": "str", "callback": "str"}
- ????: "non-json(len=184)"
- ???? Set-Cookie: ?

### GET https://passport.58.com/  -> HTTP 302
- query???: ?
- ????(???): Cookie, Upgrade-Insecure-Requests
- ?????: null
- ????: "null"
- ???? Set-Cookie: ?

### GET https://passport.58.com/login  -> HTTP 200
- query???: ?
- ????(???): Cookie, Upgrade-Insecure-Requests
- ?????: null
- ????: "non-json(len=1487)"
- ???? Set-Cookie: ?

### GET https://passport.58.com//pcpage/config  -> HTTP 200
- query???: loginSource, psdk-d, psdk-v, v
- ????(???): Cookie, sw8, sw8-correlation
- ?????: null
- ????: {"code": "int", "data": {"abPage": "str(len=1)", "logoImg": "str(len=76)", "loginAccessStyle": "int", "action": "str(len=1)", "templateId": "int", "loginAdvertiseImg": "str(len=64)", "thirdLoginTypeList": ["int"], "loginTypeList": [{"default": "bool", "loginType": "int"}]}, "msg": "str(len=2)"}
- ???? Set-Cookie: ?

### GET https://passport.58.com/keepalive/clientid  -> HTTP 200
- query???: psdk-d, psdk-v, callback
- ????(???): Cookie, sw8, sw8-correlation
- ?????: null
- ????: {"clientId": "str(len=32)", "code": "int", "msg": "str(len=7)"}
- ???? Set-Cookie: ?

### GET https://passport.58.com/sec/58/fingerprint  -> HTTP 200
- query???: source, finger2, psdk-d, psdk-v, wayid, xxzl_staticvalue, xxzl_dynamicvalue, xxzl_namespace, callback
- ????(???): Cookie
- ?????: null
- ????: {"code": "int", "data": {"action": "str(len=1)"}, "msg": "str(len=2)"}
- ???? Set-Cookie: ?

### GET https://passport.58.com/58/login/init  -> HTTP 200
- query???: source, path, psdk-d, psdk-v, wayid, xxzl_staticvalue, xxzl_dynamicvalue, xxzl_namespace, callback
- ????(???): Cookie
- ?????: null
- ????: {"code": "int", "data": {"complainSwitch": "bool", "action": "str(len=1)", "rememberSwitch": "bool", "token": "str(len=32)"}, "msg": "str(len=2)"}
- ???? Set-Cookie: ?

### GET https://passport.58.com/58/rsa  -> HTTP 200
- query???: source, psdk-d, psdk-v, wayid, xxzl_staticvalue, xxzl_dynamicvalue, xxzl_namespace, callback
- ????(???): Cookie
- ?????: null
- ????: {"code": "int", "data": {"rsaExponent": "str(len=6)", "rsaModulus": "str(len=258)", "action": "str(len=1)"}, "msg": "str(len=2)"}
- ???? Set-Cookie: ?

### GET https://passport.58.com/keepalive/qrcode/imgurl  -> HTTP 200
- query???: clientId, listenerId, scene, source, psdk-d, psdk-v, callback
- ????(???): Cookie, sw8, sw8-correlation
- ?????: null
- ????: {"code": "int", "environmentType": "int", "expire": "int", "imgId": "int", "msg": "str(len=7)", "url": "str(len=168)"}
- ???? Set-Cookie: ?

### GET https://passport.58.com/keepalive/qrcode/img  -> HTTP 200
- query???: subject, scene, source, imgId, t
- ????(???): Cookie
- ?????: null
- ????: "null"
- ???? Set-Cookie: ?

### GET https://passport.58.com/58/mobile/init  -> HTTP 200
- query???: source, path, psdk-d, psdk-v, xxzlbbid, wayid, xxzl_staticvalue, xxzl_dynamicvalue, xxzl_namespace, callback
- ????(???): Cookie
- ?????: null
- ????: {"code": "int", "data": {"gatewayMobileSwitch": "bool", "complainSwitch": "bool", "codetype": "str(len=1)", "autologinSwitch": "bool", "totalTime": "int", "pptmobile": "str(len=0)", "action": "str(len=1)", "remainTime": "int", "source": "str(len=13)", "voicetype": "str(len=0)", "token": "str(len=32)"}, "msg": "str(len=2)"}
- ???? Set-Cookie: ?

### GET https://passport.58.com/58/mobile/getcode  -> HTTP 200
- query???: path, mobile, codetype, token, voicetype, source, psid, psdk-d, psdk-v, xxzlbbid, wayid, xxzl_staticvalue, xxzl_dynamicvalue, xxzl_namespace, callback
- ????(???): Cookie
- ?????: null
- ????: {"code": "int", "data": {"voice": "bool", "exist": "int", "requesthost": "str(len=15)", "times": "str(len=2)", "tokencode": "str(len=32)", "length": "int", "action": "str(len=1)", "label": "str(len=9)", "type": "int"}, "msg": "str(len=6)"}
- ???? Set-Cookie: ?

### GET https://passport.58.com/58/mobile/pc/login  -> HTTP 200
- query???: autoreg, mobile, mobilecode, source, path, domain, isremember, autologin, tokencode, token, finger2, fingerprint, isredirect, psid, isShowAgreement, fullScreenAbPage, psdk-d, psdk-v, xxzlbbid, wayid, xxzl_staticvalue, xxzl_dynamicvalue, xxzl_namespace, callback
- ????(???): Cookie
- ?????: null
- ????: {"code": "int", "data": {"requesthost": "str(len=15)", "action": "str(len=1)", "facetype": "str(len=1)"}, "msg": "str(len=2)"}
- ???? Set-Cookie: ?

### GET https://my.58.com/webpart/userbasicinfo  -> HTTP 200
- query???: r, vipcallback, callback, _
- ????(???): Cookie, X-Requested-With
- ?????: null
- ????: "non-json(len=3088)"
- ???? Set-Cookie: ?

### GET https://message.58.com/api/msgcount/  -> HTTP 200
- query???: userid, type, callback
- ????(???): Cookie
- ?????: null
- ????: {"userid": "int", "type": "int", "count": "int"}
- ???? Set-Cookie: ?

## ????: www.zhipin.com


### GET https://www.zhipin.com/wapi/zppassport/captcha/getTypeV2  -> HTTP 200
- query???: ?
- ????(???): Cookie, X-Requested-With, traceId
- ?????: null
- ????: {"code": "int", "message": "str(len=7)", "zpData": {"captchaType": "int", "captchaName": "str(len=4)", "wyCaptchaId": "str(len=32)", "wyCaptchaType": "str(len=1)", "startCaptcha": "null", "randKey": "str(len=32)"}}
- ???? Set-Cookie: ?

### POST https://www.zhipin.com/wapi/zppassport/send/smsCodeByWy  -> HTTP 200
- query???: ?
- ????(???): Content-Type, Cookie, traceId
- ?????: {"encryptedAccount": "str", "regionCode": "str", "pk": "str", "smsType": "str", "purpose": "str", "version": "str", "validate": "str"}
- ????: {"code": "int", "message": "str(len=7)", "zpData": {"token": "str(len=108)"}}
- ???? Set-Cookie: ?

### POST https://www.zhipin.com/wapi/zppassport/validate/getLoginSuggest  -> HTTP 200
- query???: ?
- ????(???): Content-Type, Cookie, traceId
- ?????: {"token": "str", "encryptedAccount": "str", "code": "str", "regionCode": "str"}
- ????: {"code": "int", "message": "str(len=6)", "zpData": {}}
- ???? Set-Cookie: ?

### POST https://www.zhipin.com/wapi/zppassport/login/phoneByWy  -> HTTP 200
- query???: ?
- ????(???): Content-Type, Cookie, traceId
- ?????: {"encryptedAccount": "str", "regionCode": "str", "pk": "str", "smsType": "str", "purpose": "str", "channel": "str", "appId": "str", "loginSource": "str", "phoneCode": "str", "validate": "str", "fp": "str", "environment": "str"}
- ????: {"code": "int", "message": "str(len=6)", "zpData": {}}
- ???? Set-Cookie: ?

### POST https://www.zhipin.com/wapi/zppassport/set/zpToken  -> HTTP 200
- query???: ?
- ????(???): Cookie, traceId
- ?????: null
- ????: {"code": "int", "message": "str(len=7)", "zpData": "bool"}
- ???? Set-Cookie: ?

### GET https://www.zhipin.com/wapi/zppassport/get/wt  -> HTTP 200
- query???: ?
- ????(???): Cookie, traceId, zp_token
- ?????: null
- ????: {"code": "int", "message": "str(len=7)", "zpData": {"wt2": "str(len=89)"}}
- ???? Set-Cookie: ?

### GET https://www.zhipin.com/wapi/zpitem/geek/vip/info  -> HTTP 200
- query???: ?
- ????(???): Cookie, X-Requested-With, traceId, zp_token
- ?????: null
- ????: {"code": "int", "message": "str(len=7)", "zpData": {"geekVipInfo": {"vipStatus": "int", "endDate": "null", "encryptPriceId": "str(len=20)", "vipTitle": "null", "jumpUrl": "null", "buttonText": "null", "vipDesc": "null", "buttonUrl": "null", "bzbTime": "null", "appStoreUrl": "null", "showVipType": "int", "tag": "null", "privilegeCount": "int", "renewVipType": "int", "encryptBagId": "null", "popWindowInfo": "null", "newPurchaseGray": "int"}}}
- ???? Set-Cookie: ?

### GET https://www.zhipin.com/web/passport/zp/security.html  -> HTTP 200
- query???: callbackUrl, appName, code, seed, ts, name, srcReferer
- ????(???): Cookie, Upgrade-Insecure-Requests
- ?????: null
- ????: "non-json(len=41402)"
- ???? Set-Cookie: ?

## ????: \u667a\u8054


### POST https://passport.zhaopin.com/common/getEncryptKey  -> HTTP 200
- query???: time, x-zp-page-request-id, x-zp-client-id
- ????(???): Content-Type, Cookie, x-zp-device-sn, x-zp-passport-appid, x-zp-passport-verifyType, x-zp-refer, x-zp-user-agent
- ?????: {"appId": "str(len=32)"}
- ????: {"code": "int", "message": "str(len=4)", "data": {"encryptKey": "str(len=392)", "encryptRequestId": "str(len=32)"}, "taskId": "str(len=32)", "time": "str(len=23)"}
- ???? Set-Cookie: ?

### GET https://passport.zhaopin.com/passportService/verify/init  -> HTTP 200
- query???: scene, countryCode, mobile, encryptMobile, encryptRequestId, sessionId, thirdVerifyId, verifyType, time, refer, redirectURL, appID, refer_base, source, x-zp-page-request-id, x-zp-client-id
- ????(???): Content-Type, Cookie, x-zp-device-sn, x-zp-passport-appid, x-zp-passport-verifyType, x-zp-refer, x-zp-user-agent
- ?????: null
- ????: {"code": "int", "message": "str(len=2)", "data": {"riskLevel": "int", "validateId": "str(len=32)", "needVerify": "bool", "sessionId": "str(len=36)", "geetestData": {"success": "bool", "challenge": "str(len=32)", "gt": "str(len=32)"}}, "taskId": "str(len=32)", "time": "str(len=23)"}
- ???? Set-Cookie: ?

### GET https://passport.zhaopin.com/v4/sms/init  -> HTTP 200
- query???: scene, countryCode, encryptMobile, encryptRequestId, validateId, validateData, sessionId, thirdVerifyId, verifyType, time, refer, redirectURL, appID, refer_base, source, x-zp-page-request-id, x-zp-client-id
- ????(???): Content-Type, Cookie, x-zp-device-sn, x-zp-passport-appid, x-zp-passport-safe-token, x-zp-passport-verifyType, x-zp-refer, x-zp-user-agent
- ?????: null
- ????: {"code": "int", "data": {"validateId": "str(len=32)", "isNewUser": "bool"}, "message": "str(len=4)", "taskId": "str(len=32)", "time": "str(len=23)"}
- ???? Set-Cookie: ?

### POST https://passport.zhaopin.com/v4/sms/loginAndRegister  -> HTTP 200
- query???: validateId, validateData, countryCode, encryptMobile, encryptRequestId, rememberMe, agreementConsented, sessionId, thirdVerifyId, verifyType, time, refer, redirectURL, appID, refer_base, source, x-zp-page-request-id, x-zp-client-id
- ????(???): Content-Type, Cookie, x-zp-device-sn, x-zp-passport-appid, x-zp-passport-safe-token, x-zp-passport-verifyType, x-zp-refer, x-zp-user-agent
- ?????: null
- ????: {"code": "int", "data": {"atExpire": "int", "rt": "str(len=32)", "at": "str(len=32)", "newUser": "bool", "rtExpire": "int", "userID": "int"}, "message": "str(len=4)", "taskId": "str(len=32)", "time": "str(len=23)"}
- ???? Set-Cookie: ?

### GET https://passport.zhaopin.com/v4/sms/countryCode  -> HTTP 200
- query???: callback
- ????(???): Cookie
- ?????: null
- ????: {"code": "int", "data": {"areaCodeArray": [{"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}], "areaCodeJson": {"44": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "45": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "46": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "47": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "48": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "49": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "353": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "358": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "90": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "91": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "92": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "93": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "94": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "51": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "95": {"code": "str", "simplifyCode": "str", "mobileRegular": "str", "title": "str"}, "52": {"code": "str", "simplifyCode": "str", "mobileRegular": "str"
- ???? Set-Cookie: ?

### GET https://fe-api.zhaopin.com/c/i/jobs/qrcode  -> HTTP 200
- query???: number, width, hyaline, platform, version, _v, x-zp-page-request-id, x-zp-client-id
- ????(???): Cookie, x-zp-business-system, x-zp-page-code, x-zp-platform
- ?????: null
- ????: {"code": "int", "apiCode": "int", "data": "str(len=81368)"}
- ???? Set-Cookie: ?

### GET https://fe-api.zhaopin.com/c/i/user/detail  -> HTTP 200
- query???: detail, _v, x-zp-page-request-id, x-zp-client-id
- ????(???): Cookie, x-zp-business-system, x-zp-page-code, x-zp-platform
- ?????: null
- ????: {"code": "int", "apiCode": "int", "data": {"FeedBackUnReadCount": "str(len=0)", "Id": "int", "Invitation": "str(len=0)", "Name": "str(len=5)", "PhotoUrl": "str(len=58)", "Resume": {"Id": "str(len=9)", "Intension": {"CurrentCareerStatus": "str", "DesiredCity": "str", "DesiredCityDistrict": "str", "DesiredEmploymentType": "str", "DesiredIndustry": "str", "DesiredJobType": "str", "DesiredJobTypeId": "str", "DesiredSalaryScope": "str", "IsComplete": "bool"}, "LangueId": "str(len=1)", "ResumeNumber": "str(len=102)", "VersionNumber": "str(len=1)"}, "ViewCount": "str(len=0)", "businessSystem": "int", "currentIdentity": "str(len=1)", "userType": "int", "userId": "int"}}
- ???? Set-Cookie: ?

### GET https://cgate.zhaopin.com/feedback/notify/countUnread  -> HTTP 200
- query???: withUnread, _v, x-zp-page-request-id, x-zp-client-id
- ????(???): Cookie, x-zp-business-system, x-zp-page-code, x-zp-platform
- ?????: null
- ????: {"statusDescription": "str(len=2)", "code": "int", "data": {"data": {"aiChatCount": "int", "cloudMsgCount": "int", "cloudMsgUnreadTime": "int", "communicationMsgCount": "int", "greetMsgCount": "int", "humanChatCount": "int", "interestedTabRedDot": "bool", "msgCount": "int", "noticeCount": "int", "showWeek": "bool", "totalCount": "int", "unReadCampusUserToUserCount": "int", "unReadComplaintCount": "int", "unReadFoldMessage": "int", "unReadTabMsgCount": "int", "whoSawMe": "int"}}, "time": "str(len=19)", "message": "str(len=2)", "taskId": "str(len=32)", "statusCode": "int"}
- ???? Set-Cookie: ?

## ????: \u9c7c\u6ce1


### POST https://yupao-prod.yupaowang.com/account/v1/login/config/loginPopup  -> HTTP 200
- query???: ?
- ????(???): Content-Type, business, deviceId, hybird, nonce, os, osversion, packagename, packageversion, reqsource, request-source, runtime, runtimeversion, sign, signVersion, timestamp, token
- ?????: {}
- ????: {"code": "int", "message": "str(len=4)", "askId": "str(len=32)", "data": {"defaultTab": "str(len=6)"}, "error": "bool"}
- ???? Set-Cookie: ?

### POST https://yupao-prod.yupaowang.com/account/v1/login/app/qrCodeV2  -> HTTP 200
- query???: ?
- ????(???): Content-Type, business, deviceId, hybird, nonce, os, osversion, packagename, packageversion, reqsource, request-source, runtime, runtimeversion, sign, signVersion, timestamp, token
- ?????: {}
- ????: {"code": "int", "message": "str(len=4)", "askId": "str(len=32)", "data": {"qrCodeImg": "str(len=634)", "qrCode": "str(len=38)"}, "error": "bool"}
- ???? Set-Cookie: ?

### POST https://yupao-prod.yupaowang.com/account/v1/login/mini/sunCodeV2  -> HTTP 200
- query???: ?
- ????(???): Content-Type, business, deviceId, hybird, nonce, os, osversion, packagename, packageversion, reqsource, request-source, runtime, runtimeversion, sign, signVersion, timestamp, token
- ?????: {"adChannel": "str(len=16)", "landUrl": "str(len=26)", "ext": "null"}
- ????: {"code": "int", "message": "str(len=4)", "askId": "str(len=32)", "data": {"sunCodeImg": "str(len=129331)", "sunCode": "str(len=6)", "expireTime": "int"}, "error": "bool"}
- ???? Set-Cookie: ?

### POST https://yupao-prod.yupaowang.com/account/v1/login/miniSunCodeLogin  -> HTTP 200
- query???: ?
- ????(???): Content-Type, business, deviceId, hybird, nonce, os, osversion, packagename, packageversion, reqsource, request-source, runtime, runtimeversion, sign, signVersion, timestamp, token
- ?????: {"sunCode": "str(len=6)"}
- ????: {"code": "int", "message": "str(len=8)", "askId": "str(len=32)", "data": "null", "error": "bool"}
- ???? Set-Cookie: ?

### GET https://gcaptcha4.geetest.com/load  -> HTTP 200
- query???: callback, captcha_id, challenge, client_type, lang
- ????(???): ?
- ?????: null
- ????: {"status": "str(len=7)", "data": {"lot_number": "str(len=32)", "captcha_type": "str(len=5)", "slice": "str(len=120)", "bg": "str(len=117)", "ypos": "int", "arrow": "str(len=7)", "js": "str(len=16)", "css": "str(len=18)", "static_path": "str(len=25)", "gct_path": "str(len=48)", "show_voice": "bool", "feedback": "str(len=0)", "logo": "bool", "pt": "str(len=1)", "lt": "str(len=1)", "captcha_mode": "str(len=8)", "guard": "bool", "check_device": "bool", "language": "str(len=5)", "lang_reverse": "bool", "custom_theme": {"_style": "str(len=12)", "_color": "str(len=19)", "_gradient": "str(len=73)", "_hover": "str(len=73)", "_brightness": "str(len=6)", "_radius": "str(len=3)"}, "pow_detail": {"version": "str(len=1)", "bits": "int", "datetime": "str(len=32)", "hashfunc": "str(len=3)"}, "payload": "str(len=1068)", "process_token": "str(len=64)", "payload_protocol": "int"}}
- ???? Set-Cookie: ?

### GET https://gcaptcha4.geetest.com/verify  -> HTTP 200
- query???: callback, captcha_id, client_type, lot_number, payload, process_token, payload_protocol, pt, w, td
- ????(???): Cookie
- ?????: null
- ????: {"status": "str(len=7)", "data": {"lot_number": "str(len=32)", "result": "str(len=7)", "fail_count": "int", "seccode": {"captcha_id": "str(len=32)", "lot_number": "str(len=32)", "pass_token": "str(len=64)", "gen_time": "str(len=10)", "captcha_output": "str(len=556)"}, "score": "str(len=1)", "payload": "str(len=1132)", "process_token": "str(len=64)", "payload_protocol": "int"}}
- ???? Set-Cookie: ?

### POST https://yupao-prod.yupaowang.com/reach/v1/verifyCode/loginIgnore/send  -> HTTP 200
- query???: ?
- ????(???): Content-Type, business, deviceId, hybird, nonce, os, osversion, packagename, packageversion, reqsource, request-source, runtime, runtimeversion, sign, signVersion, timestamp, token
- ?????: {"tel": "str(len=11)", "biz": "str(len=5)"}
- ????: {"code": "int", "message": "str(len=4)", "askId": "str(len=32)", "data": {"remainingSendTimes": "int", "sendInterval": "int", "verifyToken": "str(len=108)"}, "error": "bool"}
- ???? Set-Cookie: ?

### POST https://yupao-prod.yupaowang.com/account/v1/login/codeLoginWithSlider  -> HTTP 200
- query???: ?
- ????(???): Content-Type, business, deviceId, hybird, nonce, os, osversion, packagename, packageversion, reqsource, request-source, runtime, runtimeversion, sign, signVersion, timestamp, token
- ?????: {"tel": "str(len=11)", "code": "str(len=4)", "verifyToken": "str(len=108)", "lotNumber": "str(len=32)"}
- ????: {"code": "int", "message": "str(len=4)", "askId": "str(len=32)", "data": {"token": "str(len=540)", "ticket": "null", "dialogIdentify": "null", "template": "null"}, "error": "bool"}
- ???? Set-Cookie: ?

### POST https://yupao-prod.yupaowang.com/account/v1/userBase/getLoginUserInfo  -> HTTP 200
- query???: ?
- ????(???): Content-Type, business, deviceId, hybird, nonce, os, osversion, packagename, packageversion, reqsource, request-source, runtime, runtimeversion, sign, signVersion, timestamp, token, userrole
- ?????: {"token": "str(len=540)"}
- ????: {"code": "int", "message": "str(len=4)", "askId": "str(len=32)", "data": {"userId": "int", "tenantKey": "str(len=4)", "userName": "str(len=2)", "headPortrait": "str(len=89)", "status": "int", "tel": "str(len=11)", "nameAuditStatus": "int", "headPortraitAuditStatus": "int", "role": {"firstRole": "int", "nowRole": "int"}, "newMember": "bool", "uuid": "str(len=0)", "curCityId": "int", "entangledUserInfo": "null"}, "error": "bool"}
- ???? Set-Cookie: ?

### POST https://yupao-prod.yupaowang.com/account/v1/identity/query  -> HTTP 200
- query???: ?
- ????(???): Content-Type, business, deviceId, hybird, nonce, os, osversion, packagename, packageversion, reqsource, request-source, runtime, runtimeversion, sign, signVersion, timestamp, token, userrole
- ?????: {"token": "str(len=540)"}
- ????: {"code": "int", "message": "str(len=4)", "askId": "str(len=32)", "data": {"identity": "int"}, "error": "bool"}
- ???? Set-Cookie: ?

### POST https://yupao-prod.yupaowang.com/account/v2/userBase/userCenter  -> HTTP 200
- query???: ?
- ????(???): Content-Type, business, deviceId, hybird, nonce, os, osversion, packagename, packageversion, reqsource, request-source, runtime, runtimeversion, sign, signVersion, timestamp, token, userrole
- ?????: {"token": "str(len=540)"}
- ????: {"code": "int", "message": "str(len=4)", "askId": "str(len=32)", "data": {"userBaseObj": {"userId": "int", "tenantKey": "str(len=4)", "status": "int", "userTelObj": {"maskTel": "str", "showTel": "str"}, "userHeadPortraitObj": {"headPortrait": "str", "headPortraitAuditStatus": "int"}, "usernameObj": {"username": "str", "nameAuditStatus": "int", "defaultName": "bool"}, "userDateObj": {"registerDate": "str", "registerTime": "int", "protectionTime": "int"}, "wechatNumber": "str(len=0)", "email": "str(len=0)", "emailSwitchStatus": "bool", "showEmail": "str(len=0)"}, "userRealNameObj": {"realNameStatus": "int", "faceStatus": "int", "nation": "str(len=0)", "nationId": "int", "failReason": "null", "twoElementStatusV2": "int"}, "userEnterpriseObj": {"enterpriseStatus": "int", "companyName": "null", "enterpriseType": "null", "failReason": "null"}, "userIntegralObj": {"integral": "int", "temporaryIntegral": "int"}, "userBizAggObj": {"contactCount": "int", "viewCount": "int", "collectCount": "int", "followNum": "int", "waitingInterviewCount": "int"}, "entangledUserInfo": "null", "userHTBizAggResp": {"deliverCount": "int", "browseCount": "int", "collectCount": "int"}, "userEnterpriseWechatObj": {"list": "null", "inWhitelist": "bool", "inBlacklist": "bool", "enterpriseRealNameStatus": "int"}}, "error": "bool"}
- ???? Set-Cookie: ?

### POST https://yupao-prod.yupaowang.com/account/v1/login/sso  -> HTTP 200
- query???: ?
- ????(???): Content-Type, business, deviceId, hybird, nonce, os, osversion, packagename, packageversion, reqsource, request-source, runtime, runtimeversion, sign, signVersion, timestamp, token, uid, userrole
- ?????: {}
- ????: {"code": "int", "message": "str(len=4)", "askId": "str(len=32)", "data": [{"url": "str(len=102)"}], "error": "bool"}
- ???? Set-Cookie: ?

### POST https://passport-prod.yupao.com/account/v1/login/setCookie  -> HTTP 200
- query???: ticket
- ????(???): Content-Type, Cookie, business, deviceId, hybird, nonce, os, osversion, packagename, packageversion, reqsource, request-source, runtime, runtimeversion, sign, signVersion, timestamp, token, uid, userrole
- ?????: {"ticket": "str(len=36)"}
- ????: {"code": "int", "message": "null", "askId": "str(len=32)", "data": "null", "error": "bool"}
- ???? Set-Cookie: ?
