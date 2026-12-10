"""JD 规则解读和可选摘要。"""
from __future__ import annotations

import re
from typing import Callable, Mapping, Sequence

from ..match.scoring import parse_experience_years
from ..match.skills import extract_skills
from ..models import JobRaw

SIGNALS = {"能适应高强度": "可能需要经常加班，建议询问工时", "抗压": "工作压力可能较大，建议了解考核方式",
           "面议": "薪资未明确，建议确认区间与构成", "弹性": "上下班时间可能灵活，也需核实实际工时",
           "狼性": "可能强调高强度竞争和业绩", "有责任心": "职责边界可能较宽，建议确认职责范围"}
_BONUS = re.compile(r"(?:加分项|优先|者优先|额外加分|有.*?经验者优先)")
_DEGREES = ("博士", "硕士", "研究生", "本科", "大专", "专科", "高中", "中专")


def interpret_jd(job: JobRaw, llm_chat: Callable[[Sequence[Mapping[str, str]]], str] | None = None) -> dict:
    """抽取硬要求、加分项和潜台词；仅注入 llm_chat 时补充摘要，失败回退。"""
    text = job.jd_text or ""
    lines = [s.strip(" -•\t") for s in re.split(r"[\n；;。]", text) if s.strip(" -•\t")]
    bonus = [s for s in lines if _BONUS.search(s)]
    required = [s for s in lines if s not in bonus]
    degree = job.degree if job.degree and "不限" not in job.degree else ""
    if not degree:
        degree = next((d for d in _DEGREES if any(d in line for line in required)), "")
    exp = job.experience if job.experience and "不限" not in job.experience else ""
    if not exp:
        exp = next((m.group(0) for line in required if
                    (m := re.search(r"\d+\s*(?:[-~到至]\s*\d+\s*)?年(?:及以上|以上|经验)?", line))), "")
    skills = sorted(extract_skills("\n".join(required)))
    signals = [{"term": term, "explanation": explanation} for term, explanation in SIGNALS.items()
               if term in text or term in (job.salary_text or "")]
    result = {"hard_requirements": {"degree": degree, "experience": exp,
                                    "years": parse_experience_years(exp), "skills": skills},
              "bonus": bonus, "hidden_signals": signals,
              "summary": f"要求{degree or '学历未注明'}、{exp or '年限未注明'}；技能：{'、'.join(skills) or '未明确'}。"}
    if llm_chat is not None:
        try:
            response = llm_chat([{"role": "system", "content": "仅根据岗位描述用一句话概述，不添加事实。"},
                                 {"role": "user", "content": text}])
            if isinstance(response, str) and response.strip():
                result["llm_summary"] = response.strip()
        except Exception:
            pass
    return result
