"""同城同类岗位薪资分位核对。"""
from __future__ import annotations

import re
import sqlite3
from statistics import median

from ..models import JobRaw, parse_salary

_WORDS = re.compile(r"[a-zA-Z][a-zA-Z0-9+#.]*|[\u4e00-\u9fff]{2,}")
_STOP = {"工程师", "开发", "高级", "初级", "实习", "经理", "专员", "主管", "岗位", "招聘"}


def monthly_salary(job: JobRaw) -> tuple[int | None, int | None]:
    """返回按全年收入折算的月均薪资；13/14 薪按实际月数分摊。"""
    lo, hi = job.salary_min, job.salary_max
    if lo is None and hi is None:
        lo, hi = parse_salary(job.salary_text)
    months = re.search(r"(?:[·*×xX]\s*|(?:/|\+))\s*(1[234])\s*薪|(?:年薪|全年)\s*(1[234])\s*薪", job.salary_text or "")
    count = int(months.group(1) or months.group(2)) if months else 12
    return (round(lo * count / 12) if lo is not None else None,
            round(hi * count / 12) if hi is not None else None)


def _tokens(title: str) -> set[str]:
    tokens: set[str] = set()
    for word in _WORDS.findall(title.lower()):
        if word in _STOP:
            continue
        tokens.add(word)
        if re.fullmatch(r"[\u4e00-\u9fff]{4,}", word):
            tokens.update(word[i:i + 2] for i in range(len(word) - 1))
    return tokens


def _similar(left: str, right: str) -> bool:
    a, b = _tokens(left), _tokens(right)
    return bool(a and b and (a & b) and len(a & b) / min(len(a), len(b)) >= 0.4)


def check_salary(conn: sqlite3.Connection, job: JobRaw, *, min_samples: int = 3,
                 low_percentile: float = 20, high_percentile: float = 80) -> dict:
    """排除自身，以同城相似标题在职岗位月均薪资中位数计算分位。"""
    lo, hi = monthly_salary(job)
    result = {"level": "样本不足", "percentile": None, "sample_size": 0, "reason": ""}
    if lo is None and hi is None:
        result["reason"] = "岗位薪资缺失或无法解析"
        return result
    if not job.city.strip() or not job.title.strip():
        result["reason"] = "城市或岗位名称缺失"
        return result
    values: list[float] = []
    rows = conn.execute("SELECT platform,job_id,title,salary_text,salary_min,salary_max "
                        "FROM jobs WHERE city=? AND status='active'", (job.city,))
    for row in rows:
        if row[0] == job.platform and row[1] == job.job_id or not _similar(job.title, row[2] or ""):
            continue
        peer = JobRaw(platform=row[0], job_id=row[1], title=row[2], company="",
                      salary_text=row[3] or "", salary_min=row[4], salary_max=row[5])
        a, b = monthly_salary(peer)
        if a is not None or b is not None:
            values.append(float(((a + b) / 2) if a is not None and b is not None
                                else (a if a is not None else b)))
    result["sample_size"] = len(values)
    if len(values) < min_samples:
        result["reason"] = f"同城同类岗位仅 {len(values)} 条有效样本，至少需要 {min_samples} 条"
        return result
    target = ((lo if lo is not None else hi) + (hi if hi is not None else lo)) / 2
    percentile = round(100 * (sum(v < target for v in values) + 0.5 * sum(v == target for v in values)) / len(values), 1)
    level = "偏低" if percentile < low_percentile else "偏高" if percentile > high_percentile else "正常"
    result.update(level=level, percentile=percentile,
                  reason=f"折算月均约 {target:.0f} 元；同城同类 {len(values)} 条岗位中位数 {median(values):.0f} 元，处于第 {percentile:g} 百分位")
    return result
