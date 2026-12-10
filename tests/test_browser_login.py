import pytest

from jobhunt.accounts.browser_login import BrowserLoginError, BrowserLoginManager, _URLS, _local_endpoint, _browser_ws


class FakeCDP:
    instances = []

    def __init__(self, endpoint):
        self.calls = []
        self.events = []
        self.closed = False
        self.fail = None
        self.index = len(self.instances)
        self.instances.append(self)

    def call(self, method, params=None, session_id=None):
        self.calls.append((method, params, session_id))
        if method == self.fail:
            raise RuntimeError('private password https://secret.example')
        if method == 'Target.createBrowserContext':
            return {'browserContextId': f'context-{self.index}'}
        if method == 'Target.createTarget':
            return {'targetId': f'target-{self.index}'}
        if method == 'Target.attachToTarget':
            return {'sessionId': f'session-{self.index}'}
        if method == 'Page.captureScreenshot':
            return {'data': 'cG5n'}
        if method == 'Storage.getCookies':
            return {'cookies': [{'domain': '.yupaowang.com', 'name': 'TOKEN', 'value': 'abc'},
                                {'domain': 'evil.com', 'name': 'TOKEN', 'value': 'bad'}]}
        if method == 'Network.getCookies':
            return {'cookies': [{'domain': '.yupaowang.com', 'name': 'TOKEN', 'value': 'fallback'}]}
        if method == 'Runtime.evaluate':
            return {'result': {'value': {'origin': 'https://www.yupaowang.com', 'ua': 'test-ua',
                                         'values': {'TOKEN': 'local-token', 'password': 'bad'}}}}
        return {}

    def close(self):
        self.closed = True


@pytest.fixture
def manager():
    FakeCDP.instances.clear()
    return BrowserLoginManager(cdp_factory=FakeCDP)


def test_isolation_and_fixed_navigation(manager):
    for platform in _URLS:
        manager.start(platform)
        fake = FakeCDP.instances[-1]
        assert ('Target.createTarget', {'url': 'about:blank', 'browserContextId': f'context-{fake.index}'}, None) in fake.calls
        assert ('Page.navigate', {'url': _URLS[platform]}, f'session-{fake.index}') in fake.calls
        assert ('Target.attachToTarget', {'targetId': f'target-{fake.index}', 'flatten': True}, None) in fake.calls
    assert len(FakeCDP.instances) == 5


def test_network_before_navigation(manager):
    manager.start('job51')
    methods = [entry[0] for entry in FakeCDP.instances[0].calls]
    assert methods.index('Network.enable') < methods.index('Page.navigate')
    assert methods.index('Emulation.setDeviceMetricsOverride') < methods.index('Page.navigate')


def test_screenshot(manager):
    sid = manager.start('yupao')['session_id']
    assert manager.snapshot(sid) == {'session_id': sid, 'status': 'pending',
                                      'image': 'data:image/png;base64,cG5n', 'width': 1280, 'height': 900}


def test_click_scroll_and_key(manager):
    sid = manager.start('yupao')['session_id']
    assert manager.interact(sid, {'click': {'x': 0, 'y': 900}}) == {'ok': True}
    assert manager.interact(sid, {'scroll': {'x': 2, 'y': 3, 'deltaY': -20}}) == {'ok': True}
    assert manager.interact(sid, {'key': {'key': 'Enter'}}) == {'ok': True}


def test_drag_and_coordinates(manager):
    sid = manager.start('yupao')['session_id']
    assert manager.interact(sid, {'drag': {'x1': 10, 'y1': 30, 'x2': 220, 'y2': 35}}) == {'ok': True}
    events = [p for m, p, _ in FakeCDP.instances[0].calls if m == 'Input.dispatchMouseEvent']
    assert events[1]['type'] == 'mousePressed'
    assert events[-1]['type'] == 'mouseReleased'
    assert len([event for event in events if event['type'] == 'mouseMoved']) == 11
    with pytest.raises(ValueError):
        manager.interact(sid, {'drag': {'x1': 10, 'y1': 30, 'x2': 1281, 'y2': 0}})


def test_text_fallback_escape_and_exception(manager):
    sid = manager.start('yupao')['session_id']
    fake = FakeCDP.instances[0]
    fake.fail = 'Input.insertText'
    assert manager.interact(sid, {'text': {'text': '";alert(1)//'}}) == {'ok': True}
    expression = [p['expression'] for m, p, _ in fake.calls if m == 'Runtime.evaluate'][-1]
    assert '\\";alert(1)//' in expression
    original = fake.call
    def exception_call(method, params=None, session_id=None):
        if method == 'Runtime.evaluate':
            return {'exceptionDetails': {'text': 'secret'}}
        return original(method, params, session_id)
    fake.call = exception_call
    with pytest.raises(BrowserLoginError) as exc:
        manager.interact(sid, {'text': {'text': 'hello'}})
    assert 'secret' not in str(exc.value)


