"""FastAPI 看板后端.

对外只暴露一个工厂函数 :func:`create_app`, 便于测试注入临时数据库与 LLM 函数::

    from jobhunt.web import create_app
    app = create_app("test.db", llm_chat=fake_chat)

设计要点:

* 每个请求独立打开 / 关闭一条 SQLite 连接 (``db.connect`` 会确保建表);
* 岗位列表按综合分 (``match.scoring.score_job``) 过滤并排序;
* 账号接口只回传状态字段, 绝不回传 ``cred_blob``;
* 简历生成默认走 :mod:`jobhunt.resume` 模块, LLM 调用可通过
  ``llm_chat`` 参数注入 (测试时不联网).
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Generator, Sequence

import httpx
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .. import db, vault
from ..accounts import importer as acct_importer
from ..accounts import keepalive as acct_keepalive
from ..accounts import platforms as acct_platforms
from ..accounts import store as acct_store
from ..config import load_config
from ..match.scoring import score_job
from ..models import Intent, Job, Profile
from ..resume.builder import build_resume

#: 可注入的 LLM 调用签名, 与 ``resume.builder.ChatFn`` 一致
ChatFn = Callable[[list[dict[str, str]]], str]

#: 单页看板所在目录
_STATIC_DIR = Path(__file__).resolve().parent / "static"

#: 允许在局部更新里出现的字段, 防止 SQL 拼接注入
_SKILL_FIELDS = ("skill", "level", "years", "evidence")
_ITEM_FIELDS = ("kind", "title", "body", "skills_json", "start", "end")
_INTENT_FIELDS = ("keyword", "city", "salary_min", "degree", "exclude_companies_json")

#: 岗位列表里回传的字段 (不含 raw / jd_text, 避免响应过大)
_JOB_LIST_FIELDS = (
    "platform",
    "job_id",
    "title",
    "company",
    "salary_text",
    "salary_min",
    "salary_max",
    "city",
    "district",
    "experience",
    "degree",
    "tags",
    "hr_name",
    "hr_active",
    "company_size",
    "industry",
    "published_at",
    "url",
    "first_seen",
    "last_seen",
    "status",
)

_LOGIN_SECRET_KEYS = frozenset({
    "credential", "cookies", "cookie", "set-cookie", "cred_blob",
    "headers", "authorization", "password", "token", "user-token",
    "usertoken", "at", "rt", "zp_token", "wt2", "__zp_stoken__",
})


# ---------------------------------------------------------------------------
# 请求体模型
# ---------------------------------------------------------------------------


class SkillIn(BaseModel):
    """新增 / 更新技能条目的请求体."""

    skill: str = Field(min_length=1)
    level: str = ""
    years: float | None = None
    evidence: str = ""


class SkillPatch(BaseModel):
    """局部更新技能条目 (未传字段保持不变)."""

    skill: str | None = None
    level: str | None = None
    years: float | None = None
    evidence: str | None = None


class ItemIn(BaseModel):
    """新增经历条目的请求体."""

    kind: str = "project"
    title: str = ""
    body: str = ""
    skills: list[str] = Field(default_factory=list)
    start: str = ""
    end: str = ""


class ItemPatch(BaseModel):
    """局部更新经历条目."""

    kind: str | None = None
    title: str | None = None
    body: str | None = None
    skills: list[str] | None = None
    start: str | None = None
    end: str | None = None


class IntentIn(BaseModel):
    """新增求职意向的请求体."""

    keyword: str = ""
    city: str = ""
    salary_min: int | None = None
    degree: str = ""
    exclude_companies: list[str] = Field(default_factory=list)


class IntentPatch(BaseModel):
    """局部更新求职意向."""

    keyword: str | None = None
    city: str | None = None
    salary_min: int | None = None
    degree: str | None = None
    exclude_companies: list[str] | None = None


class ResumeIn(BaseModel):
    """简历生成请求体."""

    platform: str
    job_id: str
    use_llm: bool = False
    max_items: int = Field(default=6, ge=0, le=50)
    title: str = "个人简历"


class AccountImportIn(BaseModel):
    """导入登录态的请求体 (Cookie 串或请求头字典, 二选一)."""

    platform: str = Field(min_length=1)
    alias: str = ""
    cookie: str = ""
    headers: dict[str, str] = Field(default_factory=dict)
    ua: str = ""
    proxy: str = ""
    tags: list[str] = Field(default_factory=list)
    daily_quota: dict[str, int] = Field(default_factory=dict)
    login_method: str = "import"


class AccountPatch(BaseModel):
    """账号局部更新 (未传字段保持不变)."""

    alias: str | None = None
    daily_quota: dict[str, int] | None = None
    proxy: str | None = None
    tags: list[str] | None = None
    ua: str | None = None
    note: str | None = None


#: 账号响应里允许出现的字段 (绝不含 cred_blob / 凭证值)
_ACCOUNT_PUBLIC_FIELDS = (
    "id",
    "platform",
    "alias",
    "status",
    "health_score",
    "daily_quota",
    "used_today",
    "last_ok",
    "last_check",
    "expires_hint",
    "login_method",
    "tags",
    "proxy",
    "ua",
    "has_credential",
)


# ---------------------------------------------------------------------------
# 依赖
# ---------------------------------------------------------------------------


def _get_conn(request: Request) -> Generator[sqlite3.Connection, None, None]:
    """每个请求一条连接, 请求结束即关闭."""
    conn = db.connect(request.app.state.db_path)
    try:
        yield conn
    finally:
        conn.close()


def _profile_of(conn: sqlite3.Connection) -> Profile:
    """从库里读出完整画像."""
    return Profile(
        skills=db.list_profile_skills(conn),
        items=db.list_profile_items(conn),
    )


def _pick_intent(
    conn: sqlite3.Connection, intent_id: int | None
) -> Intent | None:
    """按 id 取意向; 未指定时取第一条, 都没有则返回 ``None``."""
    if intent_id is not None:
        for intent in db.list_intents(conn):
            if intent.id == intent_id:
                return intent
        raise HTTPException(status_code=404, detail="意向不存在")
    intents = db.list_intents(conn)
    return intents[0] if intents else None


def _job_list_dict(job: Job, scored: dict[str, Any] | None) -> dict[str, Any]:
    """把职位压成列表项."""
    payload = {name: getattr(job, name) for name in _JOB_LIST_FIELDS}
    if scored is not None:
        payload.update(
            {
                "score": scored["score"],
                "hit_skills": scored["hit_skills"],
                "missing_skills": scored["missing_skills"],
                "reasons": scored["reasons"],
            }
        )
    else:
        payload.update(
            {"score": None, "hit_skills": [], "missing_skills": [], "reasons": []}
        )
    return payload


def _job_detail_dict(job: Job, scored: dict[str, Any] | None) -> dict[str, Any]:
    """详情 = 列表字段 + JD 原文 + 平台原始 JSON."""
    payload = _job_list_dict(job, scored)
    payload["jd_text"] = job.jd_text
    payload["raw"] = job.raw
    payload["fingerprint"] = job.fingerprint
    return payload


def _apply_patch(
    conn: sqlite3.Connection,
    table: str,
    row_id: int,
    values: dict[str, Any],
    allowed: Sequence[str],
) -> bool:
    """按白名单字段做局部更新, 返回是否命中记录."""
    sets: list[str] = []
    params: list[Any] = []
    for field in allowed:
        if field in values:
            sets.append(f"{field}=?")
            params.append(values[field])
    if not sets:
        return True
    params.append(row_id)
    cur = conn.execute(
        f"UPDATE {table} SET {', '.join(sets)} WHERE id=?", params
    )
    conn.commit()
    return cur.rowcount > 0


# ---------------------------------------------------------------------------
# 工厂
# ---------------------------------------------------------------------------


#: 访问口令的环境变量名
ACCESS_PASSWORD_ENV = "JH_WEB_PASSWORD"
#: 访问用户名的环境变量名 (留空则用户名任意)
ACCESS_USER_ENV = "JH_WEB_USER"


def _default_db_path() -> str:
    """未显式指定数据库时的回退: 环境变量 ``JOBHUNT_DB`` -> ``config.toml``."""
    env = os.environ.get("JOBHUNT_DB")
    if env:
        return env
    return load_config().db_path


def create_app(
    db_path: str | Path | None = None,
    *,
    llm_chat: ChatFn | None = None,
    heartbeat_client: httpx.Client | None = None,
    vault_key: str | bytes | None = None,
    access_code: str | None = None,
    access_user: str | None = None,
    login_flow_factory: Callable[[str], Any] | None = None,
    browser_login_manager: Any | None = None,
) -> FastAPI:
    """构造 FastAPI 应用.

    :param db_path: SQLite 文件路径 (测试传临时文件); ``None`` 时读环境变量
        ``JOBHUNT_DB``, 再回退到 ``config.toml`` 的 ``db_path``.
    :param llm_chat: 可注入的 LLM 调用函数; ``None`` 时简历模块使用默认实现.
    :param heartbeat_client: 可注入的心跳 HTTP 客户端 (测试用 MockTransport);
        ``None`` 时每次心跳临时新建客户端.
    :param vault_key: 可注入的 Fernet 密钥; ``None`` 时读环境变量 ``JH_KEY``.
    :param access_code: 访问口令; ``None`` 时读环境变量 ``JH_WEB_PASSWORD``.
        非空则除 ``/healthz`` 外所有路由都要 HTTP Basic 认证 (用户名任意,
        口令须一致); 为空则不设保护 (仅限本机使用).
    """
    app = FastAPI(title="JobHunting 看板", version="0.1.0")
    app.state.db_path = str(db_path) if db_path is not None else _default_db_path()
    app.state.llm_chat = llm_chat
    app.state.heartbeat_client = heartbeat_client
    app.state.vault_key = vault_key
    app.state.login_flow_factory = login_flow_factory
    app.state.browser_login_manager = browser_login_manager
    app.state.browser_login_metadata = {}
    # challenge_id -> flow + metadata. Challenges are short-lived and stay in process memory.
    app.state.login_challenges = {}
    app.state.login_registry_lock = threading.RLock()
    app.state.login_sms_requests = {}
    #: 全局"一键暂停所有自动动作"开关 (进程内状态)
    app.state.account_pause = {"paused": False, "reason": ""}

    # -- 访问口令 (公网部署必须设置) --------------------------------------
    code = access_code if access_code is not None else os.environ.get(ACCESS_PASSWORD_ENV, "")
    expected_user = access_user if access_user is not None else os.environ.get(ACCESS_USER_ENV, "")
    app.state.access_code_enabled = bool(code)

    if code:

        @app.middleware("http")
        async def require_code(request: Request, call_next: Any) -> Any:
            """除健康检查外, 所有请求都要带正确口令."""
            if request.url.path == "/healthz":
                return await call_next(request)
            header = request.headers.get("authorization", "")
            if header.lower().startswith("basic "):
                try:
                    decoded = base64.b64decode(header[6:].strip()).decode("utf-8")
                except Exception:  # noqa: BLE001 - 任何解码失败都当作未认证
                    decoded = ""
                given_user, _, supplied = decoded.partition(":")
                user_ok = not expected_user or secrets.compare_digest(
                    given_user.encode(), expected_user.encode()
                )
                code_ok = secrets.compare_digest(supplied.encode(), code.encode())
                if user_ok and code_ok:
                    return await call_next(request)
            return Response(
                content="需要访问口令",
                status_code=401,
                media_type="text/plain; charset=utf-8",
                headers={"WWW-Authenticate": 'Basic realm="JobHunting"'},
            )

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        """健康检查 (不需要口令, 不读库, 不含任何数据)."""
        return {"status": "ok"}

    # 启动时确保表存在 (空库也能直接看板)
    conn = db.connect(app.state.db_path)
    acct_store.init_account_tables(conn)
    conn.close()

    @app.on_event("shutdown")
    def _close_browser_login_sessions() -> None:
        manager = app.state.browser_login_manager
        if manager is not None:
            try:
                manager.close_all()
            except Exception:
                pass

    # -- 静态页面 ---------------------------------------------------------

    @app.get("/", include_in_schema=False)
    def index() -> Any:
        """返回单页看板."""
        page = _STATIC_DIR / "index.html"
        if not page.exists():
            return HTMLResponse("<h1>JobHunting</h1><p>缺少 static/index.html</p>")
        return FileResponse(str(page), media_type="text/html; charset=utf-8")

    # -- 岗位 -------------------------------------------------------------

    @app.get("/api/jobs")
    def list_jobs(
        conn: sqlite3.Connection = Depends(_get_conn),
        city: str | None = None,
        keyword: str | None = None,
        salary_min: int | None = None,
        min_score: float | None = Query(default=None, ge=0, le=100),
        intent_id: int | None = None,
        experience_years: float | None = None,
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        """按综合分过滤排序的岗位列表."""
        profile = _profile_of(conn)
        intent = _pick_intent(conn, intent_id)

        jobs = db.query_jobs(
            conn,
            city=city,
            keyword=keyword,
            salary_min=salary_min,
            limit=10_000,
            offset=0,
        )
        scored_rows: list[tuple[Job, dict[str, Any]]] = []
        for job in jobs:
            scored = score_job(
                job, profile, intent, experience_years=experience_years
            )
            if min_score is not None and scored["score"] < min_score:
                continue
            scored_rows.append((job, scored))

        # 稳定排序: 同分时保留 db.query_jobs 的 last_seen DESC 顺序
        scored_rows.sort(key=lambda row: row[1]["score"], reverse=True)

        total = len(scored_rows)
        window = scored_rows[offset : offset + limit]
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "intent_id": intent.id if intent is not None else None,
            "items": [_job_list_dict(job, scored) for job, scored in window],
        }

    @app.get("/api/jobs/{platform}/{job_id}")
    def get_job(
        platform: str,
        job_id: str,
        conn: sqlite3.Connection = Depends(_get_conn),
        intent_id: int | None = None,
        experience_years: float | None = None,
    ) -> dict[str, Any]:
        """单条职位详情 (含 JD 原文与平台原始 JSON)."""
        job = db.get_job(conn, platform, job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="职位不存在")
        scored = score_job(
            job,
            _profile_of(conn),
            _pick_intent(conn, intent_id),
            experience_years=experience_years,
        )
        payload = _job_detail_dict(job, scored)
        # 判断层: 风险 / 薪资核对 / JD 解读 / 变更, 异常时降级为 None
        try:
            from ..judge.analyze import analyze_job
            from ..judge.snapshots import init_judge_tables

            init_judge_tables(conn)
            payload["analysis"] = analyze_job(
                conn, job, _profile_of(conn), _pick_intent(conn, intent_id)
            )
        except Exception as exc:  # noqa: BLE001
            payload["analysis"] = None
            payload["analysis_error"] = str(exc)[:200]
        return payload

    # -- 画像 -------------------------------------------------------------

    @app.get("/api/profile")
    def get_profile(
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """完整画像: 技能 + 经历."""
        profile = _profile_of(conn)
        return {
            "skills": [s.model_dump() for s in profile.skills],
            "items": [i.model_dump() for i in profile.items],
        }

    @app.post("/api/profile/skills", status_code=201)
    def add_skill(
        payload: SkillIn,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """新增技能."""
        skill_id = db.add_profile_skill(
            conn,
            skill=payload.skill,
            level=payload.level,
            years=payload.years,
            evidence=payload.evidence,
        )
        return db.get_profile_skill(conn, skill_id).model_dump()

    @app.put("/api/profile/skills/{skill_id}")
    def update_skill(
        skill_id: int,
        payload: SkillPatch,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """局部更新技能."""
        if db.get_profile_skill(conn, skill_id) is None:
            raise HTTPException(status_code=404, detail="技能不存在")
        values = payload.model_dump(exclude_unset=True)
        if values.get("skill") is not None and not str(values["skill"]).strip():
            raise HTTPException(status_code=422, detail="技能名不能为空")
        _apply_patch(
            conn, "profile_skills", skill_id, values, _SKILL_FIELDS
        )
        return db.get_profile_skill(conn, skill_id).model_dump()

    @app.delete("/api/profile/skills/{skill_id}", status_code=204)
    def delete_skill(
        skill_id: int,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> None:
        """删除技能."""
        if db.get_profile_skill(conn, skill_id) is None:
            raise HTTPException(status_code=404, detail="技能不存在")
        db.delete_profile_skill(conn, skill_id)

    @app.post("/api/profile/items", status_code=201)
    def add_item(
        payload: ItemIn,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """新增经历条目."""
        if payload.kind not in ("project", "work", "edu"):
            raise HTTPException(status_code=422, detail="kind 只能是 project/work/edu")
        item_id = db.add_profile_item(
            conn,
            kind=payload.kind,
            title=payload.title,
            body=payload.body,
            skills=payload.skills,
            start=payload.start,
            end=payload.end,
        )
        return db.get_profile_item(conn, item_id).model_dump()

    @app.put("/api/profile/items/{item_id}")
    def update_item(
        item_id: int,
        payload: ItemPatch,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """局部更新经历条目."""
        if db.get_profile_item(conn, item_id) is None:
            raise HTTPException(status_code=404, detail="经历不存在")
        values = payload.model_dump(exclude_unset=True)
        if "kind" in values and values["kind"] not in ("project", "work", "edu"):
            raise HTTPException(status_code=422, detail="kind 只能是 project/work/edu")
        if "skills" in values:
            values["skills_json"] = json.dumps(
                values.pop("skills") or [], ensure_ascii=False
            )
        _apply_patch(conn, "profile_items", item_id, values, _ITEM_FIELDS)
        return db.get_profile_item(conn, item_id).model_dump()

    @app.delete("/api/profile/items/{item_id}", status_code=204)
    def delete_item(
        item_id: int,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> None:
        """删除经历条目."""
        if db.get_profile_item(conn, item_id) is None:
            raise HTTPException(status_code=404, detail="经历不存在")
        db.delete_profile_item(conn, item_id)

    # -- 意向 -------------------------------------------------------------

    @app.get("/api/intents")
    def list_intents(
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """全部求职意向."""
        return {"items": [i.model_dump() for i in db.list_intents(conn)]}

    @app.post("/api/intents", status_code=201)
    def add_intent(
        payload: IntentIn,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """新增求职意向."""
        intent_id = db.add_intent(
            conn,
            keyword=payload.keyword,
            city=payload.city,
            salary_min=payload.salary_min,
            degree=payload.degree,
            exclude_companies=payload.exclude_companies,
        )
        for intent in db.list_intents(conn):
            if intent.id == intent_id:
                return intent.model_dump()
        raise HTTPException(status_code=500, detail="意向写入失败")

    @app.put("/api/intents/{intent_id}")
    def update_intent(
        intent_id: int,
        payload: IntentPatch,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """局部更新求职意向."""
        existing = [i for i in db.list_intents(conn) if i.id == intent_id]
        if not existing:
            raise HTTPException(status_code=404, detail="意向不存在")
        values = payload.model_dump(exclude_unset=True)
        if "exclude_companies" in values:
            values["exclude_companies_json"] = json.dumps(
                values.pop("exclude_companies") or [], ensure_ascii=False
            )
        _apply_patch(conn, "intents", intent_id, values, _INTENT_FIELDS)
        for intent in db.list_intents(conn):
            if intent.id == intent_id:
                return intent.model_dump()
        raise HTTPException(status_code=500, detail="意向读取失败")

    @app.delete("/api/intents/{intent_id}", status_code=204)
    def delete_intent(
        intent_id: int,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> None:
        """删除求职意向."""
        if not any(i.id == intent_id for i in db.list_intents(conn)):
            raise HTTPException(status_code=404, detail="意向不存在")
        db.delete_intent(conn, intent_id)

    # -- 简历 -------------------------------------------------------------

    @app.post("/api/resume")
    def make_resume(
        payload: ResumeIn,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """为指定岗位生成 Markdown 简历并落一条版本记录."""
        job = db.get_job(conn, payload.platform, payload.job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="职位不存在")

        profile = _profile_of(conn)
        result = build_resume(
            profile,
            job,
            llm_chat=app.state.llm_chat,
            use_llm=payload.use_llm,
            max_items=payload.max_items,
            title=payload.title,
        )

        version_id = db.add_resume_version(
            conn,
            platform=payload.platform,
            job_id=payload.job_id,
            path="",
            md_text=result.markdown,
        )

        return {
            "version_id": version_id,
            "platform": payload.platform,
            "job_id": payload.job_id,
            "markdown": result.markdown,
            "used_llm": result.used_llm,
            "fallback_reason": result.fallback_reason,
            "item_ids": [i.id for i in result.items],
        }

    @app.get("/api/resume/versions")
    def list_versions(
        conn: sqlite3.Connection = Depends(_get_conn),
        platform: str | None = None,
        job_id: str | None = None,
    ) -> dict[str, Any]:
        """简历版本列表."""
        rows = db.list_resume_versions(conn, platform=platform, job_id=job_id)
        return {"items": rows}

    # -- 账号 -------------------------------------------------------------

    def _vault_key() -> str | bytes:
        """取加密密钥: 注入值优先, 否则读环境变量 ``JH_KEY``."""
        key = app.state.vault_key
        if key is None:
            key = os.environ.get(vault.ENV_KEY)
        if not key:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"缺少加密密钥: 请先设置环境变量 {vault.ENV_KEY}"
                    " (可用 `python -c \"from jobhunt import vault;"
                    " print(vault.generate_key())\"` 生成)"
                ),
            )
        return key

    def _account_public(account: Any) -> dict[str, Any]:
        """把账号压成响应字段 (只含状态元数据, 绝不含凭证)."""
        data = account.public()
        payload = {name: data.get(name) for name in _ACCOUNT_PUBLIC_FIELDS}
        payload["note"] = getattr(account, "note", "")
        payload["remaining"] = data.get("remaining", {})
        return payload

    def _load_or_404(conn: sqlite3.Connection, account_id: int) -> Any:
        account = acct_store.get_account(conn, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="账号不存在")
        return account

    def _make_login_flow(platform: str) -> Any:
        """Create a platform protocol login flow; the factory is injectable in tests."""
        factory = app.state.login_flow_factory
        if factory is not None:
            return factory(platform)
        from ..accounts.login import get_login_flow

        return get_login_flow(platform)

    def _prune_login_challenges() -> None:
        """Dispose expired protocol challenges and bound in-memory resources."""
        with app.state.login_registry_lock:
            for cid, state in list(app.state.login_challenges.items()):
                if time.time() >= state.get("deadline", 0):
                    app.state.login_challenges.pop(cid, None)
                    try:
                        state["flow"].close()
                    except Exception:
                        pass

    def _check_login_sms_limit(platform: str, params: dict[str, Any]) -> None:
        """Apply cooldown across separate login flows without retaining phone text."""
        import hashlib

        identity = str(params.get("mobile") or params.get("tel") or params.get("encryptedAccount") or "")
        digest = hashlib.sha256((platform + ":" + identity).encode()).hexdigest()
        now = time.time()
        with app.state.login_registry_lock:
            for k, values in list(app.state.login_sms_requests.items()):
                kept = [value for value in values if now - value < 86400]
                if kept:
                    app.state.login_sms_requests[k] = kept
                else:
                    app.state.login_sms_requests.pop(k, None)
            history = app.state.login_sms_requests.get(digest, [])
            if history and now - history[-1] < 60:
                raise HTTPException(status_code=429, detail="短信请求冷却中，请一分钟后重试")
            if len(history) >= 10:
                raise HTTPException(status_code=429, detail="今日短信请求已达上限")
            app.state.login_sms_requests[digest] = history + [now]

    def _check_login_credential(platform: str, credential: dict[str, Any]) -> tuple[dict[str, Any], Any]:
        """Validate a captured session in an isolated temporary DB before saving an account."""
        key = _vault_key()
        vault.get_fernet(key)
        probe = db.connect(":memory:")
        try:
            aid = acct_store.add_account(probe, platform, credential=credential, key=key)
            result = acct_keepalive.run_heartbeat(
                probe, aid, client=app.state.heartbeat_client, key=key, timeout=15,
            )
            refreshed = acct_store.load_credential(probe, aid, key=key) or credential
            return refreshed, result
        finally:
            probe.close()

    def _save_login_account(
        conn: sqlite3.Connection, platform: str, alias: str, method: str,
        credential: dict[str, Any], heartbeat: Any, account_id: int | None = None,
    ) -> dict[str, Any]:
        """Save or reauthenticate an account after a real logged-in heartbeat succeeds."""
        key = _vault_key()
        if account_id is None:
            account_id = acct_store.add_account(
                conn, platform, alias or (platform + " account"), credential=credential,
                key=key, ua=str(credential.get("ua") or ""), login_method=method,
            )
        else:
            existing = _load_or_404(conn, account_id)
            if existing.platform != platform:
                raise ValueError("登录平台不匹配")
            acct_store.save_credential(conn, account_id, credential, key=key)
            acct_store.update_account(conn, account_id, login_method=method)
        now = datetime.now(timezone.utc).isoformat()
        acct_store.update_account(conn, account_id, status="active", last_ok=now, last_check=now, health_score=100.0)
        acct_store.add_event(conn, account_id, "login", "平台登录成功，登录态已加密托管")
        acct_store.log_keepalive(conn, account_id, layer="L1", ok=True, http_status=heartbeat.http_status, note="登录后校验通过")
        return _account_public(_load_or_404(conn, account_id))

    def _challenge_public(challenge: Any) -> dict[str, Any]:
        """Serialize a challenge, converting image bytes to a browser-renderable data URL."""
        import base64 as _base64

        def safe(value: Any, key: str = "") -> Any:
            if isinstance(value, bytes):
                return "data:image/png;base64," + _base64.b64encode(value).decode("ascii")
            if isinstance(value, dict):
                return {str(k): safe(v, str(k)) for k, v in value.items() if str(k).lower() not in _LOGIN_SECRET_KEYS}
            if isinstance(value, (list, tuple)):
                return [safe(v, key) for v in value]
            if value is None or isinstance(value, (str, int, float, bool)):
                return value
            return str(value)

        return {
            "challenge_id": challenge.challenge_id,
            "platform": challenge.platform,
            "method": challenge.method,
            "status": challenge.status,
            "message": challenge.message,
            "expires_at": challenge.expires_at,
            "data": safe(challenge.payload),
        }

    def _login_status_public(status: Any) -> dict[str, Any]:
        """Persist successful credentials immediately and return a credential-free response."""
        data = dict(status.data or {})
        credential = data.pop("credential", None)
        challenge_info = app.state.login_challenges.get(status.challenge_id)
        if status.status == "success" and credential is None:
            status.status = "failed"
            status.message = "平台未返回可保存的登录态，请重新尝试"
            data = {}
        if status.status == "success" and credential is not None:
            if not acct_importer.has_login_material(credential):
                status.status = "failed"
                status.message = "平台登录成功，但未返回可保存的登录态"
                credential = None
            else:
                state = challenge_info or {}
                conn = state.get("conn")
                # The route passes its request-scoped connection in the challenge metadata.
                if conn is None:
                    status.status = "failed"
                    status.message = "登录态保存失败，请重新登录"
                else:
                    try:
                        platform = status.platform
                        alias = state.get("alias") or (platform + " account")
                        credential, heartbeat = _check_login_credential(platform, credential)
                        if heartbeat.ok:
                            account = _save_login_account(
                                conn, platform, alias, state.get("method") or "protocol",
                                credential, heartbeat, state.get("account_id"),
                            )
                            data = {"account": account}
                            status.message = "登录成功，登录态已加密托管"
                        else:
                            status.status = "failed"
                            status.message = "平台登录态校验未通过，请重新登录"
                            data = {}
                    except Exception:  # Never return vault/database exceptions that may contain inputs.
                        status.status = "failed"
                        status.message = "登录成功，但登录态保存失败，请重试"
                        data = {}
        if status.status in ("success", "failed"):
            state = app.state.login_challenges.pop(status.challenge_id, None)
            if state and state.get("flow") is not None:
                try:
                    state["flow"].close()
                except Exception:
                    pass
        return {
            "status": status.status,
            "challenge_id": status.challenge_id,
            "platform": status.platform,
            "message": status.message,
            "data": _challenge_public_data(data),
        }

    def _challenge_public_data(data: Any) -> Any:
        """Safe JSON projection for login status data."""
        if isinstance(data, dict):
            return {str(k): _challenge_public_data(v) for k, v in data.items() if str(k).lower() not in _LOGIN_SECRET_KEYS}
        if isinstance(data, (list, tuple)):
            return [_challenge_public_data(v) for v in data]
        if isinstance(data, bytes):
            import base64 as _base64
            return "data:image/png;base64," + _base64.b64encode(data).decode("ascii")
        if data is None or isinstance(data, (str, int, float, bool)):
            return data
        return str(data)

    @app.get("/api/accounts/login-methods/{platform}")
    def account_login_methods(platform: str) -> dict[str, Any]:
        """List protocol login methods and clearly identify incomplete methods."""
        try:
            normalized = acct_platforms.normalize_platform(platform)
            flow = _make_login_flow(normalized)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="未知平台") from exc
        try:
            methods = [method.model_dump() for method in flow.login_methods()]
            return {"platform": flow.platform, "methods": methods}
        finally:
            flow.close()

    @app.post("/api/accounts/login/start")
    async def start_account_login(request: Request) -> dict[str, Any]:
        """Start a platform login challenge; credentials never enter logs or responses."""
        _vault_key()  # Fail before requesting SMS/captcha if encrypted persistence is not configured.
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="请求格式错误") from None
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="请求格式错误")
        try:
            platform = acct_platforms.normalize_platform(str(body.get("platform") or ""))
        except ValueError:
            raise HTTPException(status_code=400, detail="未知平台") from None
        if platform not in acct_platforms.PLATFORMS:
            raise HTTPException(status_code=400, detail="未知平台")
        method = str(body.get("method") or "")
        params = body.get("params") or {}
        alias = str(body.get("alias") or "").strip()
        _prune_login_challenges()
        if len(app.state.login_challenges) >= 20:
            raise HTTPException(status_code=429, detail="正在处理的登录过多，请稍后重试")
        if not isinstance(params, dict) or not method:
            raise HTTPException(status_code=400, detail="登录方式或参数无效")
        flow = None
        try:
            flow = _make_login_flow(platform)
            choices = {m.kind: m for m in flow.login_methods()}
            choice = choices.get(method)
            if choice is None or not choice.implemented or method == "import":
                flow.close()
                raise HTTPException(status_code=400, detail="该登录方式尚未完成，请选择已启用方式")
            if method == "sms":
                _check_login_sms_limit(platform, params)
            challenge = await run_in_threadpool(flow.login_start, method, params)
        except HTTPException:
            if flow is not None:
                flow.close()
            raise
        except NotImplementedError:
            if flow is not None:
                flow.close()
            raise HTTPException(status_code=501, detail="该登录步骤尚未完成") from None
        except Exception:
            try:
                if flow is not None:
                    flow.close()
            except Exception:
                pass
            raise HTTPException(status_code=400, detail="登录请求失败，请检查登录参数或稍后重试") from None
        if challenge.status == "success":
            # Login starts should not finish a session; persist only through submit/poll.
            flow.close()
            raise HTTPException(status_code=400, detail="登录流程返回状态无效，请重试")
        if challenge.status == "failed":
            flow.close()
            return _challenge_public(challenge)
        app.state.login_challenges[challenge.challenge_id] = {
            "flow": flow,
            "platform": platform,
            "method": method,
            "alias": alias,
            "deadline": time.time() + 600,
        }
        return _challenge_public(challenge)

    async def _advance_login(request: Request, challenge_id: str, operation: str) -> dict[str, Any]:
        _prune_login_challenges()
        state = app.state.login_challenges.get(challenge_id)
        if state is None:
            raise HTTPException(status_code=404, detail="登录挑战不存在或已结束")
        try:
            body = await request.json() if operation == "submit" else {}
        except Exception:
            raise HTTPException(status_code=400, detail="请求格式错误") from None
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="请求格式错误")
        flow = state["flow"]
        try:
            if operation == "submit":
                result = await run_in_threadpool(flow.login_submit, challenge_id, body)
            else:
                result = await run_in_threadpool(flow.login_poll, challenge_id)
        except NotImplementedError:
            state = app.state.login_challenges.pop(challenge_id, None)
            if state and state.get("flow") is not None:
                state["flow"].close()
            raise HTTPException(status_code=501, detail="该登录后续步骤尚未完成") from None
        except ValueError:
            raise HTTPException(status_code=400, detail="登录输入无效或挑战已过期") from None
        except Exception:
            raise HTTPException(status_code=400, detail="登录请求失败，请重试") from None
        # Attach request-scoped DB only for the immediate success persistence operation.
        def finish() -> dict[str, Any]:
            state["conn"] = db.connect(app.state.db_path)
            try:
                return _login_status_public(result)
            finally:
                conn = state.pop("conn", None)
                if conn is not None:
                    conn.close()
        try:
            return await run_in_threadpool(finish)
        except Exception:
            raise HTTPException(status_code=400, detail="登录态保存失败，请重试") from None

    @app.post("/api/accounts/login/{challenge_id}/submit")
    async def submit_account_login(challenge_id: str, request: Request) -> dict[str, Any]:
        return await _advance_login(request, challenge_id, "submit")

    @app.post("/api/accounts/login/{challenge_id}/poll")
    async def poll_account_login(challenge_id: str, request: Request) -> dict[str, Any]:
        return await _advance_login(request, challenge_id, "poll")

    def _browser_manager() -> Any:
        """Lazily create the local Obscura client manager; it never starts a browser binary."""
        manager = app.state.browser_login_manager
        if manager is None:
            try:
                from ..accounts.browser_login import BrowserLoginManager

                manager = BrowserLoginManager()
                app.state.browser_login_manager = manager
            except Exception:
                raise HTTPException(status_code=503, detail="Obscura 登录引擎未配置") from None
        return manager

    @app.get("/api/accounts/browser-login/health")
    def browser_login_health() -> dict[str, Any]:
        """Report whether the local Obscura CDP endpoint is reachable."""
        try:
            return _browser_manager().health()
        except HTTPException:
            return {"available": False, "engine": "obscura"}

    @app.post("/api/accounts/browser-login/start")
    async def start_browser_login(request: Request) -> dict[str, Any]:
        _vault_key()
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="请求格式错误") from None
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="请求格式错误")
        try:
            platform = acct_platforms.normalize_platform(str(body.get("platform") or ""))
            alias = str(body.get("alias") or "").strip()
            manager = _browser_manager()
            session = await run_in_threadpool(manager.start, platform)
        except HTTPException:
            raise
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        except Exception:
            raise HTTPException(status_code=503, detail="Obscura 登录会话启动失败") from None
        app.state.browser_login_metadata[session["session_id"]] = {
            "platform": platform,
            "alias": alias,
            "deadline": time.time() + 600,
        }
        return session

    @app.get("/api/accounts/browser-login/{session_id}/snapshot")
    async def browser_login_snapshot(session_id: str) -> dict[str, Any]:
        metadata = app.state.browser_login_metadata.get(session_id)
        if metadata is None or time.time() >= metadata.get("deadline", 0):
            raise HTTPException(status_code=404, detail="登录会话不存在或已过期")
        try:
            return await run_in_threadpool(_browser_manager().snapshot, session_id)
        except KeyError:
            app.state.browser_login_metadata.pop(session_id, None)
            raise HTTPException(status_code=404, detail="登录会话已过期") from None
        except Exception:
            raise HTTPException(status_code=503, detail="获取登录画面失败") from None

    @app.post("/api/accounts/browser-login/{session_id}/interact")
    async def browser_login_interact(session_id: str, request: Request) -> dict[str, Any]:
        if session_id not in app.state.browser_login_metadata:
            raise HTTPException(status_code=404, detail="登录会话不存在或已过期")
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="请求格式错误") from None
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="请求格式错误")
        try:
            return await run_in_threadpool(_browser_manager().interact, session_id, body)
        except ValueError:
            raise HTTPException(status_code=400, detail="浏览器操作参数无效") from None
        except KeyError:
            raise HTTPException(status_code=404, detail="登录会话已过期") from None
        except Exception:
            raise HTTPException(status_code=503, detail="浏览器操作失败") from None

    @app.post("/api/accounts/browser-login/{session_id}/finish")
    async def finish_browser_login(
        session_id: str,
    ) -> dict[str, Any]:
        metadata = app.state.browser_login_metadata.get(session_id)
        if metadata is None or time.time() >= metadata.get("deadline", 0):
            raise HTTPException(status_code=404, detail="登录会话不存在或已过期")
        manager = _browser_manager()
        try:
            credential = await run_in_threadpool(manager.capture, session_id)
            if not acct_importer.has_login_material(credential):
                raise HTTPException(status_code=422, detail="尚未发现可托管的登录态，请先完成平台登录")
            credential, heartbeat = await run_in_threadpool(
                _check_login_credential, metadata["platform"], credential,
            )
            if not heartbeat.ok:
                return {
                    "status": "not_verified",
                    "message": "已提取会话，但平台心跳未确认登录；请继续检查登录页面后重试。",
                    "heartbeat": heartbeat.as_dict(),
                }
            conn = db.connect(app.state.db_path)
            try:
                account = _save_login_account(
                    conn, metadata["platform"], metadata.get("alias", ""),
                    "obscura", credential, heartbeat,
                )
            finally:
                conn.close()
            await run_in_threadpool(manager.close, session_id)
            app.state.browser_login_metadata.pop(session_id, None)
            return {"status": "success", "message": "登录成功，平台会话已加密托管", "account": account,
                    "heartbeat": heartbeat.as_dict()}
        except HTTPException:
            raise
        except KeyError:
            app.state.browser_login_metadata.pop(session_id, None)
            raise HTTPException(status_code=404, detail="登录会话已过期") from None
        except Exception:
            raise HTTPException(status_code=503, detail="提取或校验登录态失败，请确认平台已登录后重试") from None

    @app.post("/api/accounts/browser-login/{session_id}/cancel", status_code=204)
    async def cancel_browser_login(session_id: str) -> Response:
        app.state.browser_login_metadata.pop(session_id, None)
        try:
            await run_in_threadpool(_browser_manager().close, session_id)
        except KeyError:
            pass
        except Exception:
            pass
        return Response(status_code=204)

    @app.get("/api/accounts")
    def list_accounts(
        conn: sqlite3.Connection = Depends(_get_conn),
        platform: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """账号状态列表 (仅状态字段, 不含任何凭证内容)."""
        items = [
            _account_public(account)
            for account in acct_store.list_accounts(
                conn, platform=platform, status=status
            )
        ]
        return {
            "items": items,
            "total": len(items),
            "platforms": list(acct_platforms.PLATFORMS),
            "paused": bool(app.state.account_pause["paused"]),
            "pause_reason": app.state.account_pause["reason"],
        }

    @app.post("/api/accounts", status_code=201)
    def import_account(
        payload: AccountImportIn,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """导入登录态 (Cookie 串 / 请求头字典), 过滤后加密入库."""
        key = _vault_key()
        platform = acct_platforms.normalize_platform(payload.platform)
        try:
            credential = acct_importer.import_credential(
                platform,
                cookie=payload.cookie,
                headers=payload.headers or None,
                ua=payload.ua,
                proxy=payload.proxy,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not acct_importer.has_login_material(credential):
            raise HTTPException(
                status_code=400,
                detail="未识别到该平台的登录字段: 请检查粘贴的 Cookie/Token 是否正确",
            )
        quota = {
            str(k): int(v) for k, v in (payload.daily_quota or {}).items()
        }
        try:
            account_id = acct_store.add_account(
                conn,
                platform,
                payload.alias,
                credential=credential,
                key=key,
                daily_quota=quota or None,
                proxy=payload.proxy,
                tags=payload.tags,
                login_method=payload.login_method or "import",
            )
        except vault.VaultError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        acct_store.add_event(
            conn,
            account_id,
            "login",
            acct_importer.describe(platform, credential),
        )
        account = _load_or_404(conn, account_id)
        data = _account_public(account)
        # 只回传"导入了哪些字段", 不回传任何值
        data["imported_fields"] = acct_importer.redact_credential(credential)
        return data

    @app.post("/api/accounts/{account_id}/heartbeat")
    def heartbeat_account(
        account_id: int,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """立即对单账号执行一次 L1 心跳 (响应不含 Set-Cookie 值)."""
        key = _vault_key()
        _load_or_404(conn, account_id)
        try:
            result = acct_keepalive.run_heartbeat(
                conn,
                account_id,
                client=app.state.heartbeat_client,
                key=key,
            )
        except vault.VaultError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        payload = result.as_dict()
        account = acct_store.get_account(conn, account_id)
        if account is not None:
            payload["account"] = _account_public(account)
        return payload

    @app.post("/api/accounts/{account_id}/pause")
    def pause_account(
        account_id: int,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """停用单账号 (状态置 disabled)."""
        _load_or_404(conn, account_id)
        acct_store.set_status(
            conn, account_id, "disabled", detail="用户停用", event_kind="disabled"
        )
        return _account_public(_load_or_404(conn, account_id))

    @app.post("/api/accounts/{account_id}/resume")
    def resume_account(
        account_id: int,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """恢复单账号 (状态置 active)."""
        _load_or_404(conn, account_id)
        acct_store.set_status(
            conn, account_id, "active", detail="用户恢复", event_kind="login"
        )
        return _account_public(_load_or_404(conn, account_id))

    @app.put("/api/accounts/{account_id}")
    def update_account(
        account_id: int,
        payload: AccountPatch,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """改别名 / 配额 / 代理 / 标签."""
        _load_or_404(conn, account_id)
        values = payload.model_dump(exclude_unset=True)
        fields: dict[str, Any] = {}
        if values.get("alias") is not None:
            fields["alias"] = str(values["alias"])
        if values.get("daily_quota") is not None:
            quota: dict[str, int] = {}
            for purpose, amount in values["daily_quota"].items():
                try:
                    quota[str(purpose)] = max(0, int(amount))
                except (TypeError, ValueError) as exc:
                    raise HTTPException(
                        status_code=422, detail="配额必须是整数"
                    ) from exc
            fields["daily_quota"] = quota
        if values.get("proxy") is not None:
            fields["proxy"] = str(values["proxy"])
        if values.get("tags") is not None:
            fields["tags"] = [str(t) for t in values["tags"]]
        if values.get("ua") is not None:
            fields["ua"] = str(values["ua"])
        if values.get("note") is not None:
            fields["note"] = str(values["note"])
        if fields:
            acct_store.update_account(conn, account_id, **fields)
        return _account_public(_load_or_404(conn, account_id))

    @app.delete("/api/accounts/{account_id}", status_code=204)
    def delete_account(
        account_id: int,
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> None:
        """删除账号及其凭证/日志/事件."""
        _load_or_404(conn, account_id)
        acct_store.delete_account(conn, account_id)

    @app.get("/api/accounts/{account_id}/events")
    def account_events(
        account_id: int,
        conn: sqlite3.Connection = Depends(_get_conn),
        limit: int = Query(default=50, ge=1, le=500),
    ) -> dict[str, Any]:
        """账号事件 (登录/续期/失效/验证码/限流)."""
        _load_or_404(conn, account_id)
        return {"items": acct_store.list_events(conn, account_id, limit=limit)}

    @app.get("/api/accounts/{account_id}/keepalive-log")
    def account_keepalive_log(
        account_id: int,
        conn: sqlite3.Connection = Depends(_get_conn),
        limit: int = Query(default=50, ge=1, le=500),
    ) -> dict[str, Any]:
        """保活时间线 (不含任何 Cookie 值)."""
        _load_or_404(conn, account_id)
        return {"items": acct_store.list_keepalive(conn, account_id, limit=limit)}

    @app.post("/api/accounts/pause-all")
    def pause_all_accounts(
        reason: str = Query(default="", max_length=200),
    ) -> dict[str, Any]:
        """全局一键暂停所有自动动作."""
        app.state.account_pause["paused"] = True
        app.state.account_pause["reason"] = reason or "手动暂停"
        return {
            "paused": True,
            "pause_reason": app.state.account_pause["reason"],
        }

    @app.post("/api/accounts/resume-all")
    def resume_all_accounts() -> dict[str, Any]:
        """恢复所有自动动作."""
        app.state.account_pause["paused"] = False
        app.state.account_pause["reason"] = ""
        return {"paused": False, "pause_reason": ""}

    # -- 统计 -------------------------------------------------------------

    @app.get("/api/stats")
    def stats(
        conn: sqlite3.Connection = Depends(_get_conn),
    ) -> dict[str, Any]:
        """看板统计: 职位 / 画像 / 意向 / 投递 / 简历版本."""
        profile = _profile_of(conn)
        intent = _pick_intent(conn, None)

        active_jobs = db.query_jobs(conn, status="active", limit=10_000)
        all_jobs = db.query_jobs(conn, status=None, limit=10_000)

        by_platform: dict[str, int] = {}
        by_city: dict[str, int] = {}
        score_sum = 0.0
        for job in active_jobs:
            by_platform[job.platform] = by_platform.get(job.platform, 0) + 1
            city = job.city or job.district or "未知"
            by_city[city] = by_city.get(city, 0) + 1
            score_sum += score_job(job, profile, intent)["score"]

        top_cities = sorted(by_city.items(), key=lambda kv: (-kv[1], kv[0]))[:10]

        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "jobs_total": len(all_jobs),
            "jobs_active": len(active_jobs),
            "jobs_by_platform": by_platform,
            "top_cities": [
                {"city": city, "count": count} for city, count in top_cities
            ],
            "avg_score": round(score_sum / len(active_jobs), 1)
            if active_jobs
            else 0.0,
            "profile_skills": len(profile.skills),
            "profile_items": len(profile.items),
            "intents": len(db.list_intents(conn)),
            "accounts": len(acct_store.list_accounts(conn)),
            "applications": len(db.list_applications(conn)),
            "resume_versions": len(db.list_resume_versions(conn)),
        }

    return app
