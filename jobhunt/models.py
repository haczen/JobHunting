"""数据模型与薪资归一化工具.

本模块对外提供:

* :func:`parse_salary`  —— 把平台上各种薪资文本解析成 (元/月 下限, 上限);
* :func:`fingerprint`   —— 跨平台去重指纹;
* pydantic v2 模型 ``JobRaw`` / ``Job`` / ``Account`` / ``Profile`` /
  ``ProfileSkill`` / ``ProfileItem`` / ``Application`` / ``Intent``.
"""

from __future__ import annotations

import re
from hashlib import sha1
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# 薪资归一化
# ---------------------------------------------------------------------------

#: 每月按 22 个工作日折算
_DAYS_PER_MONTH = 22
#: 每日按 8 小时折算
_HOURS_PER_DAY = 8

_UNIT_MULTIPLIER: dict[str, int] = {
    "k": 1000,
    "K": 1000,
    "千": 1000,
    "万": 10000,
    "w": 10000,
    "W": 10000,
}

_RE_DAY = re.compile(r"(\d+(?:\.\d+)?)\s*元?\s*/\s*天")
_RE_HOUR = re.compile(r"(\d+(?:\.\d+)?)\s*元?\s*/\s*(?:小时|时|h)")
_RE_RANGE_UNIT = re.compile(
    r"(\d+(?:\.\d+)?)\s*(K|k|千|万|w|W)?\s*[-~到至]\s*(\d+(?:\.\d+)?)\s*(K|k|千|万|w|W)"
)
_RE_SINGLE_UNIT = re.compile(r"(\d+(?:\.\d+)?)\s*(K|k|千|万|w|W)")
_RE_RANGE_YUAN = re.compile(r"(\d{4,})\s*[-~到至]\s*(\d{4,})")
_RE_SINGLE_YUAN = re.compile(r"(\d{4,})\s*元")


def _to_int(value: float) -> int:
    return int(round(value))


def parse_salary(text: str | None) -> tuple[int | None, int | None]:
    """把平台的薪资描述解析成 ``(月薪下限, 月薪上限)``, 单位元/月.

    支持的写法 (脱敏示例)::

        '120元/天'      -> (2640, 2640)
        '30元/小时'     -> (5280, 5280)
        '8-10K'         -> (8000, 10000)
        '8-10K·13薪'    -> (8000, 10000)
        '1.5-2万'       -> (15000, 20000)
        '8000-12000元'  -> (8000, 12000)
        '15K'           -> (15000, 15000)

    无法识别时返回 ``(None, None)``.
    """
    if not text:
        return None, None

    s = str(text).strip()
    if not s:
        return None, None

    m = _RE_DAY.search(s)
    if m:
        v = _to_int(float(m.group(1)) * _DAYS_PER_MONTH)
        return v, v

    m = _RE_HOUR.search(s)
    if m:
        v = _to_int(float(m.group(1)) * _DAYS_PER_MONTH * _HOURS_PER_DAY)
        return v, v

    m = _RE_RANGE_UNIT.search(s)
    if m:
        hi_unit = m.group(4)
        lo_unit = m.group(2) or hi_unit
        lo = float(m.group(1)) * _UNIT_MULTIPLIER[lo_unit]
        hi = float(m.group(3)) * _UNIT_MULTIPLIER[hi_unit]
        return _to_int(lo), _to_int(hi)

    m = _RE_SINGLE_UNIT.search(s)
    if m:
        v = _to_int(float(m.group(1)) * _UNIT_MULTIPLIER[m.group(2)])
        return v, v

    m = _RE_RANGE_YUAN.search(s)
    if m:
        return int(m.group(1)), int(m.group(2))

    m = _RE_SINGLE_YUAN.search(s)
    if m:
        v = int(m.group(1))
        return v, v

    return None, None


