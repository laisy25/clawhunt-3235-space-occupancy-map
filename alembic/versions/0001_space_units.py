"""空间与租约：楼层、平面图、空间单元、租约、预留

Revision ID: 0001_space_units
Revises:
Create Date: 2026-12-06
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_space_units"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

def UUID() -> postgresql.UUID:
    return postgresql.UUID(as_uuid=True)


def JSONB() -> postgresql.JSONB:
    return postgresql.JSONB()


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", UUID(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "organizations",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
    )

    op.create_table(
        "sites",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("org_id", UUID(), nullable=False),
        sa.Column("site_id", UUID(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("timezone", sa.String(length=64), server_default=sa.text("'Asia/Shanghai'"), nullable=False),
        sa.Column("address", sa.String(length=240), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "code", name="uq_sites_org_code"),
    )
    op.create_index("ix_sites_org_id", "sites", ["org_id"])
    op.create_index("ix_sites_site_id", "sites", ["site_id"])

    op.create_table(
        "floors",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("org_id", UUID(), nullable=False),
        sa.Column("site_id", UUID(), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=16), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("site_id", "level", name="uq_floors_site_level"),
        sa.CheckConstraint("level BETWEEN -5 AND 200", name="ck_floors_level_range"),
    )
    op.create_index("ix_floors_org_id", "floors", ["org_id"])
    op.create_index("ix_floors_site_id", "floors", ["site_id"])

    op.create_table(
        "floor_plans",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("org_id", UUID(), nullable=False),
        sa.Column("site_id", UUID(), nullable=False),
        sa.Column("floor_id", UUID(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("unit", sa.String(length=16), server_default=sa.text("'mm'"), nullable=False),
        sa.Column("background_url", sa.String(length=500), nullable=True),
        sa.Column("checksum", sa.String(length=64), nullable=True),
        sa.Column("is_current", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["floor_id"], ["floors.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("floor_id", "version", name="uq_floor_plans_floor_version"),
        sa.CheckConstraint("width > 0 AND height > 0", name="ck_floor_plans_canvas_positive"),
    )
    op.create_index("ix_floor_plans_org_id", "floor_plans", ["org_id"])
    op.create_index("ix_floor_plans_site_id", "floor_plans", ["site_id"])
    op.create_index(
        "uq_floor_plans_current",
        "floor_plans",
        ["floor_id"],
        unique=True,
        postgresql_where=sa.text("is_current AND deleted_at IS NULL"),
    )

    op.create_table(
        "tenants",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("org_id", UUID(), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("short_name", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=16), server_default=sa.text("'active'"), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "name", name="uq_tenants_org_name"),
        sa.CheckConstraint("status IN ('active', 'paused', 'archived')", name="ck_tenants_status"),
    )
    op.create_index("ix_tenants_org_id", "tenants", ["org_id"])

    op.create_table(
        "space_units",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("org_id", UUID(), nullable=False),
        sa.Column("site_id", UUID(), nullable=False),
        sa.Column("floor_id", UUID(), nullable=False),
        sa.Column("plan_id", UUID(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=True),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("lifecycle_status", sa.String(length=16), server_default=sa.text("'active'"), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=True),
        sa.Column("attributes", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("x", sa.Integer(), nullable=False),
        sa.Column("y", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("rotation", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("shape", sa.String(length=16), server_default=sa.text("'rect'"), nullable=False),
        sa.Column("polygon", JSONB(), nullable=True),
        sa.Column("z_index", sa.Integer(), server_default=sa.text("0"), nullable=False),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["floor_id"], ["floors.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["plan_id"], ["floor_plans.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("floor_id", "code", name="uq_space_units_floor_code"),
        sa.CheckConstraint("kind IN ('unit', 'workstation')", name="ck_space_units_kind"),
        sa.CheckConstraint(
            "lifecycle_status IN ('active', 'maintenance', 'disabled')",
            name="ck_space_units_lifecycle",
        ),
        sa.CheckConstraint("shape IN ('rect', 'polygon')", name="ck_space_units_shape"),
        sa.CheckConstraint("width > 0 AND height > 0", name="ck_space_units_size_positive"),
        sa.CheckConstraint("rotation >= 0 AND rotation < 360", name="ck_space_units_rotation_range"),
        sa.CheckConstraint(
            "(shape = 'rect' AND polygon IS NULL) OR (shape = 'polygon' AND polygon IS NOT NULL)",
            name="ck_space_units_polygon_matches_shape",
        ),
    )
    op.create_index("ix_space_units_org_id", "space_units", ["org_id"])
    op.create_index("ix_space_units_site_id", "space_units", ["site_id"])
    op.create_index("ix_space_units_site_floor", "space_units", ["site_id", "floor_id"])

    op.create_table(
        "leases",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("org_id", UUID(), nullable=False),
        sa.Column("site_id", UUID(), nullable=False),
        sa.Column("space_id", UUID(), nullable=False),
        sa.Column("tenant_id", UUID(), nullable=False),
        sa.Column("contract_no", sa.String(length=64), nullable=True),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default=sa.text("'active'"), nullable=False),
        sa.Column("monthly_fee_fen", sa.Integer(), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["space_id"], ["space_units.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.CheckConstraint("ends_on >= starts_on", name="ck_leases_period"),
        sa.CheckConstraint("status IN ('active', 'terminated', 'expired')", name="ck_leases_status"),
        sa.CheckConstraint(
            "monthly_fee_fen IS NULL OR monthly_fee_fen >= 0",
            name="ck_leases_fee_nonnegative",
        ),
    )
    op.create_index("ix_leases_org_id", "leases", ["org_id"])
    op.create_index("ix_leases_site_id", "leases", ["site_id"])
    op.create_index("ix_leases_site_ends_on", "leases", ["site_id", "ends_on"])
    op.create_index(
        "uq_leases_active_space",
        "leases",
        ["space_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active' AND deleted_at IS NULL"),
    )

    op.create_table(
        "reservations",
        sa.Column("id", UUID(), nullable=False),
        sa.Column("org_id", UUID(), nullable=False),
        sa.Column("site_id", UUID(), nullable=False),
        sa.Column("space_id", UUID(), nullable=False),
        sa.Column("tenant_id", UUID(), nullable=True),
        sa.Column("prospect_name", sa.String(length=80), nullable=True),
        sa.Column("status", sa.String(length=16), server_default=sa.text("'held'"), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note", sa.String(length=240), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["space_id"], ["space_units.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "status IN ('held', 'confirmed', 'cancelled', 'expired')",
            name="ck_reservations_status",
        ),
    )
    op.create_index("ix_reservations_org_id", "reservations", ["org_id"])
    op.create_index("ix_reservations_site_id", "reservations", ["site_id"])
    op.create_index("ix_reservations_expires_at", "reservations", ["expires_at"])
    op.create_index(
        "uq_reservations_held_space",
        "reservations",
        ["space_id"],
        unique=True,
        postgresql_where=sa.text("status = 'held' AND deleted_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("reservations")
    op.drop_table("leases")
    op.drop_table("space_units")
    op.drop_table("tenants")
    op.drop_table("floor_plans")
    op.drop_table("floors")
    op.drop_table("sites")
    op.drop_table("organizations")
