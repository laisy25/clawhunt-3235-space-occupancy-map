"""测试基座：真 PostgreSQL + Alembic 建表 + 固定时钟。

刻意不用 SQLite：本单依赖 JSONB、部分唯一索引（同一空间只能有一条 active 租约）
和 `ON DELETE` 语义，SQLite 上跑绿说明不了问题。
"""

from __future__ import annotations

import os
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

ROOT = Path(__file__).resolve().parents[1]

TEST_DATABASE_URL = (os.environ.get("TEST_DATABASE_URL") or "").strip()
if not TEST_DATABASE_URL:
    raise RuntimeError(
        "测试需要真实 PostgreSQL：请设置 TEST_DATABASE_URL="
        "postgresql+psycopg://postgres@127.0.0.1:5432/occupancy_test"
    )
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ.setdefault("SITE_TIMEZONE", "Asia/Shanghai")
os.environ.pop("IAM_BASE_URL", None)

FIXED_NOW = datetime(2026, 12, 6, 9, 30, tzinfo=ZoneInfo("Asia/Shanghai"))


@pytest.fixture(scope="session")
def engine():
    eng = create_engine(TEST_DATABASE_URL, pool_pre_ping=True, future=True)
    with eng.begin() as conn:
        conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", TEST_DATABASE_URL)
    command.upgrade(config, "head")
    yield eng
    eng.dispose()


@pytest.fixture(scope="session")
def session_factory(engine):
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


@pytest.fixture(autouse=True)
def clean_database(engine):
    """每个用例前清表：用例之间不共享占用/租约，断言才能写死。"""
    from app.models import Base

    tables = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture
def session(session_factory) -> Session:
    with session_factory() as db:
        yield db


@pytest.fixture(autouse=True)
def clock():
    """固定 2026-12-06 09:30（Asia/Shanghai），让 30 天边界可断言。"""
    from app.api.deps import get_clock
    from app.main import app
    from app.services.clock import Clock

    fixed = Clock(now=FIXED_NOW, timezone_name="Asia/Shanghai")
    app.dependency_overrides[get_clock] = lambda: fixed
    yield fixed
    app.dependency_overrides.pop(get_clock, None)


@pytest.fixture
def today(clock) -> date:
    return clock.today


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def employee_headers():
    from app.services.iam import DEMO_TOKENS

    return {"Authorization": "Bearer emp-demo-token"}


@pytest.fixture
def multi_site_headers():
    return {"Authorization": "Bearer emp-two-sites-token"}


@pytest.fixture
def member_headers():
    return {"Authorization": "Bearer member-demo-token"}
