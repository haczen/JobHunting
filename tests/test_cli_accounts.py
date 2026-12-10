"""CLI 账号与守护进程子命令测试 (全部离线, 不真跑长循环)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Iterator

import httpx
import pytest

from jobhunt import cli, db, vault
from jobhunt.accounts import store as acct_store
from jobhunt.adapters.base import PlatformAdapter
from jobhunt.config import Config
from jobhunt.models import JobRaw
from jobhunt.runner import KeepaliveRound
from jobhunt.scheduler import Scheduler, SniffResult

SECRET = "SECRET_TOKEN_VALUE"


@pytest.fixture()
def key(monkeypatch: pytest.MonkeyPatch) -> str:
    k = vault.generate_key()
    monkeypatch.setenv(vault.ENV_KEY, k)
    return k


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "jobs.db"


def seed_account(
    db_path: Path, key: str, alias: str = "主号", platform: str = "job51"
) -> int:
    conn = db.connect(str(db_path))
    try:
        return acct_store.add_account(
            conn,
            platform,
            alias,
            credential={"cookies": {"sid": SECRET}, "ua": "UA-1"},
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 参数解析
# ---------------------------------------------------------------------------


def test_parser_accounts_requires_subcommand() -> None:
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["accounts"])


def test_parser_accounts_list_defaults() -> None:
    args = cli.build_parser().parse_args(["accounts", "list"])
    assert args.func is cli.cmd_accounts_list
    assert args.platform is None
    assert args.status is None
    assert args.json is False


def test_parser_accounts_heartbeat_defaults() -> None:
    args = cli.build_parser().parse_args(["accounts", "heartbeat"])
    assert args.func is cli.cmd_accounts_heartbeat
    assert args.id is None
    assert args.due_only is False


def test_parser_accounts_heartbeat_with_id() -> None:
    args = cli.build_parser().parse_args(["accounts", "heartbeat", "--id", "3"])
    assert args.id == 3


def test_parser_daemon_defaults() -> None:
    args = cli.build_parser().parse_args(["daemon"])
    assert args.func is cli.cmd_daemon
    assert args.platform is None
    assert args.rounds is None
    assert args.interval_minutes is None
    assert args.json is False


def test_parser_daemon_platform_repeatable() -> None:
    args = cli.build_parser().parse_args(
        ["daemon", "--platform", "job51", "--platform", "zhipin"]
    )
    assert args.platform == ["job51", "zhipin"]


# ---------------------------------------------------------------------------
# 密钥
# ---------------------------------------------------------------------------


def test_resolve_key_prefers_env() -> None:
    assert cli.resolve_key(env={"JH_KEY": " from-env "}) == "from-env"


def test_resolve_key_falls_back_to_file(tmp_path: Path) -> None:
    key_file = tmp_path / ".jh_key"
    key_file.write_text("from-file\n", encoding="utf-8")
    assert cli.resolve_key(key_file=key_file, env={}) == "from-file"


def test_resolve_key_missing_raises(tmp_path: Path) -> None:
    with pytest.raises(cli.KeyMissingError) as exc:
        cli.resolve_key(key_file=tmp_path / "nope", env={})
    assert "JH_KEY" in str(exc.value)


def test_key_or_exit_reports_and_exits(tmp_path: Path) -> None:
    class Args:
        key_file = tmp_path / "nope"

    with pytest.raises(SystemExit) as exc:
        cli._key_or_exit(Args())
    assert exc.value.code == 1


def test_accounts_list_requires_key_when_missing(
    db_path: Path, tmp_path: Path, monkeypatch, capsys
) -> None:
    monkeypatch.delenv(vault.ENV_KEY, raising=False)
    monkeypatch.chdir(tmp_path)
    # list 不读密钥, 应正常输出
    code = cli.main(["--db", str(db_path), "accounts", "list"])
    assert code == 0
    assert "没有账号" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# accounts list
# ---------------------------------------------------------------------------


def test_accounts_list_masks_credentials(
    db_path: Path, key: str, capsys
) -> None:
    seed_account(db_path, key, "主号")
    code = cli.main(["--db", str(db_path), "accounts", "list"])

    assert code == 0
    out = capsys.readouterr().out
    assert "主号" in out
    assert "job51" in out
    assert SECRET not in out
    assert "cookies" not in out


def test_accounts_list_json_is_safe(db_path: Path, key: str, capsys) -> None:
    seed_account(db_path, key, "主号")
    code = cli.main(["--db", str(db_path), "accounts", "list", "--json"])

    assert code == 0
    raw = capsys.readouterr().out
    payload = json.loads(raw)
    assert len(payload) == 1
    assert payload[0]["alias"] == "主号"
    assert payload[0]["has_credential"] is True
    assert SECRET not in raw
    assert '"cookies"' not in raw
    assert "cred_blob" not in raw


def test_accounts_list_filters_by_platform(
    db_path: Path, key: str, capsys
) -> None:
    seed_account(db_path, key, "a", platform="job51")
    seed_account(db_path, key, "b", platform="zhipin")

    code = cli.main(
        ["--db", str(db_path), "accounts", "list", "--platform", "zhipin"]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "zhipin" in out
    assert "job51" not in out


def test_accounts_list_filters_by_status(
    db_path: Path, key: str, capsys
) -> None:
    aid = seed_account(db_path, key, "a")
    conn = db.connect(str(db_path))
    try:
        acct_store.update_account(conn, aid, status="need_login")
    finally:
        conn.close()

    code = cli.main(
        ["--db", str(db_path), "accounts", "list", "--status", "need_login"]
    )
    assert code == 0
    assert "need_login" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# accounts heartbeat
# ---------------------------------------------------------------------------


def test_accounts_heartbeat_ok(
    db_path: Path, key: str, monkeypatch, capsys
) -> None:
    aid = seed_account(db_path, key, "主号")
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(
                200, json={"status": "1", "code": 0, "data": {}}
            )
        )
    )
    monkeypatch.setattr(cli.acct_keepalive, "run_heartbeat", _beat_with(client))

    code = cli.main(["--db", str(db_path), "accounts", "heartbeat", "--id", str(aid)])

    client.close()
    assert code == 0
    out = capsys.readouterr().out
    assert "OK" in out
    assert SECRET not in out


def _beat_with(client: httpx.Client):
    """构造把注入客户端传给 run_heartbeat 的替身."""
    real = cli.acct_keepalive.run_heartbeat

    def beat(conn, account_id, *, key=None, **kwargs):
        return real(conn, account_id, client=client, key=key)

    return beat


def test_accounts_heartbeat_missing_key_exits(
    db_path: Path, monkeypatch, tmp_path: Path, capsys
) -> None:
    monkeypatch.delenv(vault.ENV_KEY, raising=False)
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit) as exc:
        cli.main(["--db", str(db_path), "accounts", "heartbeat", "--id", "1"])
    assert exc.value.code == 1
    assert "JH_KEY" in capsys.readouterr().err


def test_accounts_heartbeat_due_only(
    db_path: Path, key: str, monkeypatch, capsys
) -> None:
    aid = seed_account(db_path, key, "主号")
    conn = db.connect(str(db_path))
    try:
        acct_store.update_account(conn, aid, last_check="")
    finally:
        conn.close()

    seen: list[int] = []
    real = cli.acct_keepalive.run_heartbeat
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"status": "1", "code": 0})
        )
    )

    def beat(conn, account_id, *, key=None, **kwargs):
        seen.append(int(account_id))
        return real(conn, account_id, client=client, key=key)

    monkeypatch.setattr(cli.acct_keepalive, "run_heartbeat", beat)
    code = cli.main(
        ["--db", str(db_path), "accounts", "heartbeat", "--due-only", "--json"]
    )
    client.close()
    assert code == 0
    assert seen == [aid]


def test_accounts_heartbeat_unknown_id_reports(
    db_path: Path, key: str, capsys
) -> None:
    code = cli.main(["--db", str(db_path), "accounts", "heartbeat", "--id", "404"])
    assert code == 1
    assert "账号不存在" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# daemon
# ---------------------------------------------------------------------------


class FakeAdapter(PlatformAdapter):
    """固定返回一条职位的假适配器."""

    platform = "job51"

    def __init__(self, credential=None, client=None, **kwargs: Any) -> None:
        super().__init__(credential, client, **kwargs)

    def search(
        self, keyword: str, city: str = "", page: int = 1, page_size: int = 50
    ) -> list[JobRaw]:
        return [
            JobRaw(
                platform="job51",
                job_id="1",
                title="Python 后端",
                company="甲公司",
                city="上海",
                salary_text="20-30K",
            )
        ]


def test_daemon_runs_bounded_rounds(
    db_path: Path, key: str, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(
        cli,
        "Scheduler",
        lambda conn, cfg, **kw: Scheduler(
            conn,
            cfg,
            platforms=["job51"],
            adapter_factory=lambda platform, credential=None, **k: FakeAdapter(
                credential, k.pop("client", None), **k
            ),
            sleep=lambda _s: None,
            adapter_kwargs={},
            use_accounts=False,
        ),
    )
    monkeypatch.setattr(
        cli,
        "_default_keepalive_round",
        lambda conn, k, stop, rounds, **kw: [KeepaliveRound(skipped=True)],
    )

    code = cli.main(["--db", str(db_path), "daemon", "--rounds", "1"])

    assert code == 0
    out = capsys.readouterr().out
    assert "第 1 轮嗅探" in out
    assert "保活" in out

    conn = db.connect(str(db_path))
    try:
        assert db.count_jobs(conn) == 1
    finally:
        conn.close()


def test_daemon_json_output(
    db_path: Path, key: str, monkeypatch, capsys
) -> None:
    monkeypatch.setattr(
        cli,
        "Scheduler",
        lambda conn, cfg, **kw: Scheduler(
            conn,
            cfg,
            platforms=["job51"],
            adapter_factory=lambda platform, credential=None, **k: FakeAdapter(
                credential, k.pop("client", None), **k
            ),
            sleep=lambda _s: None,
            adapter_kwargs={},
            use_accounts=False,
        ),
    )
    monkeypatch.setattr(
        cli,
        "_default_keepalive_round",
        lambda conn, k, stop, rounds, **kw: [KeepaliveRound(skipped=True)],
    )

    code = cli.main(["--db", str(db_path), "daemon", "--rounds", "1", "--json"])

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["sniff"][0][0]["platform"] == "job51"
    assert payload["keepalive"][0] == []


def test_daemon_missing_key_exits(
    db_path: Path, monkeypatch, tmp_path: Path, capsys
) -> None:
    monkeypatch.delenv(vault.ENV_KEY, raising=False)
    monkeypatch.chdir(tmp_path)

    with pytest.raises(SystemExit) as exc:
        cli.main(["--db", str(db_path), "daemon", "--rounds", "1"])
    assert exc.value.code == 1
    assert "JH_KEY" in capsys.readouterr().err


def test_daemon_uses_key_file(
    db_path: Path, key: str, monkeypatch, tmp_path: Path, capsys
) -> None:
    monkeypatch.delenv(vault.ENV_KEY, raising=False)
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".jh_key").write_text(key, encoding="utf-8")

    monkeypatch.setattr(
        cli,
        "Scheduler",
        lambda conn, cfg, **kw: Scheduler(
            conn,
            cfg,
            platforms=["job51"],
            adapter_factory=lambda platform, credential=None, **k: FakeAdapter(
                credential, k.pop("client", None), **k
            ),
            sleep=lambda _s: None,
            adapter_kwargs={},
            use_accounts=False,
        ),
    )
    monkeypatch.setattr(
        cli,
        "_default_keepalive_round",
        lambda conn, k, stop, rounds, **kw: [],
    )

    code = cli.main(["--db", str(db_path), "daemon", "--rounds", "1"])
    assert code == 0
    assert "第 1 轮嗅探" in capsys.readouterr().out


def test_daemon_keyboard_interrupt_returns_130(
    db_path: Path, key: str, monkeypatch, capsys
) -> None:
    def boom(conn, cfg, **kw):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "Scheduler", boom)
    monkeypatch.setattr(
        cli,
        "_default_keepalive_round",
        lambda conn, k, stop, rounds, **kw: [],
    )

    code = cli.main(["--db", str(db_path), "daemon", "--rounds", "1"])
    assert code == 130


def test_daemon_leases_account_end_to_end(
    db_path: Path, key: str, monkeypatch, capsys
) -> None:
    """daemon 真实构造调度器 + 账号池, 只替换适配器工厂."""
    aid = seed_account(db_path, key, "主号")
    seen: list[Any] = []

    def fake_scheduler(conn, cfg, **kwargs):
        def factory(platform, credential=None, **kw):
            seen.append(credential)
            return FakeAdapter(credential, kw.pop("client", None), **kw)

        return Scheduler(
            conn,
            cfg,
            adapter_factory=factory,
            sleep=lambda _s: None,
            adapter_kwargs={},
            **kwargs,
        )

    monkeypatch.setattr(cli, "Scheduler", fake_scheduler)
    monkeypatch.setattr(
        cli,
        "_default_keepalive_round",
        lambda conn, k, stop, rounds, **kw: [],
    )

    code = cli.main(["--db", str(db_path), "daemon", "--rounds", "1"])

    assert code == 0
    assert seen and seen[0] is not None
    assert seen[0]["cookies"]["sid"] == SECRET
    out = capsys.readouterr().out
    assert f"账号 #{aid}" in out
    assert SECRET not in out
