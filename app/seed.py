"""演示数据：一屏 3F 平面图覆盖全部 6 种房态，4F 用来验证楼层隔离。

    python -m app.seed --reset

只写虚构数据，不含任何真实企业或个人信息。
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import open_session
from app.models import (
    Base,
    Floor,
    FloorPlan,
    Lease,
    Organization,
    Reservation,
    Site,
    SpaceUnit,
    Tenant,
)
from app.services.iam import DEMO_ORG_ID, DEMO_SITE_ID

ORG_NAME = "演示会员空间（虚构）"
SITE_CODE = "DEMO-01"


def _truncate(session: Session) -> None:
    tables = ", ".join(f'"{table.name}"' for table in Base.metadata.sorted_tables)
    session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    session.commit()


def seed(session: Session) -> dict[str, int]:
    settings = get_settings()
    tz = ZoneInfo(settings.site_timezone)
    now = datetime.now(tz)
    today = now.date()

    session.add(Organization(id=DEMO_ORG_ID, name=ORG_NAME, code="DEMO"))
    site = Site(
        id=DEMO_SITE_ID,
        org_id=DEMO_ORG_ID,
        site_id=DEMO_SITE_ID,
        name="演示空间·一号馆",
        code=SITE_CODE,
        timezone=settings.site_timezone,
        address="演示路 1 号（虚构地址）",
    )
    session.add(site)
    session.flush()

    floor3 = Floor(org_id=DEMO_ORG_ID, site_id=DEMO_SITE_ID, level=3, label="3F", name="三层")
    floor4 = Floor(org_id=DEMO_ORG_ID, site_id=DEMO_SITE_ID, level=4, label="4F", name="四层")
    session.add_all([floor3, floor4])
    session.flush()

    plan3 = FloorPlan(
        org_id=DEMO_ORG_ID,
        site_id=DEMO_SITE_ID,
        floor_id=floor3.id,
        version=3,
        width=2400,
        height=1600,
        unit="mm",
        background_url="/static/plans/demo-3f-v3.svg",
        checksum="demo-3f-v3",
        is_current=True,
    )
    plan4 = FloorPlan(
        org_id=DEMO_ORG_ID,
        site_id=DEMO_SITE_ID,
        floor_id=floor4.id,
        version=1,
        width=1800,
        height=1200,
        unit="mm",
        is_current=True,
    )
    session.add_all([plan3, plan4])
    session.flush()

    tenant_a = Tenant(org_id=DEMO_ORG_ID, name="星海数科（演示）有限公司", short_name="星海数科")
    tenant_b = Tenant(org_id=DEMO_ORG_ID, name="云栖设计（演示）有限公司", short_name="云栖设计")
    session.add_all([tenant_a, tenant_b])
    session.flush()

    def space(
        floor: Floor,
        plan: FloorPlan,
        code: str,
        *,
        kind: str,
        x: int,
        y: int,
        width: int,
        height: int,
        lifecycle: str = "active",
        rotation: int = 0,
        shape: str = "rect",
        polygon: list[list[int]] | None = None,
        capacity: int | None = 1,
        attributes: dict | None = None,
    ) -> SpaceUnit:
        item = SpaceUnit(
            org_id=DEMO_ORG_ID,
            site_id=DEMO_SITE_ID,
            floor_id=floor.id,
            plan_id=plan.id,
            code=code,
            name=f"{code} {'空间' if kind == 'unit' else '工位'}",
            kind=kind,
            lifecycle_status=lifecycle,
            capacity=capacity,
            attributes=attributes or {},
            x=x,
            y=y,
            width=width,
            height=height,
            rotation=rotation,
            shape=shape,
            polygon=polygon,
            z_index=0 if kind == "unit" else 10,
        )
        session.add(item)
        return item

    u301 = space(floor3, plan3, "U-301", kind="unit", x=120, y=200, width=520, height=360, capacity=8)
    u302 = space(floor3, plan3, "U-302", kind="unit", x=720, y=200, width=520, height=360, capacity=12)
    w311 = space(floor3, plan3, "W-311", kind="workstation", x=140, y=680, width=90, height=70)
    w312 = space(floor3, plan3, "W-312", kind="workstation", x=270, y=680, width=90, height=70)
    w313 = space(floor3, plan3, "W-313", kind="workstation", x=400, y=680, width=90, height=70)
    w314 = space(floor3, plan3, "W-314", kind="workstation", x=530, y=680, width=90, height=70, lifecycle="maintenance")
    w315 = space(floor3, plan3, "W-315", kind="workstation", x=660, y=680, width=90, height=70, lifecycle="disabled")
    w316 = space(floor3, plan3, "W-316", kind="workstation", x=790, y=680, width=90, height=70)
    space(floor3, plan3, "W-317", kind="workstation", x=920, y=680, width=90, height=70, rotation=15)
    space(
        floor3,
        plan3,
        "W-318",
        kind="workstation",
        x=1060,
        y=660,
        width=140,
        height=120,
        shape="polygon",
        polygon=[[1060, 660], [1200, 660], [1200, 740], [1130, 780], [1060, 740]],
    )
    space(floor4, plan4, "W-401", kind="workstation", x=120, y=120, width=90, height=70)
    session.flush()

    def lease(item: SpaceUnit, tenant: Tenant, ends_on, starts_on=None, contract_no="HT-DEMO") -> None:
        session.add(
            Lease(
                org_id=DEMO_ORG_ID,
                site_id=DEMO_SITE_ID,
                space_id=item.id,
                tenant_id=tenant.id,
                contract_no=contract_no,
                starts_on=starts_on or today - timedelta(days=300),
                ends_on=ends_on,
                status="active",
                monthly_fee_fen=280000,
            )
        )

    lease(u302, tenant_a, today + timedelta(days=180), contract_no="HT-DEMO-0302")
    lease(w311, tenant_a, today + timedelta(days=14), contract_no="HT-DEMO-0311")
    lease(w312, tenant_b, today + timedelta(days=30), contract_no="HT-DEMO-0312")
    lease(w313, tenant_b, today + timedelta(days=120), contract_no="HT-DEMO-0313")
    lease(w314, tenant_a, today + timedelta(days=240), contract_no="HT-DEMO-0314")

    session.add(
        Reservation(
            org_id=DEMO_ORG_ID,
            site_id=DEMO_SITE_ID,
            space_id=w316.id,
            prospect_name="候选客户 A（演示）",
            status="held",
            expires_at=now + timedelta(hours=48),
            note="等待签约",
        )
    )
    session.commit()

    return {
        "floors": 2,
        "spaces_3f": 10,
        "spaces_4f": 1,
        "leases": 5,
        "reservations": 1,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="写入演示房态数据")
    parser.add_argument("--reset", action="store_true", help="先清空全部业务表")
    args = parser.parse_args()

    with open_session() as session:
        if args.reset:
            _truncate(session)
        summary = seed(session)
    print("演示数据已写入：", summary)


if __name__ == "__main__":
    main()
