"""按真实抓包结构 (脱敏后) 校验 51job 字段映射, 避免手造样例漏掉类型差异."""

from __future__ import annotations

from jobhunt.adapters.job51 import item_to_job_raw


def _real_item(**overrides):
    item = {
        "jobId": "173415422",
        "jobName": "永州市-肯德基楼面经理-实习",
        "jobTags": ["在校生/应届生", "大专"],
        "jobAreaString": "永州",
        "provideSalaryString": "120元/天",
        "workYearString": "在校生/应届生",
        "degreeString": "大专",
        "companyName": "长沙肯德基",
        "companySizeString": "10000人以上",
        "hrUid": "4742176",
        "hrName": "方明",
        "hrIsOnline": False,
        "isOnline": False,
        "hrLabels": ["今日回复1次"],
    }
    item.update(overrides)
    return item


def test_real_salary_per_day_converted_to_month() -> None:
    job = item_to_job_raw(_real_item())
    assert job.salary_min == job.salary_max == 2640


def test_real_hr_labels_used_when_offline() -> None:
    job = item_to_job_raw(_real_item())
    assert job.hr_active == "今日回复1次"


def test_real_hr_without_signal_is_empty_not_false_string() -> None:
    job = item_to_job_raw(_real_item(hrLabels=[], onlineHrLabelList=None))
    assert job.hr_active == ""


def test_real_hr_online_bool_true() -> None:
    job = item_to_job_raw(_real_item(hrIsOnline=True))
    assert job.hr_active == "在线"
