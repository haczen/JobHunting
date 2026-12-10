"""CLI 参数解析与 main 分发测试 (不联网, 不启动服务)."""

from __future__ import annotations

import pytest

from jobhunt import cli


def test_parser_has_all_subcommands() -> None:
    parser = cli.build_parser()
    actions = [a for a in parser._actions if a.dest == "command"]
    assert actions
    assert set(actions[0].choices) == {
        "sniff",
        "rank",
        "resume",
        "serve",
        "accounts",
        "daemon",
    }


def test_parser_sniff_defaults() -> None:
    args = cli.build_parser().parse_args(["sniff"])
    assert args.func is cli.cmd_sniff
    assert args.platform is None
    assert args.page_size == 50
    assert args.max_pages == 1
    assert args.rounds == 1
    assert args.use_intents is False


def test_parser_sniff_platform_repeatable() -> None:
    args = cli.build_parser().parse_args(
        ["sniff", "--platform", "job51", "--platform", "zhipin"]
    )
    assert args.platform == ["job51", "zhipin"]


def test_parser_rejects_unknown_platform() -> None:
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["sniff", "--platform", "nope"])


def test_parser_rank_defaults() -> None:
    args = cli.build_parser().parse_args(["rank"])
    assert args.func is cli.cmd_rank
    assert args.limit == 20
    assert args.status == "active"
    assert args.no_filter is False


def test_parser_resume_requires_platform_and_job_id() -> None:
    args = cli.build_parser().parse_args(
        ["resume", "--platform", "job51", "--job-id", "1"]
    )
    assert args.func is cli.cmd_resume
    assert args.platform == "job51"
    assert args.job_id == "1"
    assert args.use_llm is False

    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["resume", "--platform", "job51"])


def test_parser_serve_defaults() -> None:
    args = cli.build_parser().parse_args(["serve"])
    assert args.func is cli.cmd_serve
    assert args.host == "127.0.0.1"
    assert args.port == 8000


def test_parser_requires_subcommand() -> None:
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args([])


def test_main_dispatches_and_returns_exit_code(monkeypatch) -> None:
    def fake(argv=None):
        return 7

    parser = _Parser(fake)
    monkeypatch.setattr(cli, "build_parser", lambda: parser)

    assert cli.main(["rank"]) == 7
    assert parser.received == [["rank"]]


class _Parser:
    """最小替身: 记录 parse_args 收到的 argv 并返回可调用对象."""

    def __init__(self, func) -> None:
        self._func = func
        self.received: list[object] = []

    def parse_args(self, argv=None):
        self.received.append(argv)

        class _Args:
            pass

        args = _Args()
        args.func = self._func
        return args


def test_main_handles_keyboard_interrupt(monkeypatch) -> None:
    def boom(argv=None):
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "build_parser", lambda: _Parser(boom))
    assert cli.main([]) == 130


def test_web_app_ref_points_at_factory() -> None:
    assert cli.WEB_APP_REF == "jobhunt.web.app:create_app"


def test_serve_does_not_import_web_module(monkeypatch) -> None:
    import sys

    monkeypatch.delitem(sys.modules, "jobhunt.web", raising=False)
    monkeypatch.delitem(sys.modules, "jobhunt.web.app", raising=False)
    captured = {}

    def fake_run(app_ref, *, host, port, reload, log_level):
        captured.update(
            app_ref=app_ref, host=host, port=port, reload=reload, log_level=log_level
        )

    monkeypatch.setattr(cli, "_uvicorn_run", fake_run)

    code = cli.main(["serve", "--host", "0.0.0.0", "--port", "9000", "--reload"])

    assert code == 0
    assert captured == {
        "app_ref": "jobhunt.web.app:create_app",
        "host": "0.0.0.0",
        "port": 9000,
        "reload": True,
        "log_level": "info",
    }
    assert "jobhunt.web.app" not in sys.modules


def test_uvicorn_run_uses_factory(monkeypatch) -> None:
    import uvicorn

    seen = {}

    def fake_uvicorn_run(app, **kwargs):
        seen["app"] = app
        seen.update(kwargs)

    monkeypatch.setattr(uvicorn, "run", fake_uvicorn_run)
    cli._uvicorn_run("pkg:factory", host="h", port=1, reload=False, log_level="warn")

    assert seen["app"] == "pkg:factory"
    assert seen["factory"] is True
    assert seen["port"] == 1
