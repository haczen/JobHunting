"""岗位风险启发式规则，分数越高越需核实；命中不等于事实判定。"""
from __future__ import annotations

import re
from typing import Mapping, Sequence

from ..models import JobRaw

DEFAULT_WEIGHTS = {"R01": 45, "R02": 35, "R03": 30, "R04": 35,
                   "R05": 25, "R06": 25, "R07": 10, "R08": 20, "R09": 20}
RULE_DESCRIPTIONS = {"R01": "培训贷或先交费", "R02": "刷单或兼职日结高薪",
                     "R03": "无底薪纯提成", "R04": "押金或服装费",
                     "R05": "公司名称与描述不符", "R06": "薪资相对同城同类异常偏高",
                     "R07": "职位描述过短", "R08": "联系方式引流", "R09": "频繁重发"}
_CONTACT = re.compile(
    r"(?:微信|加微|vx|v信|QQ|qq群|加q|联系(?:电话|手机)|拨打(?:电话|手机)|手机号|电话[:：])"
    r"|(?<!\d)1[3-9]\d{9}(?!\d)|(?<!\d)400[- ]?\d{3}[- ]?\d{4}(?!\d)", re.I)


def score_risk(job: JobRaw, salary: dict | None = None,
               changes: Sequence[dict] | None = None, *,
               weights: Mapping[str, int] | None = None,
               min_jd_length: int = 30,
               high_percentile: float = 90) -> dict:
    """根据正文、薪资分位和快照事件计算可配置的 0-100 风险分。"""
    text = job.jd_text or ""
    all_text = " ".join([job.title, text, " ".join(job.tags)])
    salary = salary or {}
    changes = changes or []
    triggers = {
        "R01": bool(re.search(r"培训贷|培训(?:费用|费|分期)|先(?:交|缴|付)(?:钱|费|款)|入职前.{0,8}(?:付费|交费)", all_text)),
        "R02": bool(re.search(r"刷单|刷信誉|刷好评|兼职.{0,12}日结.{0,12}(?:高薪|轻松|[5-9]\d{2,}元)|日结.{0,12}高薪", all_text)),
        "R03": bool(re.search(r"无底薪|零底薪|纯提成|只拿提成", all_text)),
        "R04": bool(re.search(r"押金|服装费|工装费|工牌费|保证金", all_text)),
        "R05": bool(job.company.strip() and re.search(r"(?:招聘公司|所属公司|本公司|实际雇主|用人单位)\s*[:：]\s*([^\s,，。；;]{2,})", text) and
                    not any(job.company.strip() in name or name in job.company.strip()
                            for name in re.findall(r"(?:招聘公司|所属公司|本公司|实际雇主|用人单位)\s*[:：]\s*([^\s,，。；;]{2,})", text))),
        "R06": salary.get("level") == "偏高" and salary.get("percentile") is not None and salary["percentile"] >= high_percentile,
        "R07": len(text.strip()) < min_jd_length,
        "R08": bool(_CONTACT.search(text)),
        "R09": any(item.get("kind") == "frequent_repost" for item in changes),
    }
    configured = {**DEFAULT_WEIGHTS, **(weights or {})}
    hits = [{"id": code, "description": RULE_DESCRIPTIONS[code], "weight": max(0, configured[code])}
            for code, fired in triggers.items() if fired]
    return {"score": min(100, sum(h["weight"] for h in hits)), "rules": hits}
