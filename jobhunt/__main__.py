"""``python -m jobhunt`` 入口, 等价于 ``python -m jobhunt.cli``."""

from __future__ import annotations

import sys
from typing import Sequence

from .cli import main


def run(argv: Sequence[str] | None = None) -> int:
    """执行 CLI 并返回退出码."""
    return main(argv)


if __name__ == "__main__":  # pragma: no cover - 手动执行入口
    raise SystemExit(run(sys.argv[1:]))
