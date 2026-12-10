"""51job 适配器 (noauth 接口, 基于脱敏抓包结构).

结构约定::

    GET https://cupid.51job.com/open/noauth/recommend/web
        ?api_key=51job & timestamp=<unix秒> & intentionId=<数字>
        & pageSize=50 & pageNum=1 & type=recommend
    -> {status:'1', message:'成功', resultbody:{jobList:{items:[...]}}}

    GET https://cupid.51job.com/open/noauth/hr/card/{hrUid}
        ?api_key=51job & timestamp=.. & schemeFrom=pc_myjobhr_app & jobId=..
    -> {resultbody:{hrInfoVO:{hrName, hrPosition, activeStatus, hrTags}}}
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx

from ..config import DEFAULT_USER_AGENT
from ..models import JobRaw
from .base import AdapterError, PlatformAdapter

API_KEY = "51job"
RECOMMEND_URL = "https://cupid.51job.com/open/noauth/recommend/web"
HR_CARD_URL = "https://cupid.51job.com/open/noauth/hr/card/{hr_uid}"
JOB_URL_TEMPLATE = "https://jobs.51job.com/all/{job_id}.html"
REFERER = "https://we.51job.com/"


def _as_str(value: Any) -> str:
    """把任意 JSON 值安全转成字符串."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _as_tags(value: Any) -> list[str]:
    """把 ``jobTags`` 规整成非空字符串列表."""
    if isinstance(value, list):
        out: list[str] = []
        for item in value:
            text = _as_str(item).strip()
            if text:
                out.append(text)
        return out
    return []


def _split_area(area: str) -> tuple[str, str]:
    """拆分 ``'上海·浦东新区'`` 为 ``('上海', '浦东新区')``."""
    if not area:
        return "", ""
    if "·" in area:
        city, _, district = area.partition("·")
        return city.strip(), district.strip()
    return area.strip(), ""


def _hr_status(item: dict[str, Any]) -> str:
    """把 HR 在线/回复标签归一成可打分的文字; 无信号返回空串."""
    raw_online = item.get("hrIsOnline")
    if raw_online is True or item.get("isOnline") is True:
        return "在线"
    # 兼容文字形态 (如 '在线' / '3日内活跃'), 忽略布尔字符串
    if isinstance(raw_online, str):
        text = raw_online.strip()
        if text and text.lower() not in ("true", "false", "0", "1"):
            return text
    labels = item.get("hrLabels") or item.get("onlineHrLabelList") or []
    if isinstance(labels, list):
        texts = [_as_str(x).strip() for x in labels if _as_str(x).strip()]
        if texts:
            return " ".join(texts)
    return ""


def item_to_job_raw(item: dict[str, Any]) -> JobRaw:
    """把 recommend 接口的一条 item 映射成 :class:`JobRaw`."""
    job_id = _as_str(item.get("jobId"))
    city, district = _split_area(_as_str(item.get("jobAreaString")))
    company = _as_str(item.get("companyName")) or _as_str(
        item.get("fullCompanyName")
    )
    return JobRaw(
        platform="job51",
        job_id=job_id,
        title=_as_str(item.get("jobName")),
        company=company,
        salary_text=_as_str(item.get("provideSalaryString")),
        city=city,
        district=district,
        experience=_as_str(item.get("workYearString")),
        degree=_as_str(item.get("degreeString")),
        tags=_as_tags(item.get("jobTags")),
        hr_id=_as_str(item.get("hrUid")),
        hr_name=_as_str(item.get("hrName")),
        hr_active=_hr_status(item),
        company_size=_as_str(item.get("companySizeString")),
        industry=_as_str(item.get("industryType1Str")),
        published_at=_as_str(item.get("issueDateString")),
        url=JOB_URL_TEMPLATE.format(job_id=job_id) if job_id else "",
        raw=dict(item),
    )


