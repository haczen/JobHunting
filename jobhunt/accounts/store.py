"""账号加密存储: 账号扩展表 / 会话版本 / 保活日志 / 事件.

本模块**自建**所有表 (:func:`init_account_tables`), 不依赖也不修改
:mod:`jobhunt.db`. 表名与 ``docs/ACCOUNTS.md`` 第 5 节一致:

* ``acct_accounts``     账号扩展字段 (别名/状态/健康分/配额/代理/UA/标签...);
* ``account_sessions``  加密凭证, 每次回写新增一个 ``rev``, 只保留最近 N 版;
* ``keepalive_log``     每次心跳一行;
* ``account_events``    登录/续期/失效/验证码/限流 等事件.

安全约束:

* 凭证一律经 :mod:`jobhunt.vault` 加密后写入 ``cred_blob``;
* :func:`list_accounts` / :func:`get_account` / :func:`list_sessions` 等
  对外查询接口**只返回元数据**, 绝不返回明文凭证;
* 唯一能解出明文的 :func:`load_credential` 是内部接口, 名字里就写明用途,
  调用方不得把它返回的字典写进日志或响应体.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from .. import vault
from .models import (
    DEFAULT_DAILY_QUOTA,
    QUOTA_PURPOSES,
    Account,
)

#: 每个账号默认保留的会话版本数
DEFAULT_KEEP_REVS = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS acct_accounts (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    platform         TEXT NOT NULL,
    alias            TEXT DEFAULT '',
    status           TEXT DEFAULT 'active',
    health_score     REAL DEFAULT 100.0,
    daily_quota_json TEXT,
    used_today_json  TEXT,
    used_date        TEXT DEFAULT '',
    proxy            TEXT DEFAULT '',
    ua               TEXT DEFAULT '',
    tags_json        TEXT,
    last_ok          TEXT DEFAULT '',
    last_check       TEXT DEFAULT '',
    expires_hint     TEXT DEFAULT '',
    login_method     TEXT DEFAULT '',
    note             TEXT DEFAULT '',
    created_at       TEXT DEFAULT '',
    updated_at       TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_acct_platform ON acct_accounts(platform);
CREATE INDEX IF NOT EXISTS idx_acct_status ON acct_accounts(status);

CREATE TABLE IF NOT EXISTS account_sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    cred_blob  BLOB NOT NULL,
    rev        INTEGER NOT NULL,
    created_at TEXT DEFAULT '',
    updated_at TEXT DEFAULT '',
    UNIQUE (account_id, rev)
);

CREATE INDEX IF NOT EXISTS idx_sessions_account ON account_sessions(account_id, rev);

CREATE TABLE IF NOT EXISTS keepalive_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id  INTEGER NOT NULL,
    ts          TEXT DEFAULT '',
    layer       TEXT DEFAULT 'L1',
    ok          INTEGER DEFAULT 0,
    http_status INTEGER,
    note        TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_keepalive_account ON keepalive_log(account_id, id);

CREATE TABLE IF NOT EXISTS account_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL,
    ts         TEXT DEFAULT '',
    kind       TEXT DEFAULT '',
    detail     TEXT DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_events_account ON account_events(account_id, id);
"""

#: ``update_account`` 允许更新的列 (外部字段名 -> 列名)
_UPDATABLE: dict[str, str] = {
    "alias": "alias",
    "status": "status",
    "health_score": "health_score",
    "daily_quota": "daily_quota_json",
    "daily_quota_json": "daily_quota_json",
    "used_today": "used_today_json",
    "used_today_json": "used_today_json",
    "used_date": "used_date",
    "proxy": "proxy",
    "ua": "ua",
    "tags": "tags_json",
    "tags_json": "tags_json",
    "last_ok": "last_ok",
    "last_check": "last_check",
    "expires_hint": "expires_hint",
    "login_method": "login_method",
    "note": "note",
}

#: 需要 JSON 序列化的字段
_JSON_FIELDS = frozenset(
    {"daily_quota", "daily_quota_json", "used_today", "used_today_json", "tags", "tags_json"}
)



def _now() -> str:
    """返回当前 UTC 时间的 ISO 字符串."""
    return datetime.now(timezone.utc).isoformat()


def now_iso() -> str:
    """公开的时间戳工具: 当前 UTC 时间 ISO 字符串."""
    return _now()


def _today() -> str:
    """返回当前 UTC 日期 ``YYYY-MM-DD``."""
    return datetime.now(timezone.utc).date().isoformat()


