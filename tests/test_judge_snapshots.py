from jobhunt import db
from jobhunt.judge.snapshots import (init_judge_tables, record_snapshot, observe_status,
                                     detect_changes, list_events)
from jobhunt.models import Job


def job(**kw):
    data = dict(platform='job51', job_id='j', title='Python', company='甲', salary_text='10K', jd_text='Python 开发')
    data.update(kw)
    return Job(**data)


def test_snapshots_changes_and_idempotency():
    c = db.connect()
    init_judge_tables(c)
    assert record_snapshot(c, job(), ts='2025-01-01T00:00:00+00:00')
    assert not record_snapshot(c, job(), ts='2025-01-02T00:00:00+00:00')
    assert record_snapshot(c, job(salary_text='9K', jd_text='Python 开发 本科'), ts='2025-01-03T00:00:00+00:00')
    assert record_snapshot(c, job(salary_text='12K', jd_text='Python 开发 本科'), ts='2025-05-01T00:00:00+00:00')
    assert record_snapshot(c, job(salary_text='13K', jd_text='Python 开发 本科'), ts='2025-05-01T00:00:00+00:00')
    assert c.execute("SELECT COUNT(*) FROM job_snapshots").fetchone()[0] == 4
    kinds = {e['kind'] for e in detect_changes(c, 'job51', 'j')}
    assert {'salary_down', 'salary_up', 'requirements_changed', 'long_open'} <= kinds
    count = len(list_events(c))
    detect_changes(c, 'job51', 'j')
    assert len(list_events(c)) == count
    assert not detect_changes(c, 'job51', 'missing')
    c.close()


def test_relist_and_reposts():
    c = db.connect()
    observe_status(c, job(status='expired'), ts='2025-01-01T00:00:00+00:00')
    assert len(observe_status(c, job(status='active'), ts='2025-01-02T00:00:00+00:00')) == 1
    assert not observe_status(c, job(status='active'), ts='2025-01-03T00:00:00+00:00')
    for day in (4, 5, 6):
        record_snapshot(c, job(published_at=f'2025-01-{day:02d}'), ts=f'2025-01-{day:02d}T00:00:00+00:00')
    assert 'frequent_repost' in {e['kind'] for e in detect_changes(c, 'job51', 'j')}
    assert len(list_events(c, platform='job51', job_id='j', kind='relisted')) == 1
    c.close()
