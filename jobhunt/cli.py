"""命令行入口: ``sniff`` / ``rank`` / ``resume`` / ``serve`` / ``accounts`` / ``daemon``.

用法::

    python -m jobhunt.cli sniff --platform job51 --keyword Python
    python -m jobhunt.cli rank --city 上海 --limit 20
    python -m jobhunt.cli resume --platform job51 --job-id 100001
    python -m jobhunt.cli serve --host 127.0.0.1 --port 8000
    python -m jobhunt.cli accounts list
    python -m jobhunt.cli accounts heartbeat --id 1
    python -m jobhunt.cli daemon --interval-minutes 30

``main(argv)`` 接收显式参数列表, 便于测试; 不传时读取 ``sys.argv``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Sequence

from . import db
from .accounts import keepalive as acct_keepalive
from .accounts import store as acct_store
from .adapters import ADAPTERS
from .config import Config, load_config
from .match.filters import check_job
from .match.scoring import rank_jobs
from .models import Intent, Job, Profile
from .resume.builder import build_docx, build_resume
from .scheduler import Scheduler
from .vault import ENV_KEY

#: 默认简历输出目录
DEFAULT_RESUME_DIR = "resumes"

#: Web 应用工厂 (由 ``jobhunt.web.app`` 提供, 延迟导入)
WEB_APP_REF = "jobhunt.web.app:create_app"

#: 密钥文件默认名 (相对当前工作目录)
KEY_FILE_NAME = ".jh_key"


class KeyMissingError(Exception):
    """环境变量与密钥文件都取不到密钥."""


# ---------------------------------------------------------------------------
# 参数解析
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """构造 argparse 解析器 (含全部子命令)."""
    parser = argparse.ArgumentParser(
        prog="jobhunt",
        description="求职岗位嗅探、排序与定制简历生成",
    )
    parser.add_argument(
        "--config", default=None, help="配置文件路径 (默认 ./config.toml)"
    )
    parser.add_argument(
        "--db", default=None, help="SQLite 数据库路径 (默认取配置 db_path)"
    )
    parser.add_argument(
        "--key-file",
        default=None,
        help=f"凭证加密密钥文件 (默认 ./{KEY_FILE_NAME}; 环境变量 {ENV_KEY} 优先)",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    # -- sniff ---------------------------------------------------------
    sniff = sub.add_parser("sniff", help="按意向调用适配器嗅探并入库")
    sniff.add_argument(
        "--platform",
        action="append",
        choices=sorted(ADAPTERS),
        help="平台, 可重复; 默认 job51",
    )
    sniff.add_argument("--keyword", default="", help="搜索关键词")
    sniff.add_argument("--city", default="", help="城市")
    sniff.add_argument("--page-size", type=int, default=50, help="每页条数")
    sniff.add_argument("--max-pages", type=int, default=1, help="最多翻页数")
    sniff.add_argument(
        "--use-intents",
        action="store_true",
        help="使用库内 intents 表的关键词/城市组合",
    )
    sniff.add_argument(
        "--rounds", type=int, default=1, help="轮次 (1 表示只跑一次)"
    )
    sniff.add_argument(
        "--interval-minutes",
        type=float,
        default=None,
        help="多轮之间的间隔分钟 (默认取配置)",
    )
    sniff.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    sniff.set_defaults(func=cmd_sniff)

    # -- rank ----------------------------------------------------------
    rank = sub.add_parser("rank", help="对库内岗位按综合分排序输出")
    rank.add_argument("--platform", default=None, help="只排序某平台")
    rank.add_argument("--keyword", default="", help="关键词过滤")
    rank.add_argument("--city", default="", help="城市过滤")
    rank.add_argument("--degree", default="", help="学历要求")
    rank.add_argument("--salary-min", type=int, default=None, help="期望月薪下限")
    rank.add_argument(
        "--intent-id", type=int, default=None, help="使用库内指定意向 id"
    )
    rank.add_argument("--experience-years", type=float, default=None)
    rank.add_argument("--status", default="active", help="岗位状态 (默认 active)")
    rank.add_argument("--limit", type=int, default=20, help="输出条数")
    rank.add_argument(
        "--no-filter", action="store_true", help="不做硬条件过滤"
    )
    rank.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    rank.set_defaults(func=cmd_rank)

    # -- resume --------------------------------------------------------
    resume = sub.add_parser("resume", help="为指定岗位生成定制简历")
    resume.add_argument("--platform", required=True, help="平台标识")
    resume.add_argument("--job-id", required=True, help="岗位 id")
    resume.add_argument("--out", default=None, help="Markdown 输出路径")
    resume.add_argument("--title", default="个人简历", help="简历标题")
    resume.add_argument("--max-items", type=int, default=6, help="最多条目数")
    resume.add_argument(
        "--use-llm", action="store_true", help="启用 LLM 改写措辞"
    )
    resume.add_argument(
        "--docx", action="store_true", help="同时导出 DOCX (需 python-docx)"
    )
    resume.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    resume.set_defaults(func=cmd_resume)

    # -- serve ---------------------------------------------------------
    serve = sub.add_parser("serve", help="启动 Web 看板 (uvicorn)")
    serve.add_argument("--host", default="127.0.0.1", help="监听地址")
    serve.add_argument("--port", type=int, default=8000, help="监听端口")
    serve.add_argument("--reload", action="store_true", help="开启热重载")
    serve.add_argument("--log-level", default="info", help="uvicorn 日志级别")
    serve.set_defaults(func=cmd_serve)

    # -- accounts ------------------------------------------------------
    accounts = sub.add_parser("accounts", help="账号托管: 列表与心跳")
    accounts_sub = accounts.add_subparsers(dest="accounts_command", required=True)

    accounts_list = accounts_sub.add_parser(
        "list", help="列出账号 (只显示脱敏信息)"
    )
    accounts_list.add_argument("--platform", default=None, help="只列某平台")
    accounts_list.add_argument("--status", default=None, help="只列某状态")
    accounts_list.add_argument("--json", action="store_true", help="以 JSON 输出")
    accounts_list.set_defaults(func=cmd_accounts_list)

    accounts_beat = accounts_sub.add_parser("heartbeat", help="对账号执行一次心跳")
    accounts_beat.add_argument(
        "--id", type=int, default=None, help="账号 id; 省略时对所有账号心跳"
    )
    accounts_beat.add_argument(
        "--due-only", action="store_true", help="只心跳到期的账号"
    )
    accounts_beat.add_argument("--json", action="store_true", help="以 JSON 输出")
    accounts_beat.set_defaults(func=cmd_accounts_heartbeat)

    # -- daemon --------------------------------------------------------
    daemon = sub.add_parser(
        "daemon", help="常驻: 定时嗅探 + 账号保活 (Ctrl+C 退出)"
    )
    daemon.add_argument(
        "--platform",
        action="append",
        choices=sorted(ADAPTERS),
        help="平台, 可重复; 默认 job51",
    )
    daemon.add_argument("--keyword", default="", help="搜索关键词")
    daemon.add_argument("--city", default="", help="城市")
    daemon.add_argument("--page-size", type=int, default=50, help="每页条数")
    daemon.add_argument("--max-pages", type=int, default=1, help="最多翻页数")
    daemon.add_argument(
        "--use-intents", action="store_true", help="使用库内意向关键词/城市"
    )
    daemon.add_argument(
        "--interval-minutes",
        type=float,
        default=None,
        help="嗅探间隔分钟 (默认取配置)",
    )
    daemon.add_argument(
        "--heartbeat-interval-seconds",
        type=float,
        default=None,
        help="心跳间隔秒 (默认 20-40 分钟随机抖动)",
    )
    daemon.add_argument(
        "--rounds",
        type=int,
        default=None,
        help="最多跑几轮 (省略表示常驻; 测试用有限值)",
    )
    daemon.add_argument("--json", action="store_true", help="以 JSON 输出")
    daemon.set_defaults(func=cmd_daemon)

    return parser


# ---------------------------------------------------------------------------
# 公共工具
# ---------------------------------------------------------------------------


def _load_config(args: argparse.Namespace) -> Config:
    """按 ``--config`` 加载配置 (缺省时读当前目录 config.toml)."""
    return load_config(args.config)


def _open_db(args: argparse.Namespace) -> tuple[Any, Config]:
    """打开数据库连接, 返回 ``(conn, config)``."""
    cfg = _load_config(args)
    path = getattr(args, "db", None) or cfg.db_path
    return db.connect(path), cfg


def _load_profile(conn: Any) -> Profile:
    """从库内读取技能与经历, 组装成 :class:`Profile`."""
    return Profile(
        skills=db.list_profile_skills(conn),
        items=db.list_profile_items(conn),
    )


def _build_intent(conn: Any, args: argparse.Namespace) -> Intent:
    """按 ``--intent-id`` 或过滤参数构造求职意向."""
    intent_id = getattr(args, "intent_id", None)
    if intent_id is not None:
        for intent in db.list_intents(conn):
            if intent.id == intent_id:
                return intent
        raise SystemExit(f"意向不存在: id={intent_id}")
    return Intent(
        keyword=getattr(args, "keyword", "") or "",
        city=getattr(args, "city", "") or "",
        salary_min=getattr(args, "salary_min", None),
        degree=getattr(args, "degree", "") or "",
    )


def _print(text: str = "", *, file: Any = None) -> None:
    """输出一行文本 (统一入口, 便于测试替换)."""
    print(text, file=file or sys.stdout)


# ---------------------------------------------------------------------------
# 密钥
# ---------------------------------------------------------------------------


def resolve_key(
    *,
    key_file: str | Path | None = None,
    env: Any = None,
) -> str:
    """读取凭证加密密钥: 环境变量 ``JH_KEY`` 优先, 其次 ``.jh_key`` 文件.

    :param key_file: 密钥文件路径; ``None`` 时用当前目录 ``.jh_key``.
    :param env: 环境变量映射 (测试可注入), ``None`` 时用 ``os.environ``.
    :raises KeyMissingError: 两者都没有.
    """
    environ = os.environ if env is None else env
    raw = environ.get(ENV_KEY, "")
    if raw and str(raw).strip():
        return str(raw).strip()

    path = Path(key_file) if key_file is not None else Path(KEY_FILE_NAME)
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        text = ""
    if text:
        return text

    raise KeyMissingError(
        f"缺少凭证加密密钥: 请设置环境变量 {ENV_KEY} 或在 {path} 写入密钥"
        f" (可用 python -c \"from jobhunt.vault import generate_key;"
        f" print(generate_key())\" 生成)"
    )


def _key_or_exit(args: argparse.Namespace) -> str:
    """按命令行参数/环境变量/文件取密钥, 缺失时报错退出."""
    try:
        return resolve_key(key_file=getattr(args, "key_file", None))
    except KeyMissingError as exc:
        _print(str(exc), file=sys.stderr)
        raise SystemExit(1) from exc


# ---------------------------------------------------------------------------
# 账号展示
# ---------------------------------------------------------------------------


def _account_row(account: Any) -> dict[str, Any]:
    """把账号元数据整理成脱敏后的展示字典 (绝不含凭证值)."""
    data = account.public()
    data.pop("daily_quota", None)
    data.pop("used_today", None)
    data["remaining"] = {
        str(k): int(v) for k, v in (data.get("remaining") or {}).items()
    }
    return data


def _format_account_line(row: dict[str, Any]) -> str:
    """把一行账号信息渲染成单行文本."""
    alias = row.get("alias") or "-"
    cred = "有" if row.get("has_credential") else "无"
    remaining = row.get("remaining") or {}
    search_left = remaining.get("search", 0)
    return (
        f"#{row.get('id')} {row.get('platform') or '-'} | {alias} | "
        f"状态 {row.get('status') or '-'} | 健康 "
        f"{float(row.get('health_score') or 0):.1f} | 凭证 {cred} | "
        f"search 余 {search_left} | 上次检查 {row.get('last_check') or '-'}"
    )


# ---------------------------------------------------------------------------
# 子命令实现
# ---------------------------------------------------------------------------


def cmd_sniff(args: argparse.Namespace) -> int:
    """嗅探并入库, 打印每轮汇总."""
    conn, cfg = _open_db(args)
    try:
        platforms = args.platform or None
        # 有密钥就允许租号嗅探; 没有密钥则退回匿名模式, 不报错
        try:
            key: str | None = resolve_key(key_file=getattr(args, "key_file", None))
        except KeyMissingError:
            key = None
        scheduler = Scheduler(
            conn,
            cfg,
            platforms=platforms,
            key=key,
            use_accounts=key is not None,
        )
        intents = db.list_intents(conn) if args.use_intents else None
        rounds = max(1, int(args.rounds))
        history = scheduler.run_forever(
            interval_minutes=args.interval_minutes,
            iterations=rounds,
            keyword=args.keyword,
            city=args.city,
            page_size=args.page_size,
            max_pages=args.max_pages,
            intents=intents,
        )
    finally:
        conn.close()

    if args.json:
        payload = [
            [r.as_dict() for r in results] for results in history
        ]
        _print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for idx, results in enumerate(history, start=1):
            _print(f"== 第 {idx} 轮 ==")
            for r in results:
                line = (
                    f"{r.platform} | {r.keyword or '-'} | {r.city or '-'} | "
                    f"抓取 {r.fetched} 新增 {r.added} 更新 {r.updated}"
                )
                if r.paused:
                    line += " | 已暂停"
                if r.error:
                    line += f" | 错误: {r.error}"
                _print(line)

    flat = [r for results in history for r in results]
    return 0 if any(r.ok for r in flat) or not flat else 1


def cmd_rank(args: argparse.Namespace) -> int:
    """读取库内岗位, 打分排序并输出."""
    conn, _ = _open_db(args)
    try:
        intent = _build_intent(conn, args)
        profile = _load_profile(conn)
        jobs: list[Job] = db.query_jobs(
            conn,
            platform=args.platform,
            city=args.city or None,
            keyword=args.keyword or None,
            degree=args.degree or None,
            salary_min=intent.salary_min,
            status=args.status or None,
            limit=1000,
        )
    finally:
        conn.close()

    if not args.no_filter:
        jobs = [job for job in jobs if check_job(job, intent).ok]

    ranked = rank_jobs(
        jobs,
        profile,
        intent,
        experience_years=args.experience_years,
    )[: max(0, int(args.limit))]

    if args.json:
        payload = [
            {
                "score": info["score"],
                "hit_skills": info["hit_skills"],
                "missing_skills": info["missing_skills"],
                "reasons": info["reasons"],
                "platform": job.platform,
                "job_id": job.job_id,
                "title": job.title,
                "company": job.company,
                "city": job.city,
                "salary_text": job.salary_text,
                "url": job.url,
            }
            for job, info in ranked
        ]
        _print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if not ranked:
            _print("没有符合条件的岗位")
        for job, info in ranked:
            _print(
                f"[{info['score']:5.1f}] {job.city or '-':<6} | "
                f"{job.title or '-'} | {job.company or '-'} | "
                f"{job.salary_text or '面议'} | {job.url}"
            )
    return 0


def cmd_resume(args: argparse.Namespace) -> int:
    """为指定岗位生成定制简历并落盘."""
    conn, _ = _open_db(args)
    try:
        job = db.get_job(conn, args.platform, args.job_id)
        if job is None:
            _print(
                f"岗位不存在: {args.platform}/{args.job_id}",
                file=sys.stderr,
            )
            return 1
        profile = _load_profile(conn)
        result = build_resume(
            profile,
            job,
            use_llm=args.use_llm,
            max_items=args.max_items,
            title=args.title,
        )
        out_path = Path(
            args.out
            or Path(DEFAULT_RESUME_DIR) / f"{args.platform}_{args.job_id}.md"
        )
        if str(out_path.parent) not in ("", "."):
            out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(result.markdown, encoding="utf-8")
        db.add_resume_version(
            conn,
            args.platform,
            args.job_id,
            path=str(out_path),
            md_text=result.markdown,
        )
    finally:
        conn.close()

    docx_path = ""
    if args.docx:
        candidate = out_path.with_suffix(".docx")
        if build_docx(result.markdown, candidate):
            docx_path = str(candidate)

    if args.json:
        _print(
            json.dumps(
                {
                    "path": str(out_path),
                    "docx": docx_path,
                    "used_llm": result.used_llm,
                    "fallback_reason": result.fallback_reason,
                    "items": len(result.items),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        _print(f"简历已生成: {out_path}")
        if docx_path:
            _print(f"DOCX: {docx_path}")
        if result.fallback_reason:
            _print(f"回退原因: {result.fallback_reason}")
    return 0


def _uvicorn_run(
    app_ref: str,
    *,
    host: str,
    port: int,
    reload: bool,
    log_level: str,
) -> None:
    """延迟导入 uvicorn 并启动应用工厂 (测试中可被替换)."""
    import uvicorn

    uvicorn.run(
        app_ref,
        factory=True,
        host=host,
        port=port,
        reload=reload,
        log_level=log_level,
    )


def cmd_serve(args: argparse.Namespace) -> int:
    """启动 Web 看板; 应用模块在真正运行时才导入."""
    _uvicorn_run(
        WEB_APP_REF,
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level=args.log_level,
    )
    return 0


def cmd_accounts_list(args: argparse.Namespace) -> int:
    """列出账号 (只显示脱敏元数据)."""
    conn, _ = _open_db(args)
    try:
        accounts = acct_store.list_accounts(
            conn,
            platform=getattr(args, "platform", None),
            status=getattr(args, "status", None),
        )
        rows = [_account_row(a) for a in accounts]
    finally:
        conn.close()

    if getattr(args, "json", False):
        _print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        if not rows:
            _print("没有账号")
        for row in rows:
            _print(_format_account_line(row))
    return 0


def cmd_accounts_heartbeat(args: argparse.Namespace) -> int:
    """对账号执行一次 L1 心跳."""
    key = _key_or_exit(args)
    conn, _ = _open_db(args)
    results: list[Any] = []
    missing = 0
    try:
        account_id = getattr(args, "id", None)
        if account_id is not None:
            ids = [int(account_id)]
        elif getattr(args, "due_only", False):
            ids = acct_keepalive.due_accounts(conn, now_ts=time.time())
        else:
            ids = [
                int(a.id)
                for a in acct_store.list_accounts(conn)
                if a.id is not None
            ]
        for aid in ids:
            try:
                results.append(
                    acct_keepalive.run_heartbeat(conn, aid, key=key)
                )
            except ValueError as exc:
                missing += 1
                _print(str(exc), file=sys.stderr)
    finally:
        conn.close()

    if getattr(args, "json", False):
        _print(
            json.dumps(
                [r.as_dict() for r in results], ensure_ascii=False, indent=2
            )
        )
    else:
        if not results:
            _print("没有需要心跳的账号")
        for result in results:
            flag = "OK" if result.ok else "FAIL"
            line = (
                f"#{result.account_id} {result.platform or '-'} | {flag} | "
                f"{result.kind} | {result.note or '-'}"
            )
            if result.http_status is not None:
                line += f" | HTTP {result.http_status}"
            _print(line)
    if missing and not results:
        return 1
    return 0 if all(r.ok for r in results) else 1


def _default_keepalive_round(
    conn: Any,
    key: str,
    stop_event: Any,
    rounds: int | None,
    *,
    interval_seconds: float | None = None,
    is_paused: Any = None,
) -> list[Any]:
    """跑保活循环 (daemon 内部使用, 可被测试替换)."""
    from .runner import run_keepalive_loop

    return run_keepalive_loop(
        conn,
        key,
        stop_event=stop_event,
        max_rounds=rounds,
        interval_seconds=interval_seconds,
        is_paused=is_paused,
    )


def cmd_daemon(args: argparse.Namespace) -> int:
    """常驻: 定时嗅探 + 账号保活循环, Ctrl+C 退出.

    ``--rounds`` 给有限值时跑完即返回 (测试用), 否则一直跑到 Ctrl+C.
    保活循环在独立线程 + 独立连接里跑, 避免与嗅探共享 SQLite 连接.
    """
    import threading

    key = _key_or_exit(args)
    cfg = _load_config(args)
    db_path = getattr(args, "db", None) or cfg.db_path
    rounds = getattr(args, "rounds", None)
    rounds = int(rounds) if rounds is not None else None

    stop_event = threading.Event()
    beat_rounds: list[Any] = []
    conn = db.connect(db_path)
    history: list[list[Any]] = []

    from .accounts.pool import SessionPool

    try:
        pool = SessionPool(conn, key=key)
    except Exception as exc:  # noqa: BLE001 - 账号池建不起来时退回匿名模式
        _print(f"账号池初始化失败, 退回匿名模式: {exc}", file=sys.stderr)
        pool = None

    def _beat() -> None:
        conn2 = db.connect(db_path)
        try:
            beat_rounds.extend(
                _default_keepalive_round(
                    conn2,
                    key,
                    stop_event,
                    rounds,
                    interval_seconds=args.heartbeat_interval_seconds,
                    is_paused=(
                        (lambda: bool(pool.paused)) if pool is not None else None
                    ),
                )
            )
        except Exception as exc:  # noqa: BLE001 - 保活线程异常不影响嗅探
            _print(f"保活循环异常: {exc}", file=sys.stderr)
        finally:
            conn2.close()

    beat_thread = threading.Thread(
        target=_beat, name="jobhunt-keepalive", daemon=True
    )
    beat_thread.start()

    try:
        scheduler = Scheduler(
            conn,
            cfg,
            platforms=args.platform or None,
            key=key,
            pool=pool,
        )
        intents = db.list_intents(conn) if args.use_intents else None
        history = scheduler.run_forever(
            interval_minutes=args.interval_minutes,
            iterations=rounds,
            stop_event=stop_event,
            keyword=args.keyword,
            city=args.city,
            page_size=args.page_size,
            max_pages=args.max_pages,
            intents=intents,
        )
    finally:
        stop_event.set()
        conn.close()
        beat_thread.join(timeout=10.0)

    if getattr(args, "json", False):
        _print(
            json.dumps(
                {
                    "sniff": [
                        [r.as_dict() for r in results] for results in history
                    ],
                    "keepalive": [
                        [r.as_dict() for r in round_.results]
                        for round_ in beat_rounds
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        for idx, results in enumerate(history, start=1):
            _print(f"== 第 {idx} 轮嗅探 ==")
            for r in results:
                line = (
                    f"{r.platform} | {r.keyword or '-'} | {r.city or '-'} | "
                    f"抓取 {r.fetched} 新增 {r.added} 更新 {r.updated}"
                )
                if r.account_id is not None:
                    line += f" | 账号 #{r.account_id}"
                if r.paused:
                    line += " | 已暂停"
                if r.error:
                    line += f" | 错误: {r.error}"
                _print(line)
        total_beat = sum(len(round_.results) for round_ in beat_rounds)
        _print(f"== 保活: {total_beat} 次心跳 ==")
    return 0


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    """解析命令行并分发到子命令, 返回进程退出码."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        _print("已中断")
        return 130


if __name__ == "__main__":  # pragma: no cover - 手动执行入口
    raise SystemExit(main())
