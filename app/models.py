"""空间与租约领域的 SQLAlchemy 2 模型。

约定（与平台统一技术约定一致）：
- 业务表都带 id(UUID)、org_id、site_id、created_at、created_by、updated_at、deleted_at；
- 金额一律整数分；
- 软删除：deleted_at 非空的行不参与任何读接口；
- 状态用受 CHECK 约束的短字符串，不用数据库 enum（后续加状态不用锁表改类型）。

房态不落在空间表的“状态”列里：物理状态（正常/维修/停用）在空间表，
占用状态由 leases / reservations 的有效期推导，避免两份真相。
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

ORG_SCOPE = "org_id"


class Base(DeclarativeBase):
    pass


class IdMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ScopedMixin:
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)


class Organization(Base, IdMixin, TimestampMixin):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)


class Site(Base, IdMixin, ScopedMixin, TimestampMixin):
    __tablename__ = "sites"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    code: Mapped[str] = mapped_column(String(40), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, server_default=text("'Asia/Shanghai'"))
    address: Mapped[str | None] = mapped_column(String(240), nullable=True)

    __table_args__ = (UniqueConstraint("org_id", "code", name="uq_sites_org_code"),)


class Floor(Base, IdMixin, ScopedMixin, TimestampMixin):
    __tablename__ = "floors"

    level: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str | None] = mapped_column(String(80), nullable=True)

    __table_args__ = (
        UniqueConstraint("site_id", "level", name="uq_floors_site_level"),
        CheckConstraint("level BETWEEN -5 AND 200", name="ck_floors_level_range"),
    )


class FloorPlan(Base, IdMixin, ScopedMixin, TimestampMixin):
    """楼层平面图：坐标单位、画布尺寸与版本都在这里，空间单元只存相对这张图的坐标。"""

    __tablename__ = "floor_plans"

    floor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("floors.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'mm'"))
    background_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_current: Mapped[bool] = mapped_column(nullable=False, server_default=text("true"))

    __table_args__ = (
        UniqueConstraint("floor_id", "version", name="uq_floor_plans_floor_version"),
        CheckConstraint("width > 0 AND height > 0", name="ck_floor_plans_canvas_positive"),
        Index(
            "uq_floor_plans_current",
            "floor_id",
            unique=True,
            postgresql_where=text("is_current AND deleted_at IS NULL"),
        ),
    )


class Tenant(Base, IdMixin, TimestampMixin):
    """会员企业。房态里只出简称，展业/合同信息走各自模块。"""

    __tablename__ = "tenants"

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    short_name: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'active'"))

    __table_args__ = (
        CheckConstraint("status IN ('active', 'paused', 'archived')", name="ck_tenants_status"),
        UniqueConstraint("org_id", "name", name="uq_tenants_org_name"),
    )


class SpaceUnit(Base, IdMixin, ScopedMixin, TimestampMixin):
    """空间单元与工位：一张表，用 kind 区分；坐标来自楼层平面图数据。"""

    __tablename__ = "space_units"

    floor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("floors.id", ondelete="CASCADE"), nullable=False
    )
    plan_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("floor_plans.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    lifecycle_status: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default=text("'active'")
    )
    capacity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # 平面图坐标：矩形左上角 + 宽高（plan.unit），旋转角度，多段形另存 polygon 顶点。
    x: Mapped[int] = mapped_column(Integer, nullable=False)
    y: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    rotation: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    shape: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'rect'"))
    polygon: Mapped[list[list[int]] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True
    )
    z_index: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))

    __table_args__ = (
        UniqueConstraint("floor_id", "code", name="uq_space_units_floor_code"),
        CheckConstraint("kind IN ('unit', 'workstation')", name="ck_space_units_kind"),
        CheckConstraint(
            "lifecycle_status IN ('active', 'maintenance', 'disabled')",
            name="ck_space_units_lifecycle",
        ),
        CheckConstraint("shape IN ('rect', 'polygon')", name="ck_space_units_shape"),
        CheckConstraint("width > 0 AND height > 0", name="ck_space_units_size_positive"),
        CheckConstraint(
            "rotation >= 0 AND rotation < 360", name="ck_space_units_rotation_range"
        ),
        CheckConstraint(
            "(shape = 'rect' AND polygon IS NULL) OR (shape = 'polygon' AND polygon IS NOT NULL)",
            name="ck_space_units_polygon_matches_shape",
        ),
        Index("ix_space_units_site_floor", "site_id", "floor_id"),
    )


class Lease(Base, IdMixin, ScopedMixin, TimestampMixin):
    """租约。同一空间同时只能有一条 active 租约（部分唯一索引兜底）。"""

    __tablename__ = "leases"

    space_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("space_units.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="RESTRICT"), nullable=False
    )
    contract_no: Mapped[str | None] = mapped_column(String(64), nullable=True)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'active'"))
    monthly_fee_fen: Mapped[int | None] = mapped_column(Integer, nullable=True)

    __table_args__ = (
        CheckConstraint("ends_on >= starts_on", name="ck_leases_period"),
        CheckConstraint(
            "status IN ('active', 'terminated', 'expired')", name="ck_leases_status"
        ),
        CheckConstraint(
            "monthly_fee_fen IS NULL OR monthly_fee_fen >= 0", name="ck_leases_fee_nonnegative"
        ),
        Index(
            "uq_leases_active_space",
            "space_id",
            unique=True,
            postgresql_where=text("status = 'active' AND deleted_at IS NULL"),
        ),
        Index("ix_leases_site_ends_on", "site_id", "ends_on"),
    )


class Reservation(Base, IdMixin, ScopedMixin, TimestampMixin):
    """预留/占位。只有 held 且在有效期内的预留才算 reserved。"""

    __tablename__ = "reservations"

    space_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("space_units.id", ondelete="CASCADE"), nullable=False
    )
    tenant_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True
    )
    prospect_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'held'"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    note: Mapped[str | None] = mapped_column(String(240), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "status IN ('held', 'confirmed', 'cancelled', 'expired')",
            name="ck_reservations_status",
        ),
        Index(
            "uq_reservations_held_space",
            "space_id",
            unique=True,
            postgresql_where=text("status = 'held' AND deleted_at IS NULL"),
        ),
        Index("ix_reservations_expires_at", "expires_at"),
    )