class Job51Adapter(PlatformAdapter):
    """51job 适配器 (推荐/搜索 + HR 名片)."""

    platform = "job51"

    def __init__(
        self,
        credential: dict[str, Any] | None = None,
        client: httpx.Client | None = None,
        *,
        intention_id: int | None = None,
        **kwargs: Any,
    ) -> None:
        """初始化.

        :param intention_id: recommend 接口所需意向 id; 未传时读取
            ``credential['intention_id']``, 仍无则用 ``0``.
        """
        super().__init__(credential, client, **kwargs)
        raw_intention = (
            intention_id
            if intention_id is not None
            else self.credential.get("intention_id")
        )
        try:
            self.intention_id = int(raw_intention) if raw_intention is not None else 0
        except (TypeError, ValueError):
            self.intention_id = 0

    # ------------------------------------------------------------------
    def default_headers(self) -> dict[str, str]:
        return {
            "User-Agent": DEFAULT_USER_AGENT,
            "Referer": REFERER,
            "Accept": "application/json, text/plain, */*",
        }

    # ------------------------------------------------------------------
    @staticmethod
    def _safe_json(resp: httpx.Response) -> Any:
        """解析 JSON, 失败时返回空 dict."""
        try:
            return resp.json()
        except Exception:  # noqa: BLE001 - 非 JSON 响应统一降级
            return {}

    @staticmethod
    def _extract_items(data: Any) -> list[dict[str, Any]]:
        """从响应体里取出 ``resultbody.jobList.items``."""
        if not isinstance(data, dict):
            return []
        body = data.get("resultbody")
        if not isinstance(body, dict):
            return []
        job_list = body.get("jobList")
        if isinstance(job_list, dict):
            items = job_list.get("items") or []
        elif isinstance(job_list, list):
            items = job_list
        else:
            items = []
        if not isinstance(items, list):
            return []
        return [it for it in items if isinstance(it, dict)]

    # ------------------------------------------------------------------
    def search(
        self,
        keyword: str,
        city: str = "",
        page: int = 1,
        page_size: int = 50,
    ) -> list[JobRaw]:
        """调用 recommend 接口拉取一页职位."""
        params: dict[str, Any] = {
            "api_key": API_KEY,
            "timestamp": int(time.time()),
            "intentionId": self.intention_id,
            "pageSize": int(page_size),
            "pageNum": int(page),
            "type": "recommend",
        }
        if keyword:
            params["keyword"] = keyword
        if city:
            params["city"] = city

        resp = self._signed_get(RECOMMEND_URL, params)
        data = self._safe_json(resp)
        return [item_to_job_raw(it) for it in self._extract_items(data)]

    # ------------------------------------------------------------------
    def _signed_get(self, url: str, params: dict[str, Any]) -> httpx.Response:
        """带站点签名的 GET: ``sign = HMAC-SHA256(路径?查询串)`` 放进请求头.

        查询串由本方法自己拼好并参与签名, 保证签名与实际发出的请求一致.
        HTTP 4xx/5xx 一律抛 :class:`AdapterError`, 不再静默当成"没有数据".
        """
        # 延迟导入, 避免 accounts 与 adapters 两个包互相导入
        from ..accounts.platforms import job51_sign

        full_url = url + "?" + urlencode(params)
        parsed = urlparse(full_url)
        path_query = parsed.path + "?" + parsed.query
        resp = self.get(full_url, headers=job51_sign(path_query))
        if resp.status_code >= 400:
            data = self._safe_json(resp)
            code = data.get("status") if isinstance(data, dict) else None
            message = data.get("message") if isinstance(data, dict) else None
            raise AdapterError(
                f"job51 请求失败: HTTP {resp.status_code}, "
                f"status={code}, message={message}"
            )
        return resp

    # ------------------------------------------------------------------
    def hr_card(self, hr_uid: str, job_id: str = "") -> dict[str, Any]:
        """抓取 HR 名片, 返回 ``hrInfoVO`` 字典 (失败返回空 dict)."""
        url = HR_CARD_URL.format(hr_uid=hr_uid)
        params = {
            "api_key": API_KEY,
            "timestamp": int(time.time()),
            "schemeFrom": "pc_myjobhr_app",
            "jobId": job_id,
        }
        resp = self._signed_get(url, params)
        data = self._safe_json(resp)
        if not isinstance(data, dict):
            return {}
        body = data.get("resultbody")
        if not isinstance(body, dict):
            return {}
        info = body.get("hrInfoVO")
        return info if isinstance(info, dict) else {}

    # ------------------------------------------------------------------
    def session_check(self) -> bool:
        """noauth 接口无需会话, 恒为可用."""
        return True
