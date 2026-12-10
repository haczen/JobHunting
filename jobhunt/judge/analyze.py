"""汇总岗位判断结果。"""
from __future__ import annotations

import sqlite3
from typing import Callable, Mapping, Sequence

from ..match.scoring import score_job
from ..models import Intent, JobRaw, Profile
from .jd import interpret_jd
from .risk import score_risk
from .salary import check_salary
from .snapshots import detect_changes


def analyze_job(conn: sqlite3.Connection, job: JobRaw, profile: Profile | None = None,
                intent: Intent | None = None,
                llm_chat: Callable[[Sequence[Mapping[str, str]]], str] | None = None) -> dict:
    """不发起网络请求；快照由采集端写入，此处仅读历史并汇总分析。"""
    salary = check_salary(conn, job)
    changes = detect_changes(conn, job.platform, job.job_id)
    jd = interpret_jd(job, llm_chat=llm_chat)
    risk = score_risk(job, salary, changes)
    match = score_job(job, profile or Profile(), intent)
    reasons: list[str] = []
    if risk["rules"]:
        reasons.extend(rule["description"] for rule in risk["rules"][:3])
    if salary["level"] == "偏低":
        reasons.append("薪资低于同城同类")
    if salary["level"] == "样本不足":
        reasons.append("薪资样本不足，建议进一步核实")
    if match["missing_skills"] and profile is not None:
        reasons.append("技能缺口：" + "、".join(match["missing_skills"][:3]))
    if risk["score"] >= 60:
        verdict = "避开"
    elif risk["score"] >= 25 or salary["level"] == "偏低" or (profile is not None and match["score"] < 50):
        verdict = "谨慎"
    else:
        verdict = "推荐"
    if not reasons:
        reasons.append("暂未发现明显风险，可结合个人条件进一步核实")
    return {"salary": salary, "risk": risk, "jd": jd, "changes": changes,
            "match": match, "verdict": verdict, "reasons": reasons,
            "conclusion": f"{verdict}：{'；'.join(reasons)}"}
