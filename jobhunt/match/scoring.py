"""综合打分.

综合分 (0-100) 由四部分组成::

    0.50 * 技能覆盖
    0.20 * 薪资契合
    0.15 * 城市/学历/年限
    0.15 * HR 活跃与公司规模

每个子项先归一化到 ``[0, 1]``, 再加权求和乘 100.
返回 ``{score, hit_skills, missing_skills, reasons}``.
"""

from __future__ import annotations

import re

from ..models import Intent, JobRaw, Profile
from .filters import city_matches, degree_rank
from .skills import extract_required_skills, normalize_skill

#: 四个维度的权重, 和为 1.0
WEIGHT_SKILLS = 0.50
WEIGHT_SALARY = 0.20
WEIGHT_FIT = 0.15
WEIGHT_HR = 0.15

#: 子项缺数据时的中性分
_NEUTRAL = 0.5

#: HR 活跃状态关键词 -> 得分
_HR_ACTIVE_SCORES: tuple[tuple[str, float], ...] = (
    ("在线", 1.0),
    ("刚刚活跃", 1.0),
    ("今日活跃", 0.9),
    ("今日回复", 0.9),
    ("天前活跃", 0.6),
    ("3日内活跃", 0.8),
    ("本周活跃", 0.6),
    ("近期活跃", 0.6),
    ("月内活跃", 0.5),
    ("活跃", 0.6),
    ("离线", 0.3),
)

#: 公司规模关键词 -> 得分
_SIZE_SCORES: tuple[tuple[str, float], ...] = (
    ("10000人以上", 1.0),
    ("1000-9999人", 0.95),
    ("1000人以上", 0.95),
    ("500-999人", 0.9),
    ("500人以上", 0.9),
    ("100-499人", 0.8),
    ("100人以上", 0.8),
    ("50-99人", 0.65),
    ("20-99人", 0.6),
    ("20人以下", 0.4),
    ("少于20人", 0.4),
)

_RE_EXP_RANGE = re.compile(r"(\d+)\s*[-~到至]\s*(\d+)\s*年")
_RE_EXP_MIN = re.compile(r"(\d+)\s*年(?:及)?以上")
_RE_EXP_UNDER = re.compile(r"(\d+)\s*年(?:及)?以(?:下|内)")
_RE_EXP_SINGLE = re.compile(r"^(\d+)\s*年")


def parse_experience_years(text: str | None) -> int | None:
    """解析职位经验要求, 返回所需最低年限.

    例: ``'3-5年' -> 3``, ``'5年以上' -> 5``, ``'应届生'/'经验不限' -> 0``,
    无法识别返回 ``None``.
    """
    if text is None:
        return None
    raw = str(text).strip()
    if not raw:
        return None
    if any(k in raw for k in ("不限", "应届", "在校", "无经验")):
        return 0
    m = _RE_EXP_RANGE.search(raw)
    if m:
        return int(m.group(1))
    m = _RE_EXP_MIN.search(raw)
    if m:
        return int(m.group(1))
    m = _RE_EXP_UNDER.search(raw)
    if m:
        return 0
    m = _RE_EXP_SINGLE.search(raw)
    if m:
        return int(m.group(1))
    return None


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    """把数值夹到 ``[low, high]``."""
    return max(low, min(high, value))


# ---------------------------------------------------------------------------
# 各维度打分
# ---------------------------------------------------------------------------


def score_skills(
    job: JobRaw, profile: Profile
) -> tuple[float, list[str], list[str]]:
    """技能覆盖度打分, 返回 ``(归一化分, 命中技能, 缺失技能)``."""
    required = extract_required_skills(job)
    if not required:
        return _NEUTRAL, [], []

    owned = {normalize_skill(name) for name in profile.skill_names()}
    owned.discard("")

    hit = sorted(required & owned)
    missing = sorted(required - owned)
    coverage = len(hit) / len(required)
    return coverage, hit, missing


def score_salary(job: JobRaw, intent: Intent | None) -> float:
    """薪资契合度打分."""
    if intent is None or intent.salary_min is None:
        return _NEUTRAL
    if job.salary_max is None:
        return _NEUTRAL
    if job.salary_max >= intent.salary_min:
        return 1.0
    if intent.salary_min <= 0:
        return 1.0
    return _clamp(job.salary_max / intent.salary_min)


