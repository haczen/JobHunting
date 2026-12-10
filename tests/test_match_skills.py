"""技能抽取测试 (纯词表 + 正则, 不联网)."""

from __future__ import annotations

from jobhunt.match.skills import (
    SKILL_VOCAB,
    extract_required_skills,
    extract_skills,
    normalize_skill,
)
from jobhunt.models import JobRaw


def test_extract_skills_basic() -> None:
    text = "熟悉 Python 与 MySQL, 了解 Docker 和 Redis"
    got = extract_skills(text)
    assert {"python", "mysql", "docker", "redis"} <= got


def test_extract_skills_empty() -> None:
    assert extract_skills("") == set()
    assert extract_skills(None) == set()
    assert extract_skills("   \n\t ") == set()


def test_extract_skills_returns_lowercase_set() -> None:
    got = extract_skills("PYTHON, JavaScript, TypeScript")
    assert isinstance(got, set)
    assert "python" in got
    assert "javascript" in got
    assert "typescript" in got
    assert all(skill == skill.lower() for skill in got)


def test_extract_skills_alias_normalised() -> None:
    got = extract_skills("会 js 和 k8s 以及 vue3")
    assert "javascript" in got
    assert "kubernetes" in got
    assert "vue" in got


def test_extract_skills_no_substring_false_positive() -> None:
    # "google" 不应命中 "go", "javascript" 不应命中 "java"
    got = extract_skills("我们在 google 做前端, 使用 javascript")
    assert "go" not in got
    assert "java" not in got
    assert "javascript" in got


def test_extract_skills_chinese_terms() -> None:
    got = extract_skills("负责数据分析与机器学习模型, 具备良好沟通能力和团队协作")
    assert {"数据分析", "机器学习", "沟通能力", "团队协作"} <= got


def test_normalize_skill() -> None:
    assert normalize_skill("Python3") == "python"
    assert normalize_skill("K8S") == "kubernetes"
    assert normalize_skill("  未知技能  ") == "未知技能"
    assert normalize_skill("") == ""


def test_extract_required_skills_from_job() -> None:
    job = JobRaw(
        platform="job51",
        job_id="1",
        title="Python 后端工程师",
        company="某公司",
        tags=["MySQL", "Redis"],
        jd_text="要求熟悉 FastAPI 与 Linux",
    )
    got = extract_required_skills(job)
    assert {"python", "mysql", "redis", "fastapi", "linux"} <= got


def test_vocab_canonical_is_lowercase() -> None:
    assert all(key == key.lower() for key in SKILL_VOCAB)
