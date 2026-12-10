"""SQLite 封装: 建表、职位 upsert 与各类 CRUD.

约定:

* :func:`connect` 打开连接并确保所有表存在;
* :func:`upsert_job` 返回 ``True`` 表示该职位是**新**入库, ``False`` 表示更新;
* 其它增删查接口以 ``add_/list_/get_/update_/delete_`` 前缀命名.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Iterable, Sequence

from .models import (
    Account,
    Application,
    Intent,
    Job,
    JobRaw,
    ProfileItem,
    ProfileSkill,
    fingerprint as _fingerprint,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    platform     TEXT NOT NULL,
    job_id       TEXT NOT NULL,
    fingerprint  TEXT,
    title        TEXT,
    company      TEXT,
    salary_text  TEXT,
    salary_min   INTEGER,
    salary_max   INTEGER,
    city         TEXT,
    district     TEXT,
    experience   TEXT,
    degree       TEXT,
    tags_json    TEXT,
    jd_text      TEXT,
    hr_id        TEXT,
    hr_name      TEXT,
    hr_active    TEXT,
    company_size TEXT,
    industry     TEXT,
    published_at TEXT,
    url          TEXT,
    raw_json     TEXT,
    first_seen   TEXT,
    last_seen    TEXT,
    status       TEXT DEFAULT 'active',
    PRIMARY KEY (platform, job_id)
);

CREATE INDEX IF NOT EXISTS idx_jobs_fingerprint ON jobs(fingerprint);
CREATE INDEX IF NOT EXISTS idx_jobs_city ON jobs(city);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);

CREATE TABLE IF NOT EXISTS accounts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    platform   TEXT NOT NULL,
    alias      TEXT,
    cred_blob  BLOB,
    status     TEXT DEFAULT 'unknown',
    last_check TEXT
);

CREATE TABLE IF NOT EXISTS profile_skills (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    skill    TEXT NOT NULL,
    level    TEXT,
    years    REAL,
    evidence TEXT
);

CREATE TABLE IF NOT EXISTS profile_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL CHECK (kind IN ('project','work','edu')),
    title       TEXT,
    body        TEXT,
    skills_json TEXT,
    start       TEXT,
    end         TEXT
);

CREATE TABLE IF NOT EXISTS intents (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    keyword                TEXT,
    city                   TEXT,
    salary_min             INTEGER,
    degree                 TEXT,
    exclude_companies_json TEXT
);

CREATE TABLE IF NOT EXISTS applications (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    platform       TEXT,
    job_id         TEXT,
    resume_version TEXT,
    status         TEXT,
    ts             TEXT
);

CREATE TABLE IF NOT EXISTS resume_versions (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT,
    job_id   TEXT,
    path     TEXT,
    md_text  TEXT,
    ts       TEXT
);
"""


def _now() -> str:
    """返回当前 UTC 时间的 ISO 字符串."""
    return datetime.now(timezone.utc).isoformat()


def connect(path: str = ":memory:") -> sqlite3.Connection:
    """打开 SQLite 连接并确保表结构存在.

    :param path: 数据库文件路径, 默认内存库 (便于测试).
    """
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    init_db(conn)
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """建表 (幂等)."""
    conn.executescript(SCHEMA)
    conn.commit()


# ---------------------------------------------------------------------------
# jobs
# ---------------------------------------------------------------------------

_JOB_COLUMNS: Sequence[str] = (
    "platform",
    "job_id",
    "fingerprint",
    "title",
    "company",
    "salary_text",
    "salary_min",
    "salary_max",
    "city",
    "district",
    "experience",
    "degree",
    "tags_json",
    "jd_text",
    "hr_id",
    "hr_name",
    "hr_active",
    "company_size",
    "industry",
    "published_at",
    "url",
    "raw_json",
    "first_seen",
    "last_seen",
    "status",
)

_UPSERT_SQL = (
    "INSERT INTO jobs ("
    + ", ".join(_JOB_COLUMNS)
    + ") VALUES ("
    + ", ".join("?" * len(_JOB_COLUMNS))
    + ") ON CONFLICT(platform, job_id) DO UPDATE SET "
    + ", ".join(
        f"{col}=excluded.{col}"
        for col in _JOB_COLUMNS
        if col not in ("platform", "job_id", "first_seen")
    )
)