def score_city(intent_city: str, job: JobRaw) -> float:
    """城市契合度."""
    if not (intent_city or "").strip():
        return _NEUTRAL
    return 1.0 if city_matches(intent_city, job.city, job.district) else 0.0


def score_degree(intent_degree: str, job: JobRaw) -> float:
    """学历契合度."""
    if not (intent_degree or "").strip():
        return _NEUTRAL
    want = degree_rank(intent_degree)
    need = degree_rank(job.degree)
    if need <= want:
        return 1.0
    if need == want + 1:
        return 0.3
    return 0.0


def score_experience(
    job: JobRaw, experience_years: float | None
) -> float:
    """年限契合度."""
    if experience_years is None:
        return _NEUTRAL
    need = parse_experience_years(job.experience)
    if need is None:
        return _NEUTRAL
    have = float(experience_years)
    if have + 0.5 >= need:
        return 1.0
    gap = need - have
    return _clamp(1.0 - 0.25 * gap)


def score_hr(job: JobRaw) -> float:
    """HR 活跃度 + 公司规模."""
    active_text = (job.hr_active or "").strip()
    active_score = 0.4
    for keyword, value in _HR_ACTIVE_SCORES:
        if keyword in active_text:
            active_score = value
            break

    size_text = (job.company_size or "").strip()
    size_score = 0.5
    for keyword, value in _SIZE_SCORES:
        if keyword in size_text:
            size_score = value
            break

    return 0.6 * active_score + 0.4 * size_score


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------


def score_job(
    job: JobRaw,
    profile: Profile,
    intent: Intent | None = None,
    *,
    experience_years: float | None = None,
) -> dict:
    """对一条职位综合打分.

    :param job: 职位对象.
    :param profile: 简历画像 (技能 + 经历).
    :param intent: 求职意向, 可空 (薪资/城市/学历维度会给中性分).
    :param experience_years: 自身工作年限, 可空 (年限维度给中性分).
    :returns: ``{score, hit_skills, missing_skills, reasons}``,
              ``score`` 为 ``[0, 100]`` 的浮点数 (保留 1 位小数).
    """
    reasons: list[str] = []

    skill_ratio, hit, missing = score_skills(job, profile)
    reasons.append(
        f"技能覆盖 {len(hit)}/{len(hit) + len(missing)}"
        + (f", 缺失: {', '.join(missing)}" if missing else "")
    )

    salary_ratio = score_salary(job, intent)
    if salary_ratio >= 0.999:
        reasons.append("薪资满足期望")
    elif intent is not None and intent.salary_min is not None:
        reasons.append(
            f"薪资低于期望 (职位上限 {job.salary_max}, 期望 {intent.salary_min})"
        )

    city_ratio = score_city(intent.city if intent else "", job)
    degree_ratio = score_degree(intent.degree if intent else "", job)
    exp_ratio = score_experience(job, experience_years)
    fit_ratio = (city_ratio + degree_ratio + exp_ratio) / 3.0
    if city_ratio >= 1.0:
        reasons.append(f"城市匹配: {job.city or job.district or '未知'}")
    if degree_ratio >= 1.0 and (intent and intent.degree):
        reasons.append(f"学历满足: 要求 {job.degree or '不限'}")

    hr_ratio = score_hr(job)
    if (job.hr_active or "").strip():
        reasons.append(f"HR 状态: {job.hr_active}")
    if (job.company_size or "").strip():
        reasons.append(f"公司规模: {job.company_size}")

    total = (
        WEIGHT_SKILLS * skill_ratio
        + WEIGHT_SALARY * salary_ratio
        + WEIGHT_FIT * fit_ratio
        + WEIGHT_HR * hr_ratio
    )
    score = round(_clamp(total) * 100, 1)

    return {
        "score": score,
        "hit_skills": hit,
        "missing_skills": missing,
        "reasons": reasons,
    }


def rank_jobs(
    jobs: list[JobRaw],
    profile: Profile,
    intent: Intent | None = None,
    *,
    experience_years: float | None = None,
) -> list[tuple[JobRaw, dict]]:
    """批量打分并按分数从高到低排序."""
    scored = [
        (
            job,
            score_job(
                job, profile, intent, experience_years=experience_years
            ),
        )
        for job in jobs
    ]
    scored.sort(key=lambda pair: pair[1]["score"], reverse=True)
    return scored
