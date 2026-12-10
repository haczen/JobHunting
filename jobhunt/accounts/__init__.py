"""账号托管与多账号聚合.

公开对象:

* 模型: :class:`Account`, :class:`LoginMethod`, :class:`LoginChallenge`,
  :class:`LoginStatus`;
* 存储: :func:`init_account_tables` 及 ``store`` 里的 CRUD;
* 导入: :func:`import_credential` / :func:`import_from_cookie_string` /
  :func:`import_from_headers` / :func:`import_from_entries` / :func:`redact`;
* 账号池: :class:`SessionPool` / :class:`Session`;
* 保活: :func:`run_heartbeat` / :func:`run_heartbeats` /
  :func:`next_delay_seconds` / :func:`next_delay_minutes`;
* 平台心跳配置: :data:`HEARTBEATS` / :func:`get_heartbeat`.
"""

from __future__ import annotations

from . import health, importer, keepalive, platforms, store
from .importer import (
    describe,
    has_login_material,
    import_credential,
    import_from_cookie_string,
    import_from_entries,
    import_from_headers,
    mask_value,
    parse_cookie_string,
    redact,
    redact_credential,
)
from .keepalive import (
    HeartbeatResult,
    MIN_INTERVAL_MINUTES,
    MAX_INTERVAL_MINUTES,
    next_delay_minutes,
    next_delay_seconds,
    run_heartbeat,
    run_heartbeats,
    schedule,
)
from .models import (
    ACCOUNT_STATUSES,
    DEFAULT_DAILY_QUOTA,
    LOGIN_STATES,
    QUOTA_PURPOSES,
    USABLE_STATUSES,
    Account,
    AccountError,
    LoginChallenge,
    LoginMethod,
    LoginStatus,
    NoAvailableAccount,
    PoolPaused,
    QuotaExceeded,
)
from .platforms import HEARTBEATS, PLATFORMS, HeartbeatConfig, get_heartbeat
from .pool import Session, SessionPool
from .store import (
    account_summary,
    add_account,
    add_event,
    consume_quota,
    delete_account,
    get_account,
    get_account_by_alias,
    init_account_tables,
    latest_rev,
    list_accounts,
    list_events,
    list_keepalive,
    list_sessions,
    load_credential,
    log_keepalive,
    now_iso,
    remaining_quota,
    release_quota,
    rollback_credential,
    save_credential,
    set_status,
    today_iso,
    update_account,
)

__all__ = [
    # 子模块
    "health",
    "importer",
    "keepalive",
    "platforms",
    "store",
    # 模型
    "Account",
    "AccountError",
    "LoginChallenge",
    "LoginMethod",
    "LoginStatus",
    "NoAvailableAccount",
    "PoolPaused",
    "QuotaExceeded",
    "ACCOUNT_STATUSES",
    "DEFAULT_DAILY_QUOTA",
    "LOGIN_STATES",
    "QUOTA_PURPOSES",
    "USABLE_STATUSES",
    # 存储
    "account_summary",
    "add_account",
    "add_event",
    "consume_quota",
    "delete_account",
    "get_account",
    "get_account_by_alias",
    "init_account_tables",
    "latest_rev",
    "list_accounts",
    "list_events",
    "list_keepalive",
    "list_sessions",
    "load_credential",
    "log_keepalive",
    "now_iso",
    "remaining_quota",
    "release_quota",
    "rollback_credential",
    "save_credential",
    "set_status",
    "today_iso",
    "update_account",
    # 导入
    "describe",
    "has_login_material",
    "import_credential",
    "import_from_cookie_string",
    "import_from_entries",
    "import_from_headers",
    "parse_cookie_string",
    "redact",
    "redact_credential",
    "mask_value",
    # 账号池
    "Session",
    "SessionPool",
    # 保活
    "HeartbeatResult",
    "HeartbeatConfig",
    "HEARTBEATS",
    "PLATFORMS",
    "MAX_INTERVAL_MINUTES",
    "MIN_INTERVAL_MINUTES",
    "get_heartbeat",
    "next_delay_minutes",
    "next_delay_seconds",
    "run_heartbeat",
    "run_heartbeats",
    "schedule",
]
