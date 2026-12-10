"""岗位判断层：规则优先，LLM 仅可选补充。"""

from .analyze import analyze_job
from .jd import interpret_jd
from .risk import score_risk
from .salary import check_salary
from .snapshots import (detect_changes, init_judge_tables, list_events,
                        observe_status, record_snapshot)

__all__ = ["analyze_job", "interpret_jd", "score_risk", "check_salary",
           "detect_changes", "init_judge_tables", "list_events",
           "observe_status", "record_snapshot"]
