"""测试数据工厂：每个用例显式造自己需要的空间、租约、预留。"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from app.models import (
    Floor,
    FloorPlan,
    Lease,
    Organization,
    Reservation,
    Site,
    SpaceUnit,
    Tenant,
)
from app.services.iam import DEMO_ORG_ID, DEMO_SITE_2_ID, DEMO_SITE_ID


@dataclass
class SiteContext:
    org_id: uuid.UUID
    site_id: uuid.UUID
    floor: Floor
    plan: FloorPlan


def make_site(
    session: Session,
    *,
    site_id: uuid.UUID = DEMO_SITE_ID,
    org_id: uuid.UUID = DEMO_ORG_ID,
    level: int = 3,
    label: str = "3F",
    with_plan: bool = True,
    plan_version: int = 7,
) -> SiteContext:
    if session.get(Organization, org_id) is None:
        session.add(Organization(id=org_id, name="演示会员空间", code="DEMO-ORG"))
        session.flush()
    if session.get(Site, site_id) is None:
        session.add(
            Site(
                id=site_id,
                org_id=org_id,
                site_id=site_id,
                name="演示空间·一号馆",
                code=f"SITE-{str(site_id)[-4:]}",
            )
        )
        session.flush()
    floor = Floor(org_id=org_id, site_id=site_id, level=level, label=label, name=f"{label} 层")
    session.add(floor)
    session.flush()
    plan = FloorPlan(
        org_id=org_id,
        site_id=site_id,
        floor_id=floor.id,
        version=plan_version,
        width=2400,
        height=1600,
        unit="mm",
        checksum="demo-plan-checksum",
        is_current=True,
    ) if with_plan else None
    if plan is not None:
        session.add(plan)
        session.flush()
    session.commit()
    return SiteContext(org_id=org_id, site_id=site_id, floor=floor, plan=plan)


def add_plan(session: Session, ctx: SiteContext, *, version: int, current: bool = False) -> FloorPlan:
    plan = FloorPlan(
        org_id=ctx.org_id,
        site_id=ctx.site_id,
        floor_id=ctx.floor.id,
        version=version,
        width=1800,
        height=1200,
        unit="mm",
        is_current=current,
    )
    session.add(plan)
    session.commit()
    return plan


def add_space(
    session: Session,
    ctx: SiteContext,
    code: str,
    *,
    kind: str = "workstation",
    x: int = 100,
    y: int = 100,
    width: int = 80,
    height: int = 60,
    rotation: int = 0,
    shape: str = "rect",
    polygon: list[list[int]] | None = None,
    lifecycle: str = "active",
    capacity: int | None = 1,
    attributes: dict[str, Any] | None = None,
    z_index: int = 0,
    plan: FloorPlan | None = None,
    deleted: bool = False,
) -> SpaceUnit:
    space = SpaceUnit(
        org_id=ctx.org_id,
        site_id=ctx.site_id,
        floor_id=ctx.floor.id,
        plan_id=(plan or ctx.plan).id,
        code=code,
        name=f"{code} 工位",
        kind=kind,
        lifecycle_status=lifecycle,
        capacity=capacity,
        attributes=attributes or {"desk_type": "hot"},
        x=x,
        y=y,
        width=width,
        height=height,
        rotation=rotation,
        shape=shape,
        polygon=polygon,
        z_index=z_index,
        deleted_at=datetime(2026, 12, 1, 12, 0) if deleted else None,
    )
    session.add(space)
    session.commit()
    return space


def add_tenant(
    session: Session,
    ctx: SiteContext,
    *,
    name: str = "星海数科（演示）有限公司",
    short_name: str = "星海数科",
) -> Tenant:
    tenant = Tenant(org_id=ctx.org_id, name=name, short_name=short_name)
    session.add(tenant)
    session.commit()
    return tenant


def add_lease(
    session: Session,
    ctx: SiteContext,
    space: SpaceUnit,
    tenant: Tenant,
    *,
    ends_on: date,
    starts_on: date | None = None,
    status: str = "active",
    contract_no: str = "HT-2026-0001",
    deleted: bool = False,
) -> Lease:
    lease = Lease(
        org_id=ctx.org_id,
        site_id=ctx.site_id,
        space_id=space.id,
        tenant_id=tenant.id,
        contract_no=contract_no,
        starts_on=starts_on or (ends_on - timedelta(days=365)),
        ends_on=ends_on,
        status=status,
        monthly_fee_fen=320000,
        deleted_at=datetime(2026, 12, 3, 9, 0) if deleted else None,
    )
    session.add(lease)
    session.commit()
    return lease


def add_reservation(
    session: Session,
    ctx: SiteContext,
    space: SpaceUnit,
    *,
    expires_at: datetime,
    status: str = "held",
    prospect_name: str = "候选客户（演示）",
) -> Reservation:
    reservation = Reservation(
        org_id=ctx.org_id,
        site_id=ctx.site_id,
        space_id=space.id,
        prospect_name=prospect_name,
        status=status,
        expires_at=expires_at,
    )
    session.add(reservation)
    session.commit()
    return reservation


def other_site_ctx(session: Session) -> SiteContext:
    return make_site(session, site_id=DEMO_SITE_2_ID, label="2F", level=2, plan_version=2)
