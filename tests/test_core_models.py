"""models.py 单元测试: 薪资归一化、指纹与模型默认值."""

from __future__ import annotations

from jobhunt.models import Job, JobRaw, Profile, ProfileItem, ProfileSkill, fingerprint, parse_salary


def test_parse_salary_empty():
    assert parse_salary("") == (None, None)
    assert parse_salary(None) == (None, None)
    assert parse_salary("面议") == (None, None)


def test_parse_salary_per_day():
    assert parse_salary("120元/天") == (2640, 2640)
    assert parse_salary("150元/天") == (3300, 3300)


def test_parse_salary_per_hour():
    assert parse_salary("30元/小时") == (5280, 5280)


def test_parse_salary_k_range():
    assert parse_salary("8-10K") == (8000, 10000)
    assert parse_salary("8-10K·13薪") == (8000, 10000)
    assert parse_salary("12k-15k") == (12000, 15000)


def test_parse_salary_wan_range():
    assert parse_salary("1.5-2万") == (15000, 20000)
    assert parse_salary("2-3万/月") == (20000, 30000)


def test_parse_salary_single_unit():
    assert parse_salary("15K") == (15000, 15000)
    assert parse_salary("1万") == (10000, 10000)


def test_parse_salary_yuan_range():
    assert parse_salary("8000-12000元") == (8000, 12000)
    assert parse_salary("5000元/月") == (5000, 5000)


def test_fingerprint_stable_and_distinct():
    a = fingerprint("A公司", "后端工程师", "上海", 8000)
    b = fingerprint("A公司", "后端工程师", "上海", 8000)
    c = fingerprint("A公司", "后端工程师", "北京", 8000)
    assert a == b
    assert a != c
    assert len(a) == 40


def test_jobraw_autoparses_salary():
    job = JobRaw(
        platform="job51",
        job_id="1",
        title="Python 后端",
        company="示例科技",
        salary_text="8-10K",
    )
    assert job.salary_min == 8000
    assert job.salary_max == 10000


def test_jobraw_explicit_salary_wins():
    job = JobRaw(
        platform="job51",
        job_id="1",
        title="t",
        company="c",
        salary_text="8-10K",
        salary_min=1234,
        salary_max=5678,
    )
    assert job.salary_min == 1234
    assert job.salary_max == 5678


def test_job_computes_fingerprint():
    job = Job(
        platform="job51",
        job_id="1",
        title="Python 后端",
        company="示例科技",
        city="上海",
        salary_text="8-10K",
    )
    expected = fingerprint("示例科技", "Python 后端", "上海", 8000)
    assert job.fingerprint == expected
    assert job.status == "active"


def test_profile_skill_names_dedup():
    profile = Profile(
        skills=[
            ProfileSkill(skill="Python"),
            ProfileSkill(skill="python"),
            ProfileSkill(skill="Python"),
            ProfileSkill(skill=" "),
        ],
        items=[ProfileItem(kind="project", title="x", skills=["Python"])],
    )
    assert profile.skill_names() == ["Python", "python"]