def today_iso() -> str:
    """公开的日期工具: 当前 UTC 日期 ``YYYY-MM-DD``."""
    return _today()


def init_account_tables(conn: sqlite3.Connection) -> None:
    """建账号域所有表 (幂等)."""
    conn.executescript(SCHEMA)
    conn.commit()


# ---------------------------------------------------------------------------
# 行 -> 模型
# ---------------------------------------------------------------------------


def _loads(raw: Any, fallback: Any) -> Any:
    """安全解析 JSON 列."""
    if raw is None or raw == "":
        return fallback
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return fallback


def _row_to_account(row: sqlite3.Row, has_cred: bool = False) -> Account:
    """把 ``acct_accounts`` 行转成 :class:`Account` (不含凭证)."""
    data = dict(row)
    quota = _loads(data.pop("daily_quota_json", None), None)
    used = _loads(data.pop("used_today_json", None), {})
    tags = _loads(data.pop("tags_json", None), [])
    if not isinstance(quota, dict):
        quota = dict(DEFAULT_DAILY_QUOTA)
    else:
        quota = {str(k): int(v) for k, v in quota.items()}
        for purpose, default in DEFAULT_DAILY_QUOTA.items():
            quota.setdefault(purpose, default)
    if not isinstance(used, dict):
        used = {}
    used = {str(k): int(v) for k, v in used.items()}
    if not isinstance(tags, list):
        tags = []
    data["daily_quota"] = quota
    data["used_today"] = used
    data["tags"] = [str(t) for t in tags]
    data["has_credential"] = bool(has_cred)
    return Account(**data)


def _has_cred(conn: sqlite3.Connection, account_id: int) -> bool:
    """判断账号是否已有任意一版凭证."""
    row = conn.execute(
        "SELECT 1 FROM account_sessions WHERE account_id=? LIMIT 1",
        (account_id,),
    ).fetchone()
    return row is not None


# ---------------------------------------------------------------------------
# 账号 CRUD
# ---------------------------------------------------------------------------


def add_account(
    conn: sqlite3.Connection,
    platform: str,
    alias: str = "",
    *,
    credential: Mapping[str, Any] | None = None,
    key: str | bytes | None = None,
    status: str = "active",
    daily_quota: Mapping[str, int] | None = None,
    proxy: str = "",
    ua: str = "",
    tags: Iterable[str] | None = None,
    login_method: str = "",
    note: str = "",
) -> int:
    """新增账号, 返回自增 id.

    :param credential: 解密后的凭证字典; 非空时会立刻加密存一版.
    :param key: Fernet 密钥; ``None`` 时读环境变量 ``JH_KEY``.
    :param daily_quota: 每日配额覆盖值 (缺项用默认).
    """
    init_account_tables(conn)
    quota = dict(DEFAULT_DAILY_QUOTA)
    if daily_quota:
        for purpose, value in daily_quota.items():
            quota[str(purpose)] = int(value)
    now = _now()
    cur = conn.execute(
        "INSERT INTO acct_accounts (platform, alias, status, health_score,"
        " daily_quota_json, used_today_json, used_date, proxy, ua, tags_json,"
        " last_ok, last_check, expires_hint, login_method, note,"
        " created_at, updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            platform,
            alias,
            status,
            100.0,
            json.dumps(quota, ensure_ascii=False),
            "{}",
            _today(),
            proxy,
            ua,
            json.dumps(list(tags or []), ensure_ascii=False),
            "",
            "",
            "",
            login_method,
            note,
            now,
            now,
        ),
    )
    account_id = int(cur.lastrowid)
    conn.commit()
    if credential:
        save_credential(conn, account_id, credential, key=key)
    return account_id


def get_account(
    conn: sqlite3.Connection, account_id: int
) -> Account | None:
    """按 id 读取账号元数据 (不含凭证)."""
    init_account_tables(conn)
    row = conn.execute(
        "SELECT * FROM acct_accounts WHERE id=?", (account_id,)
    ).fetchone()
    if row is None:
        return None
    return _row_to_account(row, _has_cred(conn, account_id))


def get_account_by_alias(
    conn: sqlite3.Connection, platform: str, alias: str
) -> Account | None:
    """按 (平台, 别名) 读取账号."""
    init_account_tables(conn)
    row = conn.execute(
        "SELECT * FROM acct_accounts WHERE platform=? AND alias=?"
        " ORDER BY id LIMIT 1",
        (platform, alias),
    ).fetchone()
    if row is None:
        return None
    return _row_to_account(row, _has_cred(conn, int(row["id"])))


