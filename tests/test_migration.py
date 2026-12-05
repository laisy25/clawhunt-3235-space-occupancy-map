"""迁移与库级约束：模型和 Alembic 迁移必须一致，占用唯一性由数据库兜底。"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.models import Base
from tests.factories import add_lease, add_reservation, add_space, add_tenant, make_site

ROOT = Path(__file__).resolve().parents[1]


def test_alembic_head_is_single_and_deployed(session):
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    head = ScriptDirectory.from_config(config).get_current_head()
    assert head == "0001_space_units"

    version = session.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert version == head


def test_tables_and_columns_match_models(engine):
    inspector = inspect(engine)
    db_tables = set(inspector.get_table_names())
    assert "alembic_version" in db_tables

    for name, table in Base.metadata.tables.items():
        assert name in db_tables, f"迁移缺表 {name}"
        db_columns = {column["name"]: column for column in inspector.get_columns(name)}
        assert set(db_columns) == set(table.columns.keys()), f"{name} 列不一致"
        for column in table.columns:
            assert db_columns[column.name]["nullable"] == column.nullable, (
                f"{name}.{column.name} 可空性不一致"
            )


def test_business_tables_carry_tenancy_and_audit_columns():
    required = {
        "id",
        "org_id",
        "site_id",
        "created_at",
        "created_by",
        "updated_at",
        "deleted_at",
    }
    for name in ("space_units", "leases", "reservations"):
        assert required <= set(Base.metadata.tables[name].columns.keys()), name
    # 会员企业是 org 级实体，没有 site 归属
    assert "org_id" in Base.metadata.tables["tenants"].columns


def test_partial_unique_indexes_exist(session):
    rows = session.execute(
        text(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE tablename IN ('leases', 'reservations', 'floor_plans')"
        )
    ).all()
    definitions = {name: definition for name, definition in rows}

    assert "uq_leases_active_space" in definitions
    assert "WHERE" in definitions["uq_leases_active_space"]
    assert "uq_reservations_held_space" in definitions
    assert "WHERE" in definitions["uq_reservations_held_space"]
    assert "uq_floor_plans_current" in definitions


def test_database_rejects_two_active_leases_on_one_space(session):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-311")
    tenant = add_tenant(session, ctx)
    add_lease(session, ctx, space, tenant, ends_on=date(2027, 1, 1))

    with pytest.raises(IntegrityError):
        add_lease(
            session,
            ctx,
            space,
            tenant,
            ends_on=date(2027, 6, 1),
            contract_no="HT-2026-0002",
        )
    session.rollback()


def test_database_rejects_two_held_reservations_on_one_space(session):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-312")
    expires = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
    add_reservation(session, ctx, space, expires_at=expires)

    with pytest.raises(IntegrityError):
        add_reservation(session, ctx, space, expires_at=expires + timedelta(days=1))
    session.rollback()


def test_check_constraints_reject_bad_geometry(session):
    ctx = make_site(session)
    with pytest.raises(IntegrityError):
        add_space(session, ctx, "W-999", width=0)
    session.rollback()

    with pytest.raises(IntegrityError):
        add_space(
            session,
            ctx,
            "W-998",
            shape="polygon",
            polygon=None,
        )
    session.rollback()
