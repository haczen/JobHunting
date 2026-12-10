"""db.py 单元测试: upsert / 查询 / 各类 CRUD."""

from __future__ import annotations

import pytest

from jobhunt import db
from jobhunt.models import JobRaw


@pytest.fixture()
def conn(tmp_path):
    c = db.connect(str(tmp_path / "test.db"))
    yield c
    c.close()


def _job(**overrides) -> JobRaw:
    base = dict(
        platform="job51",
        job_id="J1",
        title="Python 后端工程师",
        company="示例科技",
        salary_text="8-10K",
        city="上海",
        degree="本科",
        tags=["Python", "FastAPI"],
        jd_text="负责后端服务开发, 熟悉 Python / 数据库",
        hr_name="张女士",
        hr_active="在线",
        company_size="100-499人",
    )
    base.update(overrides)
    return JobRaw(**base)


def test_upsert_job_new_then_update(conn):
    assert db.upsert_job(conn, _job()) is True
    # 同主键, 视为更新
    assert db.upsert_job(conn, _job(salary_text="12-15K")) is False
    rows = db.list_resume_versions(conn)
    assert rows == []

    jobs = db.query_jobs(conn)
    assert len(jobs) == 1
    job = jobs[0]
    assert job.salary_min == 12000
    assert job.salary_max == 15000
    assert job.tags == ["Python", "FastAPI"]
    assert job.first_seen  # 第一次插入时写入


def test_upsert_preserves_first_seen(conn):
    db.upsert_job(conn, _job())
    first = db.query_jobs(conn)[0].first_seen
    db.upsert_job(conn, _job(title="新标题"))
    again = db.query_jobs(conn)[0]
    assert again.first_seen == first
    assert again.title == "新标题"


def test_query_filters(conn):
    db.upsert_job(conn, _job(job_id="A", city="上海", salary_text="20-30K"))
    db.upsert_job(conn, _job(job_id="B", city="北京", salary_text="5-8K"))
    db.upsert_job(
        conn,
        _job(job_id="C", city="上海", title="Java 开发", salary_text="10-15K"),
    )

    shanghai = db.query_jobs(conn, city="上海")
    assert {j.job_id for j in shanghai} == {"A", "C"}

    kw = db.query_jobs(conn, keyword="Java")
    assert [j.job_id for j in kw] == ["C"]

    rich = db.query_jobs(conn, salary_min=16000)
    assert {j.job_id for j in rich} == {"A"}

    # 边界: 上限恰好等于期望下限的岗位仍应命中
    edge = db.query_jobs(conn, salary_min=15000)
    assert {j.job_id for j in edge} == {"A", "C"}

    cheap = db.query_jobs(conn, salary_max=8000)
    assert {j.job_id for j in cheap} == {"B"}

    all_jobs = db.query_jobs(conn, limit=10, offset=0)
    assert len(all_jobs) == 3


def test_status_filter_and_count(conn):
    db.upsert_job(conn, _job(job_id="A"))
    db.upsert_job(conn, _job(job_id="B"))
    db.update_job_status(conn, "job51", "B", "expired")

    assert db.count_jobs(conn) == 1
    assert db.count_jobs(conn, status=None) == 2
    assert [j.job_id for j in db.query_jobs(conn, status="expired")] == ["B"]


def test_get_job(conn):
    db.upsert_job(conn, _job(job_id="A"))
    got = db.get_job(conn, "job51", "A")
    assert got is not None and got.job_id == "A"
    assert db.get_job(conn, "job51", "nope") is None


def test_accounts_crud(conn):
    aid = db.add_account(conn, "job51", alias="主号", cred_blob=b"xxx")
    acc = db.get_account(conn, aid)
    assert acc is not None
    assert acc.platform == "job51"
    assert acc.alias == "主号"
    assert acc.cred_blob == b"xxx"

    db.update_account(conn, aid, status="ok", last_check="2024-01-01T00:00:00Z")
    acc = db.get_account(conn, aid)
    assert acc.status == "ok"
    assert acc.last_check == "2024-01-01T00:00:00Z"
    assert acc.alias == "主号"  # 未传字段保持不变

    assert len(db.list_accounts(conn, platform="job51")) == 1
    assert db.list_accounts(conn, platform="zhipin") == []

    db.delete_account(conn, aid)
    assert db.get_account(conn, aid) is None

    # 空更新不应报错
    db.update_account(conn, aid)


def test_profile_skills_crud(conn):
    sid = db.add_profile_skill(
        conn, "Python", level="熟练", years=5.0, evidence="项目 X"
    )
    skill = db.get_profile_skill(conn, sid)
    assert skill is not None and skill.skill == "Python"
    assert skill.years == 5.0

    db.add_profile_skill(conn, "FastAPI")
    assert [s.skill for s in db.list_profile_skills(conn)] == ["Python", "FastAPI"]

    db.delete_profile_skill(conn, sid)
    assert db.get_profile_skill(conn, sid) is None


def test_profile_items_crud(conn):
    iid = db.add_profile_item(
        conn,
        "work",
        title="后端工程师",
        body="负责服务端",
        skills=["Python", "MySQL"],
        start="2020-01",
        end="2022-01",
    )
    item = db.get_profile_item(conn, iid)
    assert item is not None
    assert item.kind == "work"
    assert item.skills == ["Python", "MySQL"]

    db.add_profile_item(conn, "edu", title="本科")
    assert len(db.list_profile_items(conn)) == 2
    assert len(db.list_profile_items(conn, kind="work")) == 1

    db.delete_profile_item(conn, iid)
    assert db.get_profile_item(conn, iid) is None


def test_intents_crud(conn):
    iid = db.add_intent(
        conn,
        keyword="Python",
        city="上海",
        salary_min=15000,
        degree="本科",
        exclude_companies=["某公司"],
    )
    intents = db.list_intents(conn)
    assert len(intents) == 1
    assert intents[0].exclude_companies == ["某公司"]
    assert intents[0].salary_min == 15000

    db.delete_intent(conn, iid)
    assert db.list_intents(conn) == []


def test_applications_and_resume_versions(conn):
    aid = db.add_application(conn, "job51", "J1", resume_version="v1")
    apps = db.list_applications(conn)
    assert len(apps) == 1
    assert apps[0].platform == "job51"
    assert apps[0].ts  # 自动写入时间戳

    assert db.get_application(conn, aid) is not None
    assert db.list_applications(conn, platform="zhipin") == []

    vid = db.add_resume_version(
        conn, "job51", "J1", path="out/v1.md", md_text="# 简历"
    )
    vers = db.list_resume_versions(conn, platform="job51", job_id="J1")
    assert len(vers) == 1
    assert vers[0]["path"] == "out/v1.md"
    assert db.get_resume_version(conn, vid)["md_text"] == "# 简历"
    assert db.get_resume_version(conn, 99999) is None


def test_query_jobs_status_none_returns_all(conn):
    db.upsert_job(conn, _job(job_id="A"))
    db.upsert_job(conn, _job(job_id="B"))
    db.update_job_status(conn, "job51", "A", "expired")
    assert len(db.query_jobs(conn, status=None)) == 2
