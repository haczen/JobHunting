"""51job 适配器的单元测试 (全部走 httpx.MockTransport, 不联网)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import httpx
import pytest

from jobhunt.adapters.job51 import Job51Adapter, item_to_job_raw

FIXTURE = Path(__file__).parent / "fixtures" / "job51_recommend.json"


@pytest.fixture()
def payload() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def make_adapter(
    handler: Callable[[httpx.Request], httpx.Response]
) -> Job51Adapter:
    """构造一个禁用限速、使用 MockTransport 的适配器."""
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return Job51Adapter(
        None, client, throttle_interval=0.0, throttle_jitter=0.0
    )


def test_search_parses_fixture(payload: dict[str, Any]) -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["referer"] = request.headers.get("referer", "")
        return httpx.Response(200, json=payload)

    adapter = make_adapter(handler)
    jobs = adapter.search("Python", city="上海", page=1, page_size=50)

    assert len(jobs) == 3

    first = jobs[0]
    assert first.platform == "job51"
    assert first.job_id == "100001"
    assert first.title == "Python 后端开发工程师"
    assert first.company == "示例科技有限公司"
    assert first.salary_text == "15-25K·13薪"
    assert first.salary_min == 15000
    assert first.salary_max == 25000
    assert first.city == "上海"
    assert first.district == "浦东新区"
    assert first.experience == "3-5年"
    assert first.degree == "本科"
    assert first.hr_id == "hr_1001"
    assert first.hr_name == "张女士"
    assert first.hr_active == "在线"
    assert first.company_size == "100-499人"
    assert first.industry == "互联网"
    assert first.url == "https://jobs.51job.com/all/100001.html"
    assert "Python" in first.tags
    assert first.raw.get("encCoId") == "enc_1001"

    assert "api_key=51job" in seen["url"]
    assert "type=recommend" in seen["url"]
    assert "pageSize=50" in seen["url"]
    assert "we.51job.com" in seen["referer"]


def test_daily_salary_normalized(payload: dict[str, Any]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    adapter = make_adapter(handler)
    jobs = adapter.search("前端")
    third = jobs[2]
    assert third.salary_text == "120元/天"
    assert third.salary_min == 2640
    assert third.salary_max == 2640
    assert third.city == "杭州"
    assert third.district == "西湖区"


def test_search_empty_result() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "1",
                "message": "成功",
                "resultbody": {"jobList": {"items": [], "totalCount": 0}},
            },
        )

    adapter = make_adapter(handler)
    assert adapter.search("anything") == []


def test_search_handles_non_json() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json at all")

    adapter = make_adapter(handler)
    assert adapter.search("anything") == []


def test_search_handles_missing_fields() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "status": "1",
                "resultbody": {"jobList": {"items": [{"jobId": "1"}]}},
            },
        )

    adapter = make_adapter(handler)
    jobs = adapter.search("x")
    assert len(jobs) == 1
    assert jobs[0].title == ""
    assert jobs[0].url == "https://jobs.51job.com/all/1.html"


def test_hr_card() -> None:
    hr_payload = {
        "status": "1",
        "resultbody": {
            "hrInfoVO": {
                "hrName": "张女士",
                "hrPosition": "HRBP",
                "activeStatus": "在线",
                "hrTags": ["积极"],
            }
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert "/hr/card/hr_1001" in str(request.url)
        assert "jobId=100001" in str(request.url)
        return httpx.Response(200, json=hr_payload)

    adapter = make_adapter(handler)
    info = adapter.hr_card("hr_1001", "100001")
    assert info["hrName"] == "张女士"
    assert info["hrPosition"] == "HRBP"


def test_session_check_noauth() -> None:
    adapter = Job51Adapter(
        None, None, throttle_interval=0.0, throttle_jitter=0.0
    )
    assert adapter.session_check() is True
    adapter.close()


def test_item_to_job_raw_direct() -> None:
    job = item_to_job_raw(
        {
            "jobId": 42,
            "jobName": "测试岗位",
            "companyName": "某公司",
            "provideSalaryString": "8-10K",
            "jobAreaString": "广州",
            "jobTags": ["Go", ""],
            "hrUid": "hr_x",
        }
    )
    assert job.job_id == "42"
    assert job.city == "广州"
    assert job.district == ""
    assert job.salary_min == 8000
    assert job.salary_max == 10000
    assert job.tags == ["Go"]
