"""Replay captured heartbeat requests locally to check if sessions are still alive.
Prints only status / business code / response key names. Never prints header or cookie values.
"""
import json
import os
import re
import sys

import httpx

D = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'protocols')
SKIP = {'host', 'content-length', 'accept-encoding', 'connection', 'transfer-encoding', ':authority', ':method', ':path', ':scheme'}
TARGETS = {
    '51job': ['/open/user-setting/user-info', '/open/vip/info'],
    '58': ['/webpart/userbasicinfo', '/api/msgcount/'],
    'www.zhipin': ['/wapi/zpuser/wap/getUserInfo.json', '/wapi/zpitem/geek/vip/info'],
    '\u667a\u8054': ['/c/i/user/detail', '/feedback/notify/countUnread'],
    '\u9c7c\u6ce1': ['/account/v2/userBase/userCenter', '/account/v1/userBase/getLoginUserInfo'],
}


def hdrs(h):
    if isinstance(h, dict):
        return h
    if isinstance(h, str):
        try:
            v = json.loads(h)
            if isinstance(v, dict):
                return v
        except Exception:
            pass
    return {}


def shape(v, dep=0):
    if dep >= 2:
        return type(v).__name__
    if isinstance(v, dict):
        return {k: shape(x, dep + 1) for k, x in list(v.items())[:12]}
    if isinstance(v, list):
        return [shape(v[0], dep + 1)] if v else []
    return type(v).__name__


for fn in sorted(os.listdir(D)):
    plat = fn.split('-2026')[0]
    key = next((k for k in TARGETS if plat == k or plat.startswith(k)), None)
    if key is None:
        continue
    data = json.load(open(os.path.join(D, fn), encoding='utf-8'))
    print('==', ascii(plat))
    for path in TARGETS[key]:
        cand = [x for x in data if x['method'] != 'OPTIONS' and x['url'].split('?')[0].endswith(path) and x['status_code'] == 200]
        if not cand:
            print('  ', path, 'no captured request')
            continue
        x = cand[-1]
        h = {k: v for k, v in hdrs(x['request_headers']).items() if k.lower() not in SKIP}
        body = x['request_body']
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
        try:
            with httpx.Client(timeout=20, follow_redirects=False) as c:
                r = c.request(x['method'], x['url'], headers=h, content=(body.encode('utf-8') if isinstance(body, str) and body else None))
            try:
                j = r.json()
                code = j.get('code', j.get('status')) if isinstance(j, dict) else None
                msg = str(j.get('message', ''))[:30] if isinstance(j, dict) else ''
                print('  ', x['method'], path, '->', r.status_code, 'code=', ascii(code), 'msg=', ascii(msg), 'shape=', ascii(json.dumps(shape(j)))[:300])
            except Exception:
                print('  ', x['method'], path, '->', r.status_code, 'non-json len', len(r.text), 'set-cookie' if r.headers.get('set-cookie') else '')
        except Exception as e:
            print('  ', path, 'ERR', type(e).__name__, str(e)[:80])
