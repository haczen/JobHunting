"""resume/builder.py 的离线测试."""

from __future__ import annotations

import pytest

from jobhunt.models import Job, Profile, ProfileItem, ProfileSkill
from jobhunt.resume.builder import (
    build_docx,
    build_resume,
    render_markdown,
    select_items,
    validate_rewrite,
    validate_skills,
)


@pytest.fixture
def profile() -> Profile:
    return Profile(
        skills=[
            ProfileSkill(
                skill="Python", level="熟练", years=5, evidence="5 年后端开发"
            ),
            ProfileSkill(skill="FastAPI", level="熟练", years=3),
            ProfileSkill(skill="SQL", level="熟练", years=5),
            ProfileSkill(skill="Docker", level="熟悉", years=2),
        ],
        items=[
            ProfileItem(
                id=1,
                kind="work",
                title="后端工程师",
                body="使用 Python 与 FastAPI 开发订单服务, 负责 SQL 优化。",
                skills=["Python", "FastAPI", "SQL"],
                start="2020-01",
                end="2024-06",
            ),
            ProfileItem(
                id=2,
                kind="project",
                title="内部工具",
                body="使用 Python 编写自动化脚本。",
                skills=["Python"],
                start="2019-01",
                end="2019-12",
            ),
            ProfileItem(
                id=3,
                kind="project",
                title="老项目",
                body="维护静态页面与文档。",
                skills=[],
                start="2015-01",
                end="2015-12",
            ),
        ],
    )


@pytest.fixture
def job() -> Job:
    return Job(
        platform="job51",
        job_id="1",
        title="Python 后端工程师",
        company="示例公司",
        jd_text="招聘 Python 后端, 熟悉 FastAPI、SQL 与 Docker。",
        tags=["FastAPI", "Docker"],
    )


def test_select_items_orders_by_relevance(profile: Profile, job: Job) -> None:
    items = select_items(profile, job)
    assert [item.title for item in items] == ["后端工程师", "内部工具", "老项目"]


def test_select_items_respects_limit(profile: Profile, job: Job) -> None:
    items = select_items(profile, job, max_items=2)
    assert len(items) == 2
    assert items[0].title == "后端工程师"


def test_validate_skills_detects_unknown(profile: Profile) -> None:
    allowed = [s.skill for s in profile.skills]
    assert validate_skills("熟悉 Rust", allowed) == ["Rust"]
    assert validate_skills("熟悉 Python 与 FastAPI", allowed) == []


def test_validate_rewrite_detects_new_numbers() -> None:
    problems = validate_rewrite(
        "使用 Python 开发服务", "使用 Python 提升 300% 性能", ["Python"]
    )
    assert problems
    assert any("300" in p for p in problems)


def test_build_resume_without_llm(profile: Profile, job: Job) -> None:
    result = build_resume(profile, job, use_llm=False)
    assert result.used_llm is False
    assert "## 技能" in result.markdown
    assert "### 后端工程师" in result.markdown
    assert "Python" in result.markdown


def test_build_resume_accepts_valid_rewrite(profile: Profile, job: Job) -> None:
    def fake_llm(messages: list[dict[str, str]]) -> str:
        assert messages and messages[0]["role"] == "system"
        return "- 使用 Python 与 FastAPI 构建订单服务"

    result = build_resume(profile, job, llm_chat=fake_llm, use_llm=True)
    assert result.used_llm is True
    assert "构建订单服务" in result.markdown


def test_build_resume_rejects_unknown_skill(profile: Profile, job: Job) -> None:
    def fake_llm(messages: list[dict[str, str]]) -> str:
        return "- 使用 Python 和 Rust 构建服务"

    result = build_resume(profile, job, llm_chat=fake_llm, use_llm=True)
    assert result.used_llm is False
    assert "Rust" not in result.markdown
    assert result.fallback_reason


def test_build_resume_rejects_new_number(profile: Profile, job: Job) -> None:
    def fake_llm(messages: list[dict[str, str]]) -> str:
        return "- 使用 Python 将吞吐量提升 300%"

    result = build_resume(profile, job, llm_chat=fake_llm, use_llm=True)
    assert result.used_llm is False
    assert "300" not in result.markdown


def test_render_markdown_without_items(profile: Profile) -> None:
    markdown = render_markdown(profile, [])
    assert "# 个人简历" in markdown
    assert "## 技能" in markdown
    assert "## 工作经历" not in markdown


def test_build_docx(tmp_path) -> None:
    pytest.importorskip("docx")
    target = tmp_path / "resume.docx"
    assert build_docx("# 标题\n\n- 条目一\n- 条目二", target) is True
    assert target.exists()