def fingerprint(
    company: str | None,
    title: str | None,
    city: str | None,
    salary_min: int | None,
) -> str:
    """计算跨平台去重指纹: ``sha1(company|title|city|salary_min)``."""
    key = "{}|{}|{}|{}".format(
        (company or "").strip(),
        (title or "").strip(),
        (city or "").strip(),
        "" if salary_min is None else salary_min,
    )
    return sha1(key.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 模型
# ---------------------------------------------------------------------------


class JobRaw(BaseModel):
    """适配器从平台抓取到的原始职位记录 (未落库).

    若只提供了 ``salary_text`` 而未给出 ``salary_min`` / ``salary_max``,
    模型构造完成后会自动尝试用 :func:`parse_salary` 归一化.
    """

    model_config = ConfigDict(extra="ignore")

    platform: str
    job_id: str
    title: str
    company: str
    salary_text: str = ""
    salary_min: int | None = None
    salary_max: int | None = None
    city: str = ""
    district: str = ""
    experience: str = ""
    degree: str = ""
    tags: list[str] = Field(default_factory=list)
    jd_text: str = ""
    hr_id: str = ""
    hr_name: str = ""
    hr_active: str = ""
    company_size: str = ""
    industry: str = ""
    published_at: str = ""
    url: str = ""
    raw: dict[str, Any] = Field(default_factory=dict)

    def model_post_init(self, __context: Any) -> None:
        """在薪资上下限缺失时, 用文本尝试补全."""
        if self.salary_min is None and self.salary_max is None and self.salary_text:
            lo, hi = parse_salary(self.salary_text)
            self.salary_min = lo
            self.salary_max = hi


class Job(JobRaw):
    """落库后的职位记录, 附带去重指纹与时间戳."""

    fingerprint: str = ""
    first_seen: str = ""
    last_seen: str = ""
    status: str = "active"

    def model_post_init(self, __context: Any) -> None:
        """补全薪资与指纹."""
        super().model_post_init(__context)
        if not self.fingerprint:
            self.fingerprint = fingerprint(
                self.company, self.title, self.city, self.salary_min
            )


class Account(BaseModel):
    """平台账号凭证记录 (``cred_blob`` 为 Fernet 密文, 见 :mod:`jobhunt.vault`)."""

    model_config = ConfigDict(extra="ignore")

    id: int | None = None
    platform: str
    alias: str = ""
    cred_blob: bytes | None = None
    status: str = "unknown"
    last_check: str = ""


class ProfileSkill(BaseModel):
    """简历技能条目."""

    model_config = ConfigDict(extra="ignore")

    id: int | None = None
    skill: str
    level: str = ""
    years: float | None = None
    evidence: str = ""


class ProfileItem(BaseModel):
    """简历经历条目 (项目 / 工作 / 教育)."""

    model_config = ConfigDict(extra="ignore")

    id: int | None = None
    kind: Literal["project", "work", "edu"] = "project"
    title: str = ""
    body: str = ""
    skills: list[str] = Field(default_factory=list)
    start: str = ""
    end: str = ""


class Profile(BaseModel):
    """完整简历画像."""

    model_config = ConfigDict(extra="ignore")

    skills: list[ProfileSkill] = Field(default_factory=list)
    items: list[ProfileItem] = Field(default_factory=list)

    def skill_names(self) -> list[str]:
        """返回去重后的技能名列表."""
        seen: list[str] = []
        for s in self.skills:
            name = s.skill.strip()
            if name and name not in seen:
                seen.append(name)
        return seen


class Intent(BaseModel):
    """求职意向 (用于嗅探/排序)."""

    model_config = ConfigDict(extra="ignore")

    id: int | None = None
    keyword: str = ""
    city: str = ""
    salary_min: int | None = None
    degree: str = ""
    exclude_companies: list[str] = Field(default_factory=list)


class Application(BaseModel):
    """投递记录."""

    model_config = ConfigDict(extra="ignore")

    id: int | None = None
    platform: str = ""
    job_id: str = ""
    resume_version: str = ""
    status: str = "submitted"
    ts: str = ""