def list_accounts(
    conn: sqlite3.Connection,
    platform: str | None = None,
    status: str | None = None,
    *,
    include_credentials: bool = False,  # 兼容参数, 永远不返回凭证
) -> list[Account]:
    """列出账号元数据, 可按平台/状态过滤.

    ``include_credentials`` 仅为接口兼容保留; 无论取值如何, 返回值都不含凭证.
    """
    init_account_tables(conn)
    sql = "SELECT * FROM acct_accounts WHERE 1=1"
    params: list[Any] = []
    if platform:
        sql += " AND platform=?"
        params.append(platform)
    if status:
        sql += " AND status=?"
        params.append(status)
    sql += " ORDER BY id"
    rows = conn.execute(sql, params).fetchall()
    cred_ids = {
        int(r[0])
        for r in conn.execute(
            "SELECT DISTINCT account_id FROM account_sessions"
        ).fetchall()
    }
    return [
        _row_to_account(r, int(r["id"]) in cred_ids) for r in rows
    ]


def update_account(
    conn: sqlite3.Connection, account_id: int, **fields: Any
) -> bool:
    """局部更新账号字段, 返回是否有列被改动.

    支持字段: alias / status / health_score / daily_quota / used_today /
    used_date / proxy / ua / tags / last_ok / last_check / expires_hint /
    login_method / note.
    """
    init_account_tables(conn)
    sets: list[str] = []
    params: list[Any] = []
    seen_columns: set[str] = set()

    for name, column in _UPDATABLE.items():
        if name not in fields:
            continue
        if column in seen_columns:
            continue
        value = fields[name]
        if value is None:
            continue
        if name in _JSON_FIELDS:
            if isinstance(value, str):
                value = value
            elif name in ("tags", "tags_json"):
                value = json.dumps([str(t) for t in value], ensure_ascii=False)
            else:
                value = json.dumps(
                    {str(k): int(v) for k, v in dict(value).items()},
                    ensure_ascii=False,
                )
        elif name == "health_score":
            value = float(value)
        seen_columns.add(column)
        sets.append(f"{column}=?")
        params.append(value)

    if not sets:
        return False

    sets.append("updated_at=?")
    params.append(_now())
    params.append(account_id)
    conn.execute(
        f"UPDATE acct_accounts SET {', '.join(sets)} WHERE id=?", params
    )
    conn.commit()
    return True


def delete_account(conn: sqlite3.Connection, account_id: int) -> None:
    """删除账号及其会话/日志/事件."""
    init_account_tables(conn)
    for table in ("account_sessions", "keepalive_log", "account_events"):
        conn.execute(
            f"DELETE FROM {table} WHERE account_id=?", (account_id,)
        )
    conn.execute("DELETE FROM acct_accounts WHERE id=?", (account_id,))
    conn.commit()


# ---------------------------------------------------------------------------
# 状态 / 健康分
# ---------------------------------------------------------------------------


def set_status(
    conn: sqlite3.Connection,
    account_id: int,
    status: str,
    *,
    detail: str = "",
    event_kind: str = "",
) -> None:
    """设置账号状态, 并按需写一条事件."""
    update_account(conn, account_id, status=status, last_check=_now())
    if event_kind or detail:
        add_event(
            conn,
            account_id,
            event_kind or status,
            detail,
        )


def adjust_health(
    conn: sqlite3.Connection, account_id: int, delta: float
) -> float:
    """按增量调整健康分, 限制在 ``0..100``, 返回新值."""
    account = get_account(conn, account_id)
    if account is None:
        return 0.0
    score = max(0.0, min(100.0, float(account.health_score) + float(delta)))
    update_account(conn, account_id, health_score=score)
    return score


def mark_ok(
    conn: sqlite3.Connection,
    account_id: int,
    *,
    health_delta: float = 1.0,
) -> float:
    """记录一次成功心跳: 刷新 last_ok/last_check 并小幅加分."""
    now = _now()
    update_account(conn, account_id, last_ok=now, last_check=now)
    return adjust_health(conn, account_id, health_delta)


def mark_check(conn: sqlite3.Connection, account_id: int) -> None:
    """只刷新 last_check."""
    update_account(conn, account_id, last_check=_now())


