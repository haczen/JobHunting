"""硬条件过滤: 判断一条职位是否满足求职意向.

过滤维度 (任一不满足即淘汰):

* ``keyword``        —— 关键词需出现在标题/公司/JD/标签中;
* ``city``           —— 城市需与职位城市/区域互相包含;
* ``salary_min``     —— 职位月薪上限需不低于期望下限 (未知薪资放行);
* ``degree``         —— 学历需达到职位要求 (未知/不限放行);
* ``exclude_companies`` —— 公司名包含任一排除词即淘汰;
* ``experience_years`` (可选) —— 职位要求年限不超过自身年限.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..models import Intent, JobRaw

#: 学历等级映射, 数字越大越高; "不限"/"" 视为 0.
_DEGREE_RANK: dict[str, int] = {
    "不限": 0,
    "无要求": 0,
    "学历不限": 0,
    "初中": 1,
    "中专": 1,
    "中技": 1,
    "高中": 1,
    "大专": 2,
    "专科": 2,
    "本科": 3,
    "学士": 3,
    "硕士": 4,
    "研究生": 4,
    "mba": 4,
    "博士": 5,
}

#: 从文本里识别学历要求的关键词 (按 rank 从高到低匹配).
_DEGREE_KEYWORDS: tuple[tuple[str, int], ...] = (
    ("博士", 5),
    ("硕士", 4),
    ("研究生", 4),
    ("本科", 3),
    ("学士", 3),
    ("大专", 2),
    ("专科", 2),
    ("中专", 1),
    ("中技", 1),
    ("高中", 1),
    ("初中", 1),
)

_CITY_STRIP_SUFFIXES = ("市", "特别行政区", "自治区", "省")


def degree_rank(text: str | None) -> int:
    """把学历描述转成可比较的等级数字 (0 表示不限/未知)."""
    if not text:
        return 0
    raw = str(text).strip().lower()
    if not raw:
        return 0
    if raw in _DEGREE_RANK:
        return _DEGREE_RANK[raw]
    for keyword, rank in _DEGREE_KEYWORDS:
        if keyword in raw:
            return rank
    return 0


def _normalize_city(city: str) -> str:
    """去掉城市名常见后缀, 便于包含式比较."""
    c = (city or "").strip()
    for suffix in _CITY_STRIP_SUFFIXES:
        if c.endswith(suffix) and len(c) > len(suffix):
            c = c[: -len(suffix)]
            break
    return c


def city_matches(intent_city: str, job_city: str, job_district: str = "") -> bool:
    """判断职位城市是否满足意向城市 (空意向表示不限)."""
    want = _normalize_city(intent_city)
    if not want:
        return True
    for actual in (job_city, job_district):
        have = _normalize_city(actual)
        if not have:
            continue
        if want in have or have in want:
            return True
    return False


def _company_excluded(company: str, excludes: list[str]) -> bool:
    name = (company or "").strip().lower()
    if not name:
        return False
    for item in excludes or []:
        token = str(item).strip().lower()
        if token and token in name:
            return True
    return False


def _keyword_hit(keyword: str, job: JobRaw) -> bool:
    kw = (keyword or "").strip().lower()
    if not kw:
        return True
    haystack = " ".join(
        [
            str(getattr(job, "title", "") or ""),
            str(getattr(job, "company", "") or ""),
            str(getattr(job, "jd_text", "") or ""),
            " ".join(str(t) for t in (getattr(job, "tags", None) or [])),
        ]
    ).lower()
    return kw in haystack


@dataclass
class FilterResult:
    """过滤结果: 是否通过 + 失败原因列表."""

    ok: bool
    reasons: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        """允许直接 ``if result:`` 判断是否通过."""
        return self.ok


def check_job(
    job: JobRaw,
    intent: Intent | None = None,
    *,
    experience_years: float | None = None,
) -> FilterResult:
    """对单条职位做硬条件检查.

    :param job: 职位对象 (``Job`` / ``JobRaw`` 均可).
    :param intent: 求职意向; ``None`` 表示不做任何过滤.
    :param experience_years: 自身工作年限, 用于校验职位的年限要求.
    :returns: :class:`FilterResult`, ``ok`` 为 ``False`` 时 ``reasons`` 说明原因.
    """
    if intent is None:
        return FilterResult(ok=True)

    reasons: list[str] = []

    if not _keyword_hit(intent.keyword, job):
        reasons.append(f"关键词不匹配: {intent.keyword}")

    if not city_matches(intent.city, job.city, job.district):
        reasons.append(f"城市不匹配: 期望 {intent.city}, 实际 {job.city or job.district}")

    if intent.salary_min is not None:
        # 职位薪资未知时放行, 避免误杀
        if job.salary_max is not None and job.salary_max < intent.salary_min:
            reasons.append(
                f"薪资不达标: 期望 >= {intent.salary_min}, 职位上限 {job.salary_max}"
            )

    if intent.degree:
        want_rank = degree_rank(intent.degree)
        need_rank = degree_rank(job.degree)
        if need_rank > want_rank:
            reasons.append(f"学历不达标: 要求 {job.degree}, 自身 {intent.degree}")

    if _company_excluded(job.company, intent.exclude_companies):
        reasons.append(f"公司被排除: {job.company}")

    if experience_years is not None and intent.keyword is not None:
        # 只有显式传了自身年限才校验; 要求年限未知视为放行
        from .scoring import parse_experience_years

        need_years = parse_experience_years(job.experience)
        if need_years is not None and need_years > float(experience_years) + 0.5:
            reasons.append(
                f"经验不足: 要求 {need_years} 年, 自身 {experience_years} 年"
            )

    return FilterResult(ok=not reasons, reasons=reasons)


def passes(
    job: JobRaw,
    intent: Intent | None = None,
    *,
    experience_years: float | None = None,
) -> bool:
    """便捷函数: 只关心是否通过时使用."""
    return check_job(job, intent, experience_years=experience_years).ok


def filter_jobs(
    jobs: list[JobRaw],
    intent: Intent | None = None,
    *,
    experience_years: float | None = None,
) -> list[JobRaw]:
    """批量过滤, 保持原顺序返回通过的职位."""
    return [
        job
        for job in jobs
        if passes(job, intent, experience_years=experience_years)
    ]
