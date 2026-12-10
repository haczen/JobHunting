"""独立时间序列和事件表；调用方需在 upsert_job 覆盖状态之前 observe_status。"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from ..models import JobRaw
from .salary import monthly_salary


def init_judge_tables(conn: sqlite3.Connection) -> None:
    """幂等创建判断层自己的表。"""
    conn.executescript("""CREATE TABLE IF NOT EXISTS job_snapshots (
        platform TEXT NOT NULL, job_id TEXT NOT NULL, ts TEXT NOT NULL,
        salary_min INTEGER, salary_max INTEGER, status TEXT NOT NULL, hash TEXT NOT NULL,
        requirements TEXT NOT NULL DEFAULT '', published_at TEXT NOT NULL DEFAULT '',
        PRIMARY KEY(platform,job_id,ts));
        CREATE INDEX IF NOT EXISTS idx_judge_snapshots ON job_snapshots(platform,job_id,ts);
        CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, kind TEXT NOT NULL,
        ref TEXT NOT NULL, payload TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS idx_judge_events ON events(ref,kind);
    """)
    conn.commit()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ref(platform: str, job_id: str) -> str:
    return json.dumps([platform, job_id], ensure_ascii=False)


def _event(conn: sqlite3.Connection, kind: str, platform: str, job_id: str,
           payload: dict[str, Any], ts: str) -> dict:
    ref = _ref(platform, job_id)
    previous = conn.execute("SELECT 1 FROM events WHERE kind=? AND ref=? AND payload=? LIMIT 1",
                            (kind, ref, json.dumps(payload, ensure_ascii=False, sort_keys=True))).fetchone()
    item = {"ts": ts, "kind": kind, "ref": ref, "payload": payload}
    if not previous:
        cur = conn.execute("INSERT INTO events(ts,kind,ref,payload) VALUES(?,?,?,?)",
                           (ts, kind, ref, json.dumps(payload, ensure_ascii=False, sort_keys=True)))
        item["id"] = cur.lastrowid
        conn.commit()
    return item


def record_snapshot(conn: sqlite3.Connection, job: JobRaw, *, ts: str | None = None) -> bool:
    """内容未变化则跳过；返回是否新增快照。状态变化也纳入指纹。"""
    init_judge_tables(conn)
    lo, hi = monthly_salary(job)
    status = getattr(job, "status", "active") or "active"
    requirements = json.dumps([job.degree, job.experience, job.jd_text, job.tags], ensure_ascii=False)
    data = [job.title, job.company, lo, hi, status, requirements, job.published_at]
    digest = hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()
    previous = conn.execute("SELECT hash FROM job_snapshots WHERE platform=? AND job_id=? "
                            "ORDER BY ts DESC,rowid DESC LIMIT 1", (job.platform, job.job_id)).fetchone()
    if previous and previous[0] == digest:
        return False
    stamp = ts or _now()
    # 同一时间戳但内容不同时, 用微秒递增保留两条历史, 避免主键冲突。
    while conn.execute("SELECT 1 FROM job_snapshots WHERE platform=? AND job_id=? AND ts=?",
                       (job.platform, job.job_id, stamp)).fetchone():
        stamp = (datetime.fromisoformat(stamp) + timedelta(microseconds=1)).isoformat()
    conn.execute("INSERT INTO job_snapshots VALUES(?,?,?,?,?,?,?,?,?)",
                 (job.platform, job.job_id, stamp, lo, hi, status, digest, requirements, job.published_at))
    conn.commit()
    return True


def observe_status(conn: sqlite3.Connection, job: JobRaw, *, ts: str | None = None) -> list[dict]:
    """在 db.upsert_job 前调用，保留曾下架又出现的历史状态和事件。"""
    init_judge_tables(conn)
    previous = conn.execute("SELECT status FROM job_snapshots WHERE platform=? AND job_id=? "
                            "ORDER BY ts DESC,rowid DESC LIMIT 1", (job.platform, job.job_id)).fetchone()
    current = getattr(job, "status", "active") or "active"
    events: list[dict] = []
    if previous and previous[0] != "active" and current == "active":
        events.append(_event(conn, "relisted", job.platform, job.job_id,
                             {"from": previous[0], "to": current, "at": ts or _now()}, ts or _now()))
    record_snapshot(conn, job, ts=ts)
    return events


def detect_changes(conn: sqlite3.Connection, platform: str, job_id: str, *,
                   repost_count: int = 3, repost_days: int = 30,
                   long_open_days: int = 90) -> list[dict]:
    """比较相邻快照，并识别短期反复重发和长期在招；重复检测不重复入事件。"""
    init_judge_tables(conn)
    rows = conn.execute("SELECT * FROM job_snapshots WHERE platform=? AND job_id=? "
                        "ORDER BY ts,rowid", (platform, job_id)).fetchall()
    if not rows:
        return []
    columns = [d[0] for d in conn.execute("SELECT * FROM job_snapshots LIMIT 0").description]
    snapshots = [dict(zip(columns, row)) for row in rows]
    found: list[dict] = []
    for before, after in zip(snapshots, snapshots[1:]):
        old = before["salary_min"] if before["salary_min"] is not None else before["salary_max"]
        new = after["salary_min"] if after["salary_min"] is not None else after["salary_max"]
        if old is not None and new is not None and old != new:
            kind = "salary_down" if new < old else "salary_up"
            found.append(_event(conn, kind, platform, job_id,
                                {"from": old, "to": new, "at": after["ts"]}, after["ts"]))
        if before["requirements"] != after["requirements"]:
            found.append(_event(conn, "requirements_changed", platform, job_id,
                                {"from": before["requirements"], "to": after["requirements"],
                                 "at": after["ts"]}, after["ts"]))
    def parse(value: str) -> datetime | None:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt
        except ValueError:
            return None
    last = parse(snapshots[-1]["ts"])
    if last:
        recent = [s for s in snapshots if parse(s["ts"]) and
                  0 <= (last - parse(s["ts"])).total_seconds() <= repost_days * 86400]
        # published_at 向前跳变，或下架后重新出现，属于有证据的重发。
        reposts = sum(bool(a["published_at"] and b["published_at"] and
                           a["published_at"] != b["published_at"]) or
                      (a["status"] != "active" and b["status"] == "active")
                      for a, b in zip(recent, recent[1:]))
        if repost_count > 0 and reposts >= repost_count:
            found.append(_event(conn, "frequent_repost", platform, job_id,
                                {"count": reposts, "since": recent[0]["ts"],
                                 "at": snapshots[-1]["ts"]}, snapshots[-1]["ts"]))
        first = parse(snapshots[0]["ts"])
        if first and snapshots[-1]["status"] == "active" and (last - first).days >= long_open_days:
            found.append(_event(conn, "long_open", platform, job_id,
                                {"days": (last - first).days, "since": snapshots[0]["ts"]}, snapshots[-1]["ts"]))
    return found


def list_events(conn: sqlite3.Connection, *, platform: str | None = None,
                job_id: str | None = None, kind: str | None = None,
                limit: int = 100) -> list[dict]:
    """按时间倒序读取事件，payload 已解码。"""
    init_judge_tables(conn)
    sql, params = "SELECT * FROM events WHERE 1=1", []
    if platform is not None and job_id is not None:
        sql += " AND ref=?"
        params.append(_ref(platform, job_id))
    if kind is not None:
        sql += " AND kind=?"
        params.append(kind)
    rows = conn.execute(sql + " ORDER BY id DESC LIMIT ?", (*params, limit)).fetchall()
    return [{"id": r[0], "ts": r[1], "kind": r[2], "ref": r[3],
             "payload": json.loads(r[4])} for r in rows]