# ---------------------------------------------------------------------------
# 配额
# ---------------------------------------------------------------------------


def reset_daily_usage(conn: sqlite3.Connection, account_id: int) -> None:
    """把今日用量清零 (跨日自动调用)."""
    update_account(conn, account_id, used_today={}, used_date=_today())


def _fresh_used(account: Account) -> dict[str, int]:
    """返回与今日对齐后的用量字典."""
    if account.used_date == _today():
        return dict(account.used_today)
    return {}


def remaining_quota(conn: sqlite3.Connection, account: Account) -> dict[str, int]:
    """返回账号各用途的剩余配额."""
    used = _fresh_used(account)
    out: dict[str, int] = {}
    for purpose in QUOTA_PURPOSES:
        out[purpose] = max(
            0, account.quota_for(purpose) - int(used.get(purpose, 0))
        )
    return out


def consume_quota(
    conn: sqlite3.Connection, account_id: int, purpose: str, amount: int = 1
) -> int:
    """扣减某用途配额, 返回扣减后的已用量.

    :raises ValueError: 配额不足.
    """
    account = get_account(conn, account_id)
    if account is None:
        raise ValueError(f"账号不存在: {account_id}")
    used = _fresh_used(account)
    current = int(used.get(purpose, 0))
    limit = account.quota_for(purpose)
    if current + amount > limit:
        raise ValueError(
            f"配额不足: {account.alias or account_id} 的 {purpose}"
            f" 今日已用 {current}/{limit}"
        )
    used[purpose] = current + amount
    update_account(
        conn, account_id, used_today=used, used_date=_today()
    )
    return used[purpose]


def release_quota(
    conn: sqlite3.Connection, account_id: int, purpose: str, amount: int = 1
) -> int:
    """归还配额 (任务失败时调用), 返回归还后的已用量."""
    account = get_account(conn, account_id)
    if account is None:
        return 0
    used = _fresh_used(account)
    used[purpose] = max(0, int(used.get(purpose, 0)) - amount)
    update_account(
        conn, account_id, used_today=used, used_date=_today()
    )
    return used[purpose]


# ---------------------------------------------------------------------------
# 会话 (加密凭证)
# ---------------------------------------------------------------------------


def _next_rev(conn: sqlite3.Connection, account_id: int) -> int:
    row = conn.execute(
        "SELECT COALESCE(MAX(rev), 0) FROM account_sessions WHERE account_id=?",
        (account_id,),
    ).fetchone()
    return int(row[0]) + 1


def save_credential(
    conn: sqlite3.Connection,
    account_id: int,
    credential: Mapping[str, Any],
    *,
    key: str | bytes | None = None,
    keep: int = DEFAULT_KEEP_REVS,
) -> int:
    """加密保存一版凭证, 返回新的 ``rev``.

    只保留最近 ``keep`` 版 (``keep<=0`` 表示不清理), 更旧的版本删除.
    """
    init_account_tables(conn)
    if not isinstance(credential, Mapping):
        raise ValueError("凭证必须是字典")
    blob = vault.encrypt_dict(dict(credential), key=key)
    rev = _next_rev(conn, account_id)
    now = _now()
    conn.execute(
        "INSERT INTO account_sessions"
        " (account_id, cred_blob, rev, created_at, updated_at)"
        " VALUES (?,?,?,?,?)",
        (account_id, blob, rev, now, now),
    )
    if keep > 0:
        conn.execute(
            "DELETE FROM account_sessions WHERE account_id=? AND rev<=?",
            (account_id, rev - int(keep)),
        )
    conn.commit()
    update_account(conn, account_id, last_check=now)
    return rev


def load_credential(
    conn: sqlite3.Connection,
    account_id: int,
    *,
    key: str | bytes | None = None,
    rev: int | None = None,
) -> dict[str, Any] | None:
    """**内部接口**: 解密读取凭证, 供适配器/心跳使用.

    返回值是明文凭证字典, 调用方不得写日志、不得放进 API 响应.
    ``rev`` 为 ``None`` 时取最新一版.
    """
    init_account_tables(conn)
    if rev is None:
        row = conn.execute(
            "SELECT cred_blob FROM account_sessions WHERE account_id=?"
            " ORDER BY rev DESC LIMIT 1",
            (account_id,),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT cred_blob FROM account_sessions"
            " WHERE account_id=? AND rev=?",
            (account_id, int(rev)),
        ).fetchone()
    if row is None:
        return None
    return vault.decrypt_dict(row["cred_blob"], key=key)


