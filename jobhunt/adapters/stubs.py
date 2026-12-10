"""未实现平台的占位适配器.

zhipin / zhaopin / wuba58 / yupao 需要登录态与签名字段, 暂以占位实现,
任何抓取动作都会抛 ``NotImplementedError``.
"""

from __future__ import annotations

from typing import Any

from ..models import JobRaw
from .base import PlatformAdapter


class _StubAdapter(PlatformAdapter):
    """所有占位适配器的公共基类."""

    platform: str = ""

    def _unimplemented(self, action: str) -> None:
        raise NotImplementedError(
            f"{self.platform or 'stub'} 适配器的 {action} 尚未实现"
        )

    def search(
        self,
        keyword: str,
        city: str = "",
        page: int = 1,
        page_size: int = 50,
    ) -> list[JobRaw]:
        self._unimplemented("search")
        return []  # pragma: no cover - 仅为类型完整

    def detail(self, job_id: str) -> JobRaw:
        self._unimplemented("detail")

    def greet(self, job_id: str, text: str) -> bool:
        self._unimplemented("greet")
        return False  # pragma: no cover

    def session_check(self) -> bool:
        return False


class ZhipinAdapter(_StubAdapter):
    """BOSS 直聘占位适配器."""

    platform = "zhipin"


class ZhaopinAdapter(_StubAdapter):
    """智联招聘占位适配器."""

    platform = "zhaopin"


class Wuba58Adapter(_StubAdapter):
    """58 同城占位适配器."""

    platform = "wuba58"


class YupaoAdapter(_StubAdapter):
    """鱼泡网占位适配器."""

    platform = "yupao"
