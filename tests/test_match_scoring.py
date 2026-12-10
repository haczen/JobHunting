"""综合打分测试."""

from __future__ import annotations

from jobhunt.match.scoring import (
    WEIGHT_FIT,
    WEIGHT_HR,
    WEIGHT_SALARY,
    WEIGHT_SKILLS,
    parse_experience_years,
    rank_jobs,
    score_job,
    score_salary,
    score_skills,
)
from jobhunt.models import Intent, JobRaw, Profile, ProfileSkill


def _profile(*skills: str) -> Profile:
    return Profile(
        skills=[ProfileSkill(skill=name, level="熟练", years=2.0) for name in skills]
    )


def _job(**kwargs) -> JobRaw:
    base = dict(
        platform="job51",
        job_id="j1",
        title="Python 后端工程师",
        company="某某科技有限公司",
        city="上海",
        salary_text="15-25K",
        degree="本科",
        experience="3-5年",
        hr_active="今日活跃",
        company_size="500-999人",
        tags=["Python", "MySQL", "Redis"],
        jd_text="熟悉 Python、MySQL、Redis 与 Docker",
    )
    base.update(kwargs)
    return JobRaw(**base)


def test_weights_sum_to_one() -> None:
    assert abs(WEIGHT_SKILLS + WEIGHT_SALARY + WEIGHT_FIT + WEIGHT_HR - 1.0) < 1e-9


def test_result_shape() -> None:
    result = score_job(_job(), _profile("Python"), Intent())
    assert set(result) == {"score", "hit_skills", "missing_skills", "reasons"}
    assert isinstance(result["score"], float)
    assert 0.0 <= result["score"] <= 100.0
    assert isinstance(result["reasons"], list)


def test_hit_and_missing_skills() -> None:
    job = _job()
    profile = _profile("Python", "MySQL", "Docker")
    result = score_job(job, profile, Intent())
    assert "python" in result["hit_skills"]
    assert "mysql" in result["hit_skills"]
    assert "docker" in result["hit_skills"]
    assert "redis" in result["missing_skills"]
    assert set(result["hit_skills"]) & set(result["missing_skills"]) == set()


def test_score_skills_ratio() -> None:
    job = _job()
    profile = _profile("Python", "MySQL", "Redis", "Docker")
    ratio, hit, missing = score_skills(job, profile)
    assert ratio == 1.0
    assert missing == []


def test_perfect_match_scores_100() -> None:
    job = _job(hr_active="刚刚活跃", company_size="10000人以上")
    profile = _profile("Python", "MySQL", "Redis", "Docker")
    intent = Intent(city="上海", salary_min=20000, degree="本科")
    result = score_job(job, profile, intent, experience_years=5)
    assert result["score"] == 100.0


def test_empty_profile_low_score() -> None:
    result = score_job(_job(), Profile(), Intent())
    assert result["score"] < 60.0
    assert result["hit_skills"] == []


def test_salary_component() -> None:
    job = _job(salary_text="15-25K")
    assert score_salary(job, None) == 0.5
    assert score_salary(job, Intent(salary_min=20000)) == 1.0
    assert score_salary(job, Intent(salary_min=50000)) == 0.5


def test_unknown_salary_is_neutral() -> None:
    job = _job(salary_text="面议")
    assert score_salary(job, Intent(salary_min=10000)) == 0.5


def test_salary_higher_is_not_penalised() -> None:
    job = _job(salary_text="50-80K")
    profile = _profile("Python", "MySQL", "Redis", "Docker")
    low_expect = score_job(job, profile, Intent(salary_min=10000))
    high_expect = score_job(job, profile, Intent(salary_min=80000))
    # 职位薪资高于期望时薪资维度满分, 不因期望高低改变总分
    assert score_salary(job, Intent(salary_min=10000)) == 1.0
    assert score_salary(job, Intent(salary_min=80000)) == 1.0
    assert low_expect["score"] == high_expect["score"]


def test_parse_experience_years() -> None:
    assert parse_experience_years("3-5年") == 3
    assert parse_experience_years("5年以上") == 5
    assert parse_experience_years("1年以内") == 0
    assert parse_experience_years("应届生") == 0
    assert parse_experience_years("经验不限") == 0
    assert parse_experience_years("2年") == 2
    assert parse_experience_years("") is None
    assert parse_experience_years("若干") is None


def test_hr_active_affects_score() -> None:
    profile = _profile("Python", "MySQL", "Redis", "Docker")
    active = score_job(_job(hr_active="刚刚活跃"), profile, Intent())
    idle = score_job(_job(hr_active="离线"), profile, Intent())
    assert active["score"] > idle["score"]


def test_rank_jobs_sorted_desc() -> None:
    profile = _profile("Python", "MySQL")
    good = _job(job_id="good", tags=["Python", "MySQL"], jd_text="Python MySQL")
    bad = _job(
        job_id="bad",
        tags=["Java", "Spark"],
        jd_text="Java Spark Hadoop",
        hr_active="离线",
        company_size="20人以下",
    )
    ranked = rank_jobs([bad, good], profile, Intent())
    assert ranked[0][0].job_id == "good"
    assert ranked[0][1]["score"] >= ranked[1][1]["score"]
