"""web/app.py 的离线接口测试 (FastAPI TestClient + 临时 sqlite)."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

from jobhunt import db
from jobhunt.models import JobRaw
from jobhunt.web import create_app


@pytest.fixture()
def db_path(tmp_path):
    return str(tmp_path / "web.db")


@pytest.fixture()
def client(db_path):
    app = create_app(db_path)
    with TestClient(app) as c:
        yield c


def _job(**overrides) -> JobRaw:
    base = dict(
        platform="job51",
        job_id="J1",
        title="Python 后端工程师",
        company="示例科技",
        salary_text="8-10K",
        city="上海",
        degree="本科",
        experience="3-5年",
        tags=["Python", "FastAPI"],
        jd_text="负责后端服务开发, 熟悉 Python / FastAPI / SQL。",
        hr_active="在线",
        company_size="100-499人",
        url="https://jobs.51job.com/all/1.html",
    )
    base.update(overrides)
    return JobRaw(**base)


def _seed(db_path: str, jobs: list[JobRaw] | None = None) -> None:
    conn = db.connect(db_path)
    try:
        for job in jobs if jobs is not None else [_job()]:
            db.upsert_job(conn, job)
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 页面
# ---------------------------------------------------------------------------


def test_index_serves_html(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    body = resp.text
    assert "JobHunting" in body
    for tab in ("岗位", "画像", "简历", "账号", "统计"):
        assert tab in body


# ---------------------------------------------------------------------------
# 岗位
# ---------------------------------------------------------------------------


def test_jobs_list_and_score(db_path, client):
    _seed(db_path)
    resp = client.get("/api/jobs")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 1
    item = data["items"][0]
    assert item["title"] == "Python 后端工程师"
    assert item["score"] is not None
    assert 0 <= item["score"] <= 100
    assert "jd_text" not in item


def test_jobs_filters(db_path, client):
    _seed(
        db_path,
        [
            _job(job_id="A", title="Python 后端", city="上海", salary_text="8-10K"),
            _job(job_id="B", title="Java 后端", city="北京", salary_text="20-30K"),
        ],
    )
    assert client.get("/api/jobs", params={"city": "上海"}).json()["total"] == 1
    assert client.get("/api/jobs", params={"keyword": "Java"}).json()["total"] == 1
    assert client.get("/api/jobs", params={"salary_min": 15000}).json()["total"] == 1
    assert client.get("/api/jobs", params={"salary_min": 9000}).json()["total"] == 2

    low = client.get("/api/jobs", params={"min_score": 0}).json()
    assert low["total"] == 2
    high = client.get("/api/jobs", params={"min_score": 100}).json()
    assert high["total"] == 0

    paged = client.get("/api/jobs", params={"limit": 1, "offset": 1}).json()
    assert paged["total"] == 2
    assert len(paged["items"]) == 1


def test_jobs_sorted_by_score(db_path, client):
    conn = db.connect(db_path)
    db.add_profile_skill(conn, skill="Python")
    db.add_profile_skill(conn, skill="FastAPI")
    conn.close()

    _seed(
        db_path,
        [
            _job(job_id="LOW", title="行政助理", jd_text="负责日常行政事务", tags=[]),
            _job(
                job_id="HIGH",
                title="Python 后端",
                jd_text="Python FastAPI 后端开发",
                tags=["Python", "FastAPI"],
            ),
        ],
    )
    items = client.get("/api/jobs").json()["items"]
    assert items[0]["job_id"] == "HIGH"
    assert items[0]["score"] >= items[1]["score"]


def test_job_detail(db_path, client):
    _seed(db_path)
    resp = client.get("/api/jobs/job51/J1")
    assert resp.status_code == 200
    data = resp.json()
    assert data["jd_text"]
    assert data["fingerprint"]
    assert data["raw"] == {}

    assert client.get("/api/jobs/job51/missing").status_code == 404


# ---------------------------------------------------------------------------
# 画像
# ---------------------------------------------------------------------------


def test_profile_skill_crud(client):
    created = client.post(
        "/api/profile/skills",
        json={"skill": "Python", "level": "熟练", "years": 5, "evidence": "5 年"},
    )
    assert created.status_code == 201
    skill = created.json()
    assert skill["id"] > 0
    assert skill["skill"] == "Python"

    updated = client.put(
        f"/api/profile/skills/{skill['id']}", json={"level": "精通"}
    )
    assert updated.status_code == 200
    assert updated.json()["level"] == "精通"
    assert updated.json()["skill"] == "Python"

    profile = client.get("/api/profile").json()
    assert len(profile["skills"]) == 1

    assert client.delete(f"/api/profile/skills/{skill['id']}").status_code == 204
    assert client.get("/api/profile").json()["skills"] == []
    assert client.delete(f"/api/profile/skills/{skill['id']}").status_code == 404


def test_profile_item_crud(client):
    created = client.post(
        "/api/profile/items",
        json={
            "kind": "work",
            "title": "后端工程师",
            "body": "使用 Python 开发服务",
            "skills": ["Python"],
            "start": "2020-01",
            "end": "2024-06",
        },
    )
    assert created.status_code == 201
    item = created.json()
    assert item["kind"] == "work"
    assert item["skills"] == ["Python"]

    patched = client.put(
        f"/api/profile/items/{item['id']}", json={"title": "高级后端工程师"}
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "高级后端工程师"
    assert patched.json()["skills"] == ["Python"]

    bad = client.post("/api/profile/items", json={"kind": "bogus"})
    assert bad.status_code == 422

    assert client.delete(f"/api/profile/items/{item['id']}").status_code == 204
    assert client.get("/api/profile").json()["items"] == []


# ---------------------------------------------------------------------------
# 意向
# ---------------------------------------------------------------------------


def test_intent_crud(db_path, client):
    created = client.post(
        "/api/intents",
        json={
            "keyword": "Python",
            "city": "上海",
            "salary_min": 10000,
            "degree": "本科",
            "exclude_companies": ["外包"],
        },
    )
    assert created.status_code == 201
    intent = created.json()
    assert intent["exclude_companies"] == ["外包"]

    listed = client.get("/api/intents").json()["items"]
    assert len(listed) == 1

    patched = client.put(
        f"/api/intents/{intent['id']}", json={"exclude_companies": ["某公司"]}
    )
    assert patched.status_code == 200
    assert patched.json()["exclude_companies"] == ["某公司"]

    # 意向影响岗位排序/接口回传的 intent_id
    _seed(db_path)
    data = client.get("/api/jobs").json()
    assert data["intent_id"] == intent["id"]

    assert client.delete(f"/api/intents/{intent['id']}").status_code == 204
    assert client.get("/api/intents").json()["items"] == []


# ---------------------------------------------------------------------------
# 简历
# ---------------------------------------------------------------------------


def test_resume_without_llm(db_path, client):
    _seed(db_path)
    conn = db.connect(db_path)
    db.add_profile_skill(conn, skill="Python", level="熟练", years=5)
    db.add_profile_item(
        conn,
        kind="work",
        title="后端工程师",
        body="使用 Python 与 FastAPI 开发订单服务。",
        skills=["Python"],
        start="2020-01",
        end="2024-06",
    )
    conn.close()

    resp = client.post(
        "/api/resume", json={"platform": "job51", "job_id": "J1", "use_llm": False}
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "Python" in data["markdown"]
    assert data["used_llm"] is False
    assert data["version_id"] > 0

    versions = client.get("/api/resume/versions").json()["items"]
    assert len(versions) == 1
    assert versions[0]["platform"] == "job51"

    assert (
        client.post(
            "/api/resume", json={"platform": "job51", "job_id": "nope"}
        ).status_code
        == 404
    )


def test_resume_uses_injected_llm(db_path):
    _seed(db_path)
    conn = db.connect(db_path)
    db.add_profile_skill(conn, skill="Python", level="熟练", years=5)
    db.add_profile_item(
        conn,
        kind="work",
        title="后端工程师",
        body="使用 Python 与 FastAPI 开发订单服务。",
        skills=["Python"],
        start="2020-01",
        end="2024-06",
    )
    conn.close()

    calls: list[list[dict[str, str]]] = []

    def fake_chat(messages):
        calls.append(messages)
        return "- 使用 Python 开发订单服务。"

    app = create_app(db_path, llm_chat=fake_chat)
    with TestClient(app) as c:
        data = c.post(
            "/api/resume",
            json={"platform": "job51", "job_id": "J1", "use_llm": True},
        ).json()

    assert calls, "注入的 LLM 函数应被调用"
    assert data["used_llm"] is True
    assert "使用 Python 开发订单服务" in data["markdown"]


def test_resume_llm_failure_falls_back(db_path):
    _seed(db_path)
    conn = db.connect(db_path)
    db.add_profile_item(
        conn,
        kind="work",
        title="后端工程师",
        body="使用 Python 开发订单服务。",
        skills=[],
    )
    conn.close()

    def boom(messages):
        raise RuntimeError("网络不可用")

    app = create_app(db_path, llm_chat=boom)
    with TestClient(app) as c:
        data = c.post(
            "/api/resume",
            json={"platform": "job51", "job_id": "J1", "use_llm": True},
        ).json()

    assert data["used_llm"] is False
    assert data["fallback_reason"]
    assert "使用 Python 开发订单服务" in data["markdown"]


# ---------------------------------------------------------------------------
# 账号
# ---------------------------------------------------------------------------


def test_accounts_never_leak_credentials(db_path, client, monkeypatch):
    from jobhunt import vault
    from jobhunt.accounts import store as acct_store

    monkeypatch.setenv(vault.ENV_KEY, vault.generate_key())
    conn = db.connect(db_path)
    acct_store.add_account(
        conn,
        platform="job51",
        alias="主号",
        credential={"cookies": {"51job": "SECRET-COOKIE-VALUE"}},
        status="active",
    )
    conn.close()

    resp = client.get("/api/accounts")
    assert resp.status_code == 200
    text = resp.text
    assert "SECRET" not in text
    assert "cred_blob" not in text

    item = resp.json()["items"][0]
    assert item["platform"] == "job51"
    assert item["status"] == "active"
    assert item["has_credential"] is True

    filtered = client.get("/api/accounts", params={"platform": "zhipin"}).json()
    assert filtered["items"] == []


# ---------------------------------------------------------------------------
# 统计
# ---------------------------------------------------------------------------


def test_stats(db_path, client):
    _seed(db_path, [_job(job_id="A"), _job(job_id="B", city="北京")])
    conn = db.connect(db_path)
    db.add_profile_skill(conn, skill="Python")
    db.add_intent(conn, keyword="Python", city="上海")
    db.add_application(conn, platform="job51", job_id="A")
    conn.close()

    data = client.get("/api/stats").json()
    assert data["jobs_active"] == 2
    assert data["jobs_total"] == 2
    assert data["jobs_by_platform"] == {"job51": 2}
    assert data["profile_skills"] == 1
    assert data["intents"] == 1
    assert data["applications"] == 1
    assert 0 <= data["avg_score"] <= 100
    assert {row["city"] for row in data["top_cities"]} == {"上海", "北京"}


def test_create_app_isolation(tmp_path):
    """不同 db_path 的应用互不影响."""
    app_a = create_app(str(tmp_path / "a.db"))
    app_b = create_app(str(tmp_path / "b.db"))
    with TestClient(app_a) as ca:
        ca.post("/api/profile/skills", json={"skill": "Python"})
    with TestClient(app_b) as cb:
        assert cb.get("/api/profile").json()["skills"] == []


def test_create_app_falls_back_to_env(tmp_path, monkeypatch):
    """不传 db_path 时读环境变量 JOBHUNT_DB (uvicorn 工厂模式无需参数)."""
    target = tmp_path / "env.db"
    monkeypatch.setenv("JOBHUNT_DB", str(target))
    app = create_app()
    assert app.state.db_path == str(target)
    with TestClient(app) as c:
        assert c.get("/api/stats").status_code == 200
    assert target.exists()
