"""运行期配置：只从环境变量读取，不在仓库里写任何地址、口令或租户数据。

变量清单（缺省值只用于本机演示，生产必须显式给）：
    DATABASE_URL            PostgreSQL 连接串，必填
    IAM_BASE_URL            S2-IAM 内网地址；给了就走真实 IAM，缺省走本单桩
    IAM_TIMEOUT_SECONDS     IAM 调用超时，默认 1.5
    IAM_STUB_TOKENS         覆盖/追加桩令牌的 JSON，见 app/services/iam.py
    SITE_TIMEZONE           场馆时区，默认 Asia/Shanghai（“今天”按它算）
    OCCUPANCY_EXPIRING_DAYS 到期预警窗口，默认 30（本单验收口径）
    OCCUPANCY_CACHE_MAX_AGE ETag 缓存秒数，默认 10
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

DEFAULT_TIMEZONE = "Asia/Shanghai"
DEFAULT_EXPIRING_DAYS = 30
DEFAULT_CACHE_MAX_AGE = 10
DEFAULT_IAM_TIMEOUT = 1.5


class ConfigError(RuntimeError):
    """配置缺失或不合法：启动即失败，不带着半截配置跑。"""


def _env_int(name: str, default: int, *, minimum: int, maximum: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} 必须是整数，当前为 {raw!r}") from exc
    if not minimum <= value <= maximum:
        raise ConfigError(f"{name} 必须在 {minimum}..{maximum}，当前为 {value}")
    return value


def _env_float(name: str, default: float, *, minimum: float, maximum: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} 必须是数字，当前为 {raw!r}") from exc
    if not minimum <= value <= maximum:
        raise ConfigError(f"{name} 必须在 {minimum}..{maximum}，当前为 {value}")
    return value


def _env_json(name: str) -> dict[str, Any]:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return {}
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{name} 不是合法 JSON：{exc}") from exc
    if not isinstance(value, dict):
        raise ConfigError(f"{name} 必须是 JSON 对象")
    return value


@dataclass(frozen=True)
class Settings:
    database_url: str
    iam_base_url: str | None = None
    iam_timeout_seconds: float = DEFAULT_IAM_TIMEOUT
    iam_stub_tokens: dict[str, Any] = field(default_factory=dict)
    site_timezone: str = DEFAULT_TIMEZONE
    expiring_days: int = DEFAULT_EXPIRING_DAYS
    cache_max_age_seconds: int = DEFAULT_CACHE_MAX_AGE

    @property
    def iam_enabled(self) -> bool:
        return bool(self.iam_base_url)


def load_settings() -> Settings:
    database_url = (os.environ.get("DATABASE_URL") or "").strip()
    if not database_url:
        raise ConfigError("缺少 DATABASE_URL（PostgreSQL 连接串，只从环境变量读取）")
    base_url = (os.environ.get("IAM_BASE_URL") or "").strip() or None
    return Settings(
        database_url=database_url,
        iam_base_url=base_url,
        iam_timeout_seconds=_env_float(
            "IAM_TIMEOUT_SECONDS", DEFAULT_IAM_TIMEOUT, minimum=0.1, maximum=30.0
        ),
        iam_stub_tokens=_env_json("IAM_STUB_TOKENS"),
        site_timezone=(os.environ.get("SITE_TIMEZONE") or DEFAULT_TIMEZONE).strip(),
        expiring_days=_env_int(
            "OCCUPANCY_EXPIRING_DAYS", DEFAULT_EXPIRING_DAYS, minimum=1, maximum=365
        ),
        cache_max_age_seconds=_env_int(
            "OCCUPANCY_CACHE_MAX_AGE", DEFAULT_CACHE_MAX_AGE, minimum=0, maximum=3600
        ),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()


def reset_settings_cache() -> None:
    """测试用：改环境变量后让设置重新加载。"""
    get_settings.cache_clear()
