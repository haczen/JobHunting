"""硬条件过滤测试."""

from __future__ import annotations

from jobhunt.match.filters import (
    check_job,
    city_matches,
    degree_rank,
    filter_jobs,
    passes,
)
from jobhunt.models import Intent, JobRaw


def _job(**kwargs) -> JobRaw:
    base = dict(
        platform="job51",
        job_id="j1",
        title="Python 后端工程师",
        company="某某科技有限公司",
        city="上海",
        district="浦东新区",
        salary_text="15-25K",
        degree="本科",
        experience="3-5年",
        tags=["Python", "MySQL"],
        jd_text="负责后端服务开发",
    )
    base.update(kwargs)
    return JobRaw(**base)


def test_no_intent_passes_everything() -> None:
    result = check_job(_job(), None)
    assert result.ok
    assert bool(result) is True
    assert result.reasons == []


def test_default_intent_passes() -> None:
    job = _job()
    intent = Intent(keyword="", city="", salary_min=None, degree="")
    assert passes(job, intent) is True


def test_keyword_filter() -> None:
    job = _job()
    ok_intent = Intent(keyword="Python")
    bad_intent = Intent(keyword="Golang")
    assert passes(job, ok_intent) is True
    result = check_job(job, bad_intent)
    assert result.ok is False
    assert any("关键词" in r for r in result.reasons)


def test_city_filter() -> None:
    job = _job(city="上海", district="浦东新区")
    assert passes(job, Intent(city="上海")) is True
    assert passes(job, Intent(city="上海市")) is True
    assert passes(job, Intent(city="浦东")) is True
    assert passes(job, Intent(city="北京")) is False


def test_city_matches_helper() -> None:
    assert city_matches("", "北京", "") is True
    assert city_matches("北京市", "北京", "") is True
    assert city_matches("深圳", "广州", "天河区") is False
    assert city_matches("不限", "广州", "") is False  # 非空但不匹配


def test_salary_filter() -> None:
    job = _job(salary_text="15-25K")  # 15000-25000
    assert job.salary_max == 25000
    assert passes(job, Intent(salary_min=20000)) is True
    assert passes(job, Intent(salary_min=30000)) is False


def test_salary_filter_unknown_salary_passes() -> None:
    job = _job(salary_text="面议")
    assert job.salary_max is None
    assert passes(job, Intent(salary_min=50000)) is True


def test_degree_filter() -> None:
    job = _job(degree="本科")
    assert passes(job, Intent(degree="本科")) is True
    assert passes(job, Intent(degree="硕士")) is True
    assert passes(job, Intent(degree="大专")) is False


def test_degree_rank() -> None:
    assert degree_rank("") == 0
    assert degree_rank("不限") == 0
    assert degree_rank("大专") == 2
    assert degree_rank("本科") == 3
    assert degree_rank("硕士及以上") == 4
    assert degree_rank("博士") == 5


def test_exclude_companies() -> None:
    job = _job(company="某某科技有限公司")
    intent = Intent(exclude_companies=["某某科技", "外包公司"])
    result = check_job(job, intent)
    assert result.ok is False
    assert any("排除" in r for r in result.reasons)

    assert passes(job, Intent(exclude_companies=["无关公司"])) is True


def test_experience_filter() -> None:
    job = _job(experience="5年以上")
    intent = Intent(keyword="Python")
    assert passes(job, intent, experience_years=6) is True
    result = check_job(job, intent, experience_years=1)
    assert result.ok is False
    assert any("经验" in r for r in result.reasons)


def test_filter_jobs_keeps_order() -> None:
    a = _job(job_id="a", city="上海")
    b = _job(job_id="b", city="北京")
    c = _job(job_id="c", city="上海")
    got = filter_jobs([a, b, c], Intent(city="上海"))
    assert [job.job_id for job in got] == ["a", "c"]