def list_sessions(
    conn: sqlite3.Connection, account_id: int
) -> list[dict[str, Any]]:
    """列出版本元数据 (rev/时间/密文长度), **不含密文与明文**."""
    init_account_tables(conn)
    rows = conn.execute(
        "SELECT rev, created_at, updated_at, LENGTH(cred_blob) AS size"
        " FROM account_sessions WHERE account_id=? ORDER BY rev DESC",
        (account_id,),
    ).fetchall()
    return [
        {
            "rev": int(r["rev"]),
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
            "size": int(r["size"] or 0),
        }
        for r in rows
    ]


def latest_rev(conn: sqlite3.Connection, account_id: int) -> int:
    """返回账号最新凭证版本号 (无凭证返回 0)."""
    init_account_tables(conn)
    row = conn.execute(
        "SELECT COALESCE(MAX(rev), 0) FROM account_sessions WHERE account_id=?",
        (account_id,),
    ).fetchone()
    return int(row[0])


def rollback_credential(
    conn: sqlite3.Connection,
    account_id: int,
    rev: int,
    *,
    key: str | bytes | None = None,
) -> int:
    """回滚到指定版本: 复制该版为新的一版, 返回新 rev."""
    cred = load_credential(conn, account_id, key=key, rev=rev)
    if cred is None:
        raise ValueError(f"版本不存在: account={account_id} rev={rev}")
    return save_credential(conn, account_id, cred, key=key)


# ---------------------------------------------------------------------------
# 保活日志
# ---------------------------------------------------------------------------


def log_keepalive(
    conn: sqlite3.Connection,
    account_id: int,
    *,
    layer: str = "L1",
    ok: bool = False,
    http_status: int | None = None,
    note: str = "",
    ts: str = "",
) -> int:
    """写一条保活日志, 返回自增 id."""
    init_account_tables(conn)
    cur = conn.execute(
        "INSERT INTO keepalive_log"
        " (account_id, ts, layer, ok, http_status, note)"
        " VALUES (?,?,?,?,?,?)",
        (account_id, ts or _now(), layer, 1 if ok else 0, http_status, note),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_keepalive(
    conn: sqlite3.Connection,
    account_id: int | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """列出保活日志 (新到旧)."""
    init_account_tables(conn)
    if account_id is None:
        rows = conn.execute(
            "SELECT * FROM keepalive_log ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM keepalive_log WHERE account_id=?"
            " ORDER BY id DESC LIMIT ?",
            (account_id, int(limit)),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        data = dict(row)
        data["ok"] = bool(data.get("ok"))
        out.append(data)
    return out


def last_keepalive(
    conn: sqlite3.Connection, account_id: int
) -> dict[str, Any] | None:
    """返回最近一条保活日志."""
    rows = list_keepalive(conn, account_id, limit=1)
    return rows[0] if rows else None


# ---------------------------------------------------------------------------
# 事件
# ---------------------------------------------------------------------------


def add_event(
    conn: sqlite3.Connection,
    account_id: int,
    kind: str,
    detail: str = "",
    ts: str = "",
) -> int:
    """写一条账号事件, 返回自增 id."""
    init_account_tables(conn)
    cur = conn.execute(
        "INSERT INTO account_events (account_id, ts, kind, detail)"
        " VALUES (?,?,?,?)",
        (account_id, ts or _now(), kind, detail),
    )
    conn.commit()
    return int(cur.lastrowid)


def list_events(
    conn: sqlite3.Connection,
    account_id: int | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """列出账号事件 (新到旧)."""
    init_account_tables(conn)
    if account_id is None:
        rows = conn.execute(
            "SELECT * FROM account_events ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM account_events WHERE account_id=?"
            " ORDER BY id DESC LIMIT ?",
            (account_id, int(limit)),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------


def account_summary(
    conn: sqlite3.Connection, account_id: int
) -> dict[str, Any]:
    """返回账号页需要的完整元数据 (状态/配额/最近心跳), 不含凭证."""
    account = get_account(conn, account_id)
    if account is None:
        return {}
    data = account.public()
    data["remaining"] = remaining_quota(conn, account)
    data["sessions"] = list_sessions(conn, account_id)
    data["last_keepalive"] = last_keepalive(conn, account_id)
    data["events"] = list_events(conn, account_id, limit=10)
    return data
