"""Offline end-to-end check: sniff(51job fixture) -> db -> web api -> score -> resume."""
import json
import pathlib
import sys
import tempfile

import httpx
from fastapi.testclient import TestClient

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jobhunt import db  # noqa: E402
from jobhunt.config import Config  # noqa: E402
from jobhunt.scheduler import Scheduler  # noqa: E402
from jobhunt.web.app import create_app  # noqa: E402

fixture = json.loads((ROOT / 'tests' / 'fixtures' / 'job51_recommend.json').read_text(encoding='utf-8'))
print('fixture top-level type:', type(fixture).__name__, list(fixture)[:5] if isinstance(fixture, dict) else len(fixture))


def handler(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=fixture)


tmp = tempfile.mkdtemp(prefix='jh_e2e_')
db_path = str(pathlib.Path(tmp) / 'e2e.sqlite')
print('db:', db_path)

# 1) sniff -> db
conn = db.connect(db_path)
db.init_db(conn)
sched = Scheduler(conn, Config(), platforms=['job51'], sleep=lambda s: None,
                  client=httpx.Client(transport=httpx.MockTransport(handler)))
results = sched.run_once(keyword='', city='', page_size=50, max_pages=1)
for r in results:
    print('[sniff]', r)
print('[db] active jobs =', db.count_jobs(conn))
conn.close()

# 2) web api
app = create_app(db_path, llm_chat=lambda messages: '')
c = TestClient(app)


def show(label, resp, n=300):
    body = resp.text.replace('\n', ' ')
    print(f'[{label}] {resp.status_code} {body[:n]}')
    return resp


show('index', c.get('/'), 80)
for sk in [('Java', '熟练', 2), ('MySQL', '熟练', 2), ('Spring', '了解', 1)]:
    show('add skill', c.post('/api/profile/skills', json={'skill': sk[0], 'level': sk[1], 'years': sk[2]}), 160)
show('add item', c.post('/api/profile/items', json={
    'kind': 'project', 'title': '校园二手交易平台', 'body': '使用 Java 与 MySQL 实现商品发布、搜索和订单管理, 负责后端接口开发。',
    'skills': ['Java', 'MySQL'], 'start': '2025-03', 'end': '2025-06'}), 260)
show('add intent', c.post('/api/intents', json={'keyword': 'Java', 'city': '', 'salary_min': 3000, 'degree': '大专'}), 200)

jobs = show('jobs', c.get('/api/jobs', params={'limit': 5}), 700)
items = (jobs.json() or {}).get('items', []) if jobs.status_code == 200 else []
print('[jobs] returned', len(items), 'total', (jobs.json() or {}).get('total') if jobs.status_code == 200 else None)
for it in items:
    print('   ', it.get('platform'), it.get('job_id'), it.get('title'), it.get('salary_text'), 'score=', it.get('score'))

if items:
    top = items[0]
    show('detail', c.get(f"/api/jobs/{top['platform']}/{top['job_id']}"), 500)
    show('resume', c.post('/api/resume', json={'platform': top['platform'], 'job_id': top['job_id'], 'use_llm': False}), 900)
    show('resume versions', c.get('/api/resume/versions'), 300)
show('accounts', c.get('/api/accounts'), 200)
show('stats', c.get('/api/stats'), 700)
print('E2E DONE')
