"""读取 ``config.toml``, 提供一份带默认值的 :class:`Config`.

配置文件示例见项目根目录的 ``config.example.toml``.
"""

from __future__ import annotations

try:
    import tomllib
except ModuleNotFoundError:  # Python < 3.11
    import tomli as tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
)

DEFAULT_LLM_URL = "http://127.0.0.1:3425/v1/chat/completions"
DEFAULT_LLM_MODEL = "group/deepseek-v4.1-flash"
DEFAULT_LLM_FALLBACK_MODEL = "deepseek/deepseek-v4.1-flash"


@dataclass
class Config:
    """应用配置对象 (所有字段都有可用默认值)."""

    db_path: str = "jobhunt.db"
    llm_url: str = DEFAULT_LLM_URL
    llm_model: str = DEFAULT_LLM_MODEL
    llm_fallback_model: str = DEFAULT_LLM_FALLBACK_MODEL
    llm_timeout: float = 90.0
    sniff_interval_minutes: int = 30
    throttle_min_interval: float = 1.5
    throttle_jitter: float = 1.0
    user_agent: str = DEFAULT_USER_AGENT
    request_timeout: float = 30.0


def load_config(path: str | Path | None = None) -> Config:
    """从 TOML 文件读取配置, 缺失字段用默认值补齐.

    :param path: 配置文件路径; ``None`` 时读取当前目录下的 ``config.toml``.
                 文件不存在时直接返回全默认配置.
    """
    cfg_path = Path(path) if path is not None else Path("config.toml")
    raw: dict = {}
    if cfg_path.exists():
        with open(cfg_path, "rb") as fh:
            raw = tomllib.load(fh)

    llm = raw.get("llm") or {}
    sched = raw.get("scheduler") or {}
    net = raw.get("network") or {}

    defaults = Config()
    return Config(
        db_path=raw.get("db_path", defaults.db_path),
        llm_url=llm.get("url", defaults.llm_url),
        llm_model=llm.get("model", defaults.llm_model),
        llm_fallback_model=llm.get(
            "fallback_model", defaults.llm_fallback_model
        ),
        llm_timeout=float(llm.get("timeout", defaults.llm_timeout)),
        sniff_interval_minutes=int(
            sched.get("sniff_interval_minutes", defaults.sniff_interval_minutes)
        ),
        throttle_min_interval=float(
            sched.get(
                "throttle_min_interval", defaults.throttle_min_interval
            )
        ),
        throttle_jitter=float(
            sched.get("throttle_jitter", defaults.throttle_jitter)
        ),
        user_agent=net.get("user_agent", defaults.user_agent),
        request_timeout=float(
            net.get("request_timeout", defaults.request_timeout)
        ),
    )