def _job_values(job: JobRaw) -> tuple[Any, ...]:
    fp = getattr(job, "fingerprint", "") or _fingerprint(
        job.company, job.title, job.city, job.salary_min
    )
    now = _now()
    first_seen = getattr(job, "first_seen", "") or now
    last_seen = getattr(job, "last_seen", "") or now
    status = getattr(job, "status", "active") or "active"
    return (
        job.platform,
        job.job_id,
        fp,
        job.title,
        job.company,
        job.salary_text,
        job.salary_min,
        job.salary_max,
        job.city,
        job.district,
        job.experience,
        job.degree,
        json.dumps(job.tags, ensure_ascii=False),
        job.jd_text,
        job.hr_id,
        job.hr_name,
        job.hr_active,
        job.company_size,
        job.industry,
        job.published_at,
        job.url,
        json.dumps(job.raw, ensure_ascii=False),
        first_seen,
        last_seen,
        status,
    )


def upsert_job(conn: sqlite3.Connection, job: JobRaw) -> bool:
    """插入或更新一条职位记录.

    :returns: ``True`` 表示新增, ``False`` 表示覆盖已有记录.
    """
    cur = conn.execute(
        "SELECT 1 FROM jobs WHERE platform=? AND job_id=?",
        (job.platform, job.job_id),
    )
    is_new = cur.fetchone() is None
    conn.execute(_UPSERT_SQL, _job_values(job))
    conn.commit()
    return is_new


def update_job_status(
    conn: sqlite3.Connection, platform: str, job_id: str, status: str
) -> None:
    """更新职位状态 (``active`` / ``expired`` / ``hidden``)."""
    conn.execute(
        "UPDATE jobs SET status=?, last_seen=? WHERE platform=? AND job_id=?",
        (status, _now(), platform, job_id),
    )
    conn.commit()


def get_job(
    conn: sqlite3.Connection, platform: str, job_id: str
) -> Job | None:
    """按主键读取一条职位."""
    row = conn.execute(
        "SELECT * FROM jobs WHERE platform=? AND job_id=?",
        (platform, job_id),
    ).fetchone()
    return _row_to_job(row) if row is not None else None


def query_jobs(
    conn: sqlite3.Connection,
    *,
    platform: str | None = None,
    city: str | None = None,
    keyword: str | None = None,
    degree: str | None = None,
    salary_min: int | None = None,
    salary_max: int | None = None,
    status: str | None = "active",
    limit: int = 100,
    offset: int = 0,
) -> list[Job]:
    """按条件查询职位.

    ``salary_min`` 表示"期望月薪下限", 只返回上限不低于该值的职位;
    ``salary_max`` 表示"期望月薪上限", 只返回下限不高于该值的职位.
    传入 ``status=None`` 表示不按状态过滤.
    """
    sql = "SELECT * FROM jobs WHERE 1=1"
    params: list[Any] = []

    if status is not None:
        sql += " AND status=?"
        params.append(status)
    if platform:
        sql += " AND platform=?"
        params.append(platform)
    if city:
        sql += " AND (city LIKE ? OR district LIKE ?)"
        params.extend([f"%{city}%", f"%{city}%"])
    if degree:
        sql += " AND degree LIKE ?"
        params.append(f"%{degree}%")
    if keyword:
        sql += " AND (title LIKE ? OR company LIKE ? OR jd_text LIKE ?)"
        kw = f"%{keyword}%"
        params.extend([kw, kw, kw])
    if salary_min is not None:
        sql += " AND (salary_max IS NULL OR salary_max >= ?)"
        params.append(salary_min)
    if salary_max is not None:
        sql += " AND (salary_min IS NULL OR salary_min <= ?)"
        params.append(salary_max)

    sql += " ORDER BY last_seen DESC, rowid DESC LIMIT ? OFFSET ?"
    params.extend([limit, offset])

    rows = conn.execute(sql, params).fetchall()
    return [_row_to_job(r) for r in rows]


def _row_to_job(row: sqlite3.Row) -> Job:
    data = dict(row)
    data["tags"] = json.loads(data.pop("tags_json") or "[]")
    data["raw"] = json.loads(data.pop("raw_json") or "{}")
    return Job(**data)


def count_jobs(conn: sqlite3.Connection, *, status: str | None = "active") -> int:
    """统计职位数量."""
    if status is None:
        row = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()
    else:
        row = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE status=?", (status,)
        ).fetchone()
    return int(row[0])


# ---------------------------------------------------------------------------
# accounts
# ---------------------------------------------------------------------------


