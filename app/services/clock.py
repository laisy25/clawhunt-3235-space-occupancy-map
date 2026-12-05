"""统一时钟：房态里“今天”和“现在”必须是同一个来源，否则跨零点会自相矛盾。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.config import get_settings


@dataclass(frozen=True)
class Clock:
    now: datetime
    timezone_name: str

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone_name)

    @property
    def today(self) -> date:
        """按场馆时区取自然日；“30 天内到期”按自然日差计算。"""
        return self.now.astimezone(self.tz).date()

    def day_diff(self, target: date) -> int:
        return (target - self.today).days


def build_clock() -> Clock:
    settings = get_settings()
    tz = ZoneInfo(settings.site_timezone)
    return Clock(now=datetime.now(tz), timezone_name=settings.site_timezone)
