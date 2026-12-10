"""匹配模块: 硬条件过滤、技能抽取与综合打分."""

from __future__ import annotations

from .filters import FilterResult, check_job, passes
from .scoring import score_job
from .skills import extract_skills, normalize_skill

__all__ = [
    "FilterResult",
    "check_job",
    "passes",
    "score_job",
    "extract_skills",
    "normalize_skill",
]