def add_account(
    conn: sqlite3.Connection,
    platform: str,
    alias: str = "",
    cred_blob: bytes | None = None,
    status: str = "unknown",
    last_check: str = "",
) -> int:
    """新增平台账号, 返回自增 id."""
    cur = conn.execute(
        "INSERT INTO accounts (platform, alias, cred_blob, status, last_check)"
        " VALUES (?,?,?,?,?)",
        (platform, alias, cred_blob, status, last_check),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_accounts(
    conn: sqlite3.Connection, platform: str | None = None
) -> list[Account]:
    """列出账号, 可按平台过滤."""
    if platform:
        rows = conn.execute(
            "SELECT * FROM accounts WHERE platform=? ORDER BY id", (platform,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM accounts ORDER BY id").fetchall()
    return [_row_to_account(r) for r in rows]


def get_account(conn: sqlite3.Connection, account_id: int) -> Account | None:
    """按 id 读取账号."""
    row = conn.execute(
        "SELECT * FROM accounts WHERE id=?", (account_id,)
    ).fetchone()
    return _row_to_account(row) if row is not None else None


def update_account(
    conn: sqlite3.Connection,
    account_id: int,
    *,
    alias: str | None = None,
    cred_blob: bytes | None = None,
    status: str | None = None,
    last_check: str | None = None,
) -> None:
    """局部更新账号字段 (为 None 的字段保持不变)."""
    sets: list[str] = []
    params: list[Any] = []
    for col, val in (
        ("alias", alias),
        ("cred_blob", cred_blob),
        ("status", status),
        ("last_check", last_check),
    ):
        if val is not None:
            sets.append(f"{col}=?")
            params.append(val)
    if not sets:
        return
    params.append(account_id)
    conn.execute(f"UPDATE accounts SET {', '.join(sets)} WHERE id=?", params)
    conn.commit()


def delete_account(conn: sqlite3.Connection, account_id: int) -> None:
    """删除账号."""
    conn.execute("DELETE FROM accounts WHERE id=?", (account_id,))
    conn.commit()


def _row_to_account(row: sqlite3.Row) -> Account:
    return Account(**dict(row))


# ---------------------------------------------------------------------------
# profile_skills
# ---------------------------------------------------------------------------


def add_profile_skill(
    conn: sqlite3.Connection,
    skill: str,
    level: str = "",
    years: float | None = None,
    evidence: str = "",
) -> int:
    """新增技能条目, 返回自增 id."""
    cur = conn.execute(
        "INSERT INTO profile_skills (skill, level, years, evidence) VALUES (?,?,?,?)",
        (skill, level, years, evidence),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_profile_skills(conn: sqlite3.Connection) -> list[ProfileSkill]:
    """列出全部技能."""
    rows = conn.execute("SELECT * FROM profile_skills ORDER BY id").fetchall()
    return [ProfileSkill(**dict(r)) for r in rows]


def get_profile_skill(
    conn: sqlite3.Connection, skill_id: int
) -> ProfileSkill | None:
    """按 id 读取技能."""
    row = conn.execute(
        "SELECT * FROM profile_skills WHERE id=?", (skill_id,)
    ).fetchone()
    return ProfileSkill(**dict(row)) if row is not None else None


def delete_profile_skill(conn: sqlite3.Connection, skill_id: int) -> None:
    """删除技能."""
    conn.execute("DELETE FROM profile_skills WHERE id=?", (skill_id,))
    conn.commit()


# ---------------------------------------------------------------------------
# profile_items
# ---------------------------------------------------------------------------


def add_profile_item(
    conn: sqlite3.Connection,
    kind: str,
    title: str = "",
    body: str = "",
    skills: Iterable[str] | None = None,
    start: str = "",
    end: str = "",
) -> int:
    """新增经历条目, 返回自增 id."""
    skills_json = json.dumps(list(skills or []), ensure_ascii=False)
    cur = conn.execute(
        "INSERT INTO profile_items (kind, title, body, skills_json, start, end)"
        " VALUES (?,?,?,?,?,?)",
        (kind, title, body, skills_json, start, end),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_profile_items(
    conn: sqlite3.Connection, kind: str | None = None
) -> list[ProfileItem]:
    """列出经历条目, 可按 kind 过滤."""
    if kind:
        rows = conn.execute(
            "SELECT * FROM profile_items WHERE kind=? ORDER BY id", (kind,)
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM profile_items ORDER BY id").fetchall()
    return [_row_to_item(r) for r in rows]


def get_profile_item(
    conn: sqlite3.Connection, item_id: int
) -> ProfileItem | None:
    """按 id 读取经历条目."""
    row = conn.execute(
        "SELECT * FROM profile_items WHERE id=?", (item_id,)
    ).fetchone()
    return _row_to_item(row) if row is not None else None


def delete_profile_item(conn: sqlite3.Connection, item_id: int) -> None:
    """删除经历条目."""
    conn.execute("DELETE FROM profile_items WHERE id=?", (item_id,))
    conn.commit()


def _row_to_item(row: sqlite3.Row) -> ProfileItem:
    data = dict(row)
    data["skills"] = json.loads(data.pop("skills_json") or "[]")
    return ProfileItem(**data)


# ---------------------------------------------------------------------------
# intents
# ---------------------------------------------------------------------------


def add_intent(
    conn: sqlite3.Connection,
    keyword: str = "",
    city: str = "",
    salary_min: int | None = None,
    degree: str = "",
    exclude_companies: Iterable[str] | None = None,
) -> int:
    """新增求职意向, 返回自增 id."""
    cur = conn.execute(
        "INSERT INTO intents (keyword, city, salary_min, degree, exclude_companies_json)"
        " VALUES (?,?,?,?,?)",
        (
            keyword,
            city,
            salary_min,
            degree,
            json.dumps(list(exclude_companies or []), ensure_ascii=False),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_intents(conn: sqlite3.Connection) -> list[Intent]:
    """列出全部求职意向."""
    rows = conn.execute("SELECT * FROM intents ORDER BY id").fetchall()
    return [_row_to_intent(r) for r in rows]


def delete_intent(conn: sqlite3.Connection, intent_id: int) -> None:
    """删除求职意向."""
    conn.execute("DELETE FROM intents WHERE id=?", (intent_id,))
    conn.commit()


def _row_to_intent(row: sqlite3.Row) -> Intent:
    data = dict(row)
    data["exclude_companies"] = json.loads(
        data.pop("exclude_companies_json") or "[]"
    )
    return Intent(**data)


# ---------------------------------------------------------------------------
# applications
# ---------------------------------------------------------------------------


def add_application(
    conn: sqlite3.Connection,
    platform: str,
    job_id: str,
    resume_version: str = "",
    status: str = "submitted",
    ts: str = "",
) -> int:
    """新增投递记录, 返回自增 id."""
    cur = conn.execute(
        "INSERT INTO applications (platform, job_id, resume_version, status, ts)"
        " VALUES (?,?,?,?,?)",
        (platform, job_id, resume_version, status, ts or _now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_applications(
    conn: sqlite3.Connection, platform: str | None = None
) -> list[Application]:
    """列出投递记录, 可按平台过滤."""
    if platform:
        rows = conn.execute(
            "SELECT * FROM applications WHERE platform=? ORDER BY id",
            (platform,),
        ).fetchall()
    else:
        rows = conn.execute("SELECT * FROM applications ORDER BY id").fetchall()
    return [Application(**dict(r)) for r in rows]


def get_application(
    conn: sqlite3.Connection, application_id: int
) -> Application | None:
    """按 id 读取投递记录."""
    row = conn.execute(
        "SELECT * FROM applications WHERE id=?", (application_id,)
    ).fetchone()
    return Application(**dict(row)) if row is not None else None


# ---------------------------------------------------------------------------
# resume_versions
# ---------------------------------------------------------------------------


def add_resume_version(
    conn: sqlite3.Connection,
    platform: str,
    job_id: str,
    path: str = "",
    md_text: str = "",
    ts: str = "",
) -> int:
    """新增简历版本记录, 返回自增 id."""
    cur = conn.execute(
        "INSERT INTO resume_versions (platform, job_id, path, md_text, ts)"
        " VALUES (?,?,?,?,?)",
        (platform, job_id, path, md_text, ts or _now()),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_resume_versions(
    conn: sqlite3.Connection,
    platform: str | None = None,
    job_id: str | None = None,
) -> list[dict[str, Any]]:
    """列出简历版本, 可按平台/职位过滤."""
    sql = "SELECT * FROM resume_versions WHERE 1=1"
    params: list[Any] = []
    if platform:
        sql += " AND platform=?"
        params.append(platform)
    if job_id:
        sql += " AND job_id=?"
        params.append(job_id)
    sql += " ORDER BY id"
    rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def get_resume_version(
    conn: sqlite3.Connection, version_id: int
) -> dict[str, Any] | None:
    """按 id 读取简历版本."""
    row = conn.execute(
        "SELECT * FROM resume_versions WHERE id=?", (version_id,)
    ).fetchone()
    return dict(row) if row is not None else None