def test_input_rejection(manager):
    sid = manager.start('yupao')['session_id']
    for action in ({'click': {'x': -1, 'y': 2}}, {'key': {'key': 'F12'}},
                   {'text': {'text': 'x' * 4097}}, {'scroll': {'x': 0, 'y': 0, 'deltaY': float('inf')}}):
        with pytest.raises(ValueError):
            manager.interact(sid, action)


def test_capture_filters_domains_and_uses_context_cookies(manager):
    sid = manager.start('yupao')['session_id']
    fake = FakeCDP.instances[0]
    fake.events.extend([
        {'sessionId': 'session-0', 'method': 'Network.requestWillBeSent', 'params': {'requestId': '1', 'request': {'url': 'https://yupao-prod.yupaowang.com/a', 'headers': {'deviceId': 'device-1', 'token': 'old'}}}},
        {'sessionId': 'session-0', 'method': 'Network.requestWillBeSentExtraInfo', 'params': {'requestId': '1', 'headers': {'uid': '123'}}},
        {'sessionId': 'session-0', 'method': 'Network.requestWillBeSent', 'params': {'requestId': '3', 'request': {'url': 'https://www.yupao.com/a', 'headers': {'token': 'new'}}}},
        {'sessionId': 'session-0', 'method': 'Network.requestWillBeSent', 'params': {'requestId': '2', 'request': {'url': 'https://evil.com/a', 'headers': {'token': 'evil'}}}},
    ])
    credential = manager.capture(sid)
    assert credential['cookies'] == {'TOKEN': 'abc'}
    assert credential['headers']['deviceid'] == 'device-1'
    assert credential['headers']['token'] == 'new'
    assert credential['headers']['uid'] == '123'
    assert credential['ua'] == 'test-ua'
    assert credential['proxy'] == ''
    assert 'evil' not in str(credential)
    assert 'password' not in str(credential)
    assert ('Storage.getCookies', {'browserContextId': 'context-0'}, None) in fake.calls


def test_cookie_fallback(manager):
    sid = manager.start('yupao')['session_id']
    fake = FakeCDP.instances[0]
    fake.fail = 'Storage.getCookies'
    assert manager.capture(sid)['cookies'] == {'TOKEN': 'fallback'}


def test_expiry_and_limit():
    FakeCDP.instances.clear()
    now = [10]
    manager = BrowserLoginManager(cdp_factory=FakeCDP, clock=lambda: now[0], ttl=2, max_sessions=1)
    sid = manager.start('job51')['session_id']
    with pytest.raises(ValueError):
        manager.start('job51')
    now[0] = 12
    with pytest.raises(KeyError):
        manager.snapshot(sid)
    assert FakeCDP.instances[0].closed
    manager.start('job51')
    manager.close_all()
    assert all(fake.closed for fake in FakeCDP.instances)


def test_unknown_platform_and_sanitized_error(manager):
    with pytest.raises(ValueError):
        manager.start('unknown')
    sid = manager.start('job51')['session_id']
    FakeCDP.instances[-1].fail = 'Page.captureScreenshot'
    with pytest.raises(BrowserLoginError) as exc:
        manager.snapshot(sid)
    assert 'password' not in str(exc.value)


def test_health_and_loopback_endpoints(manager):
    assert manager.health() == {'available': True, 'engine': 'obscura'}
    assert FakeCDP.instances[-1].closed
    assert _local_endpoint('ws://127.0.0.1:9224/devtools/browser')
    assert _local_endpoint('ws://localhost:9224/devtools/browser/abc')
    with pytest.raises(ValueError):
        BrowserLoginManager(endpoint='http://evil.com:9224', cdp_factory=FakeCDP)


def test_discovery_zero_address_rewrite(monkeypatch):
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
    monkeypatch.setattr('jobhunt.accounts.browser_login.urlopen', lambda *a, **kw: Response())
    monkeypatch.setattr('jobhunt.accounts.browser_login.json.load',
                        lambda response: {'webSocketDebuggerUrl': 'ws://0.0.0.0:9224/devtools/browser'})
    assert _browser_ws('http://127.0.0.1:9224') == 'ws://127.0.0.1:9224/devtools/browser'
    monkeypatch.setattr('jobhunt.accounts.browser_login.json.load',
                        lambda response: {'webSocketDebuggerUrl': 'ws://0.0.0.0:9000/devtools/browser'})
    with pytest.raises(ValueError):
        _browser_ws('http://127.0.0.1:9224')
