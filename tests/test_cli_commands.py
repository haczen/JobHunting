"""CLI 子命令行为测试: 使用内存库与假适配器, 不联网."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from jobhunt import cli, db
from jobhunt.adapters.base import PlatformAdapter
from jobhunt.config import Config
from jobhunt.models import JobRaw, ProfileItem, ProfileSkill
from jobhunt.scheduler import Scheduler


class FakeAdapter(PlatformAdapter):
    """固定返回两条职位的假适配器."""

    platform = "job51"

    def __init__(self, credential=None, client=None, **kwargs: Any) -> None:
        super().__init__(credential, client, **kwargs)
        self.jobs = [
            JobRaw(
                platform="job51",
                job_id="1",
                title="Python 后端工程师",
                company="甲公司",
                city="上海",
                salary_text="20-30K",
                degree="本科",
                experience="3-5年",
                hr_active="在线",
                company_size="500-999人",
                tags=["Python", "MySQL"],
                jd_text="熟悉 Python、MySQL、Redis",
            ),
            JobRaw(
                platform="job51",
                job_id="2",
                title="Java 开发",
                company="乙公司",
                city="北京",
                salary_text="8-10K",
                degree="大专",
                experience="1-3年",
                hr_active="离线",
                company_size="20人以下",
                tags=["Java"],
                jd_text="熟悉 Java、Spring",
            ),
        ]

    def search(self, keyword: str, city: str = "", page: int = 1, page_size: int = 50):
        return list(self.jobs)


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "jobs.db"


def seed(db_path: Path) -> None:
    """往库里写入职位与画像."""
    conn = db.connect(str(db_path))
    try:
        for job in FakeAdapter().jobs:
            db.upsert_job(conn, job)
        db.add_profile_skill(conn, "Python", level="熟练", years=3)
        db.add_profile_skill(conn, "MySQL")
        db.add_profile_item(
            conn,
            "project",
            title="订单系统",
            body="使用 Python 与 MySQL 重构订单系统",
            skills=["Python", "MySQL"],
            start="2021",
            end="2023",
        )
        db.add_intent(conn, keyword="Python", city="上海", salary_min=15000)
    finally:
        conn.close()


def patch_scheduler(monkeypatch) -> None:
    """让 cli 内部的 Scheduler 使用假适配器且不真实睡眠."""

    def fake_factory(platform, credential=None, *, client=None, **kwargs):
        return FakeAdapter(credential, None, **kwargs)

    def factory(conn, config, **kwargs):
        kwargs.pop("adapter_factory", None)
        return Scheduler(
            conn,
            config,
            adapter_factory=fake_factory,
            sleep=lambda _s: None,
            adapter_kwargs={},
            **kwargs,
        )

    monkeypatch.setattr(cli, "Scheduler", factory)


def test_cmd_sniff_imports_jobs(db_path: Path, monkeypatch, capsys) -> None:
    patch_scheduler(monkeypatch)
    code = cli.main(["--db", str(db_path), "sniff", "--platform", "job51"])

    assert code == 0
    out = capsys.readouterr().out
    assert "新增 2" in out

    conn = db.connect(str(db_path))
    try:
        assert db.count_jobs(conn) == 2
    finally:
        conn.close()


def test_cmd_sniff_json_output(db_path: Path, monkeypatch, capsys) -> None:
    patch_scheduler(monkeypatch)
    code = cli.main(
        ["--db", str(db_path), "sniff", "--platform", "job51", "--json"]
    )

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload[0][0]["platform"] == "job51"
    assert payload[0][0]["added"] == 2


def test_cmd_sniff_multiple_rounds(db_path: Path, monkeypatch, capsys) -> None:
    patch_scheduler(monkeypatch)
    code = cli.main(
        [
            "--db",
            str(db_path),
            "sniff",
            "--platform",
            "job51",
            "--rounds",
            "2",
            "--interval-minutes",
            "1",
        ]
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "第 1 轮" in out and "第 2 轮" in out


def test_cmd_sniff_uses_intents(db_path: Path, monkeypatch, capsys) -> None:
    seed(db_path)
    patch_scheduler(monkeypatch)
    code = cli.main(
        ["--db", str(db_path), "sniff", "--platform", "job51", "--use-intents"]
    )
    assert code == 0
    assert "Python" in capsys.readouterr().out


def test_cmd_sniff_reports_platform_errors(db_path: Path, monkeypatch, capsys) -> None:
    def factory(conn, config, **kwargs):
        kwargs.pop("adapter_factory", None)
        return Scheduler(
            conn,
            config,
            adapter_factory=lambda platform, credential=None, **kw: _Boom(
                credential, kw.pop("client", None), **kw
            ),
            sleep=lambda _s: None,
            adapter_kwargs={},
            **kwargs,
        )

    monkeypatch.setattr(cli, "Scheduler", factory)
    code = cli.main(["--db", str(db_path), "sniff", "--platform", "job51"])

    assert code == 1
    assert "错误" in capsys.readouterr().out


class _Boom(PlatformAdapter):
    platform = "job51"

    def search(self, keyword: str, city: str = "", page: int = 1, page_size: int = 50):
        raise NotImplementedError("暂不可用")


def test_cmd_rank_sorts_and_prints(db_path: Path, capsys) -> None:
    seed(db_path)
    code = cli.main(["--db", str(db_path), "rank", "--no-filter"])

    assert code == 0
    lines = [l for l in capsys.readouterr().out.splitlines() if l.strip()]
    assert len(lines) == 2
    assert "Python 后端工程师" in lines[0]


def test_cmd_rank_filters_by_city(db_path: Path, capsys) -> None:
    seed(db_path)
    code = cli.main(["--db", str(db_path), "rank", "--city", "上海"])

    assert code == 0
    out = capsys.readouterr().out
    assert "Python 后端工程师" in out
    assert "Java 开发" not in out


def test_cmd_rank_json_output(db_path: Path, capsys) -> None:
    seed(db_path)
    code = cli.main(["--db", str(db_path), "rank", "--json", "--no-filter"])

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload[0]["job_id"] == "1"
    assert "score" in payload[0]


def test_cmd_rank_with_intent_id(db_path: Path, capsys) -> None:
    seed(db_path)
    conn = db.connect(str(db_path))
    try:
        intent_id = db.list_intents(conn)[0].id
    finally:
        conn.close()

    code = cli.main(["--db", str(db_path), "rank", "--intent-id", str(intent_id)])
    assert code == 0


def test_cmd_rank_missing_intent_id(db_path: Path) -> None:
    seed(db_path)
    with pytest.raises(SystemExit):
        cli.main(["--db", str(db_path), "rank", "--intent-id", "999"])


def test_cmd_rank_empty_db(db_path: Path, capsys) -> None:
    code = cli.main(["--db", str(db_path), "rank"])
    assert code == 0
    assert "没有符合条件" in capsys.readouterr().out


def test_cmd_resume_writes_markdown(db_path: Path, tmp_path: Path, capsys) -> None:
    seed(db_path)
    out = tmp_path / "out" / "resume.md"
    code = cli.main(
        [
            "--db",
            str(db_path),
            "resume",
            "--platform",
            "job51",
            "--job-id",
            "1",
            "--out",
            str(out),
        ]
    )

    assert code == 0
    assert out.exists()
    text = out.read_text(encoding="utf-8")
    assert "个人简历" in text
    assert "Python" in text
    assert "简历已生成" in capsys.readouterr().out

    conn = db.connect(str(db_path))
    try:
        versions = db.list_resume_versions(conn, platform="job51", job_id="1")
        assert len(versions) == 1
        assert versions[0]["path"] == str(out)
    finally:
        conn.close()


def test_cmd_resume_json_output(db_path: Path, tmp_path: Path, capsys) -> None:
    seed(db_path)
    out = tmp_path / "r.md"
    code = cli.main(
        [
            "--db",
            str(db_path),
            "resume",
            "--platform",
            "job51",
            "--job-id",
            "1",
            "--out",
            str(out),
            "--json",
        ]
    )

    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["path"] == str(out)
    assert payload["used_llm"] is False


def test_cmd_resume_unknown_job(db_path: Path, capsys) -> None:
    seed(db_path)
    code = cli.main(
        ["--db", str(db_path), "resume", "--platform", "job51", "--job-id", "404"]
    )

    assert code == 1
    assert "岗位不存在" in capsys.readouterr().err


def test_cmd_resume_default_path(db_path: Path, tmp_path: Path, monkeypatch) -> None:
    seed(db_path)
    monkeypatch.chdir(tmp_path)
    code = cli.main(
        ["--db", str(db_path), "resume", "--platform", "job51", "--job-id", "1"]
    )

    assert code == 0
    assert (tmp_path / "resumes" / "job51_1.md").exists()


def test_cmd_resume_use_llm_with_fallback(db_path: Path, tmp_path: Path, capsys, monkeypatch) -> None:
    seed(db_path)
    out = tmp_path / "r.md"

    import jobhunt.resume.builder as builder

    def broken_chat(messages):
        raise RuntimeError("LLM 不可用")

    monkeypatch.setattr(builder, "default_chat", broken_chat)

    code = cli.main(
        [
            "--db",
            str(db_path),
            "resume",
            "--platform",
            "job51",
            "--job-id",
            "1",
            "--out",
            str(out),
            "--use-llm",
        ]
    )

    # LLM 不可用时回退为未改写版本, 命令仍然成功
    assert code == 0
    assert out.exists()
    assert "回退原因" in capsys.readouterr().out


def test_load_config_from_explicit_path(tmp_path: Path, db_path: Path, capsys) -> None:
    cfg = tmp_path / "config.toml"
    cfg.write_text(
        f'db_path = "{db_path.as_posix()}"\n[scheduler]\nsniff_interval_minutes = 5\n',
        encoding="utf-8",
    )
    code = cli.main(["--config", str(cfg), "rank"])
    assert code == 0


def test_main_module_run(monkeypatch) -> None:
    from jobhunt import __main__ as entry

    seen = {}

    def fake_main(argv=None):
        seen["argv"] = argv
        return 3

    monkeypatch.setattr(entry, "main", fake_main)
    assert entry.run(["rank"]) == 3
    assert seen["argv"] == ["rank"]
