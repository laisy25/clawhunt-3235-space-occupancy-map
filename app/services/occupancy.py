"""房态聚合：把空间物理状态 + 有效租约 + 有效预留合成一份可直接渲染的楼层快照。

状态优先级（高 → 低），同一空间只出一个状态：
    disabled      停用   | 空间 lifecycle_status = disabled
    maintenance   维修   | 空间 lifecycle_status = maintenance
    expiring      30 天内到期 | 有效租约且 0 <= ends_on - today <= 窗口(默认 30)
    leased        已租   | 其余有效租约
    reserved      预留   | 无有效租约，且有 held 且未过期的预留
    vacant        空置   | 以上都不成立

“有效租约”= status=active 且 starts_on <= today <= ends_on 且未软删；
已过期但状态还没被改成 expired 的租约不算占用，空间回到 vacant（由夜间任务补账）。
"""

from __future__ import annotations

import math
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import ApiError
from app.models import Floor, FloorPlan, Lease, Reservation, SpaceUnit, Tenant
from app.services.clock import Clock
from app.services.floors import find_floor, parse_floor
from app.services.iam import Principal

# 渲染器直接吃这份表：颜色只是默认值，前端可按主题覆盖。
STATUS_META: dict[str, dict[str, Any]] = {
    "vacant": {
        "label": "空置",
        "color": "#FFFFFF",
        "priority": 10,
        "description": "可直接招商或分配",
    },
    "reserved": {
        "label": "预留",
        "color": "#FFF3CD",
        "priority": 20,
        "description": "已有占位，等待签约",
    },
    "leased": {
        "label": "已租",
        "color": "#D1E7DD",
        "priority": 30,
        "description": "租约有效且不在到期窗口内",
    },
    "expiring": {
        "label": "30 天内到期",
        "color": "#FFE0B2",
        "priority": 40,
        "description": "租约将在窗口内到期，需续约跟进",
    },
    "maintenance": {
        "label": "维修",
        "color": "#F8D7DA",
        "priority": 50,
        "description": "施工/维修中，不可分配",
    },
    "disabled": {
        "label": "停用",
        "color": "#E2E3E5",
        "priority": 60,
        "description": "已停用，不参与招商",
    },
}

STATUS_LABELS = {key: meta["label"] for key, meta in STATUS_META.items()}


def resolve_site(principal: Principal, raw_site_id: str | None) -> uuid.UUID:
    if raw_site_id:
        try:
            site_id = uuid.UUID(raw_site_id)
        except ValueError as exc:
            raise ApiError(400, "invalid_site_id", "site_id 不是合法 UUID") from exc
        if site_id not in principal.site_ids:
            raise ApiError(
                403,
                "forbidden_site_scope",
                "当前身份不在该场馆的数据范围内",
                details={"site_id": str(site_id)},
            )
        return site_id
    if len(principal.site_ids) == 1:
        return next(iter(principal.site_ids))
    if not principal.site_ids:
        raise ApiError(403, "forbidden_site_scope", "当前身份未绑定任何场馆")
    raise ApiError(
        400,
        "site_id_required",
        "该身份可访问多个场馆，请显式传 site_id",
        details={"site_ids": sorted(str(s) for s in principal.site_ids)},
    )


def resolve_status(
    space: SpaceUnit,
    lease: Lease | None,
    reservation: Reservation | None,
    *,
    today,
    expiring_days: int,
) -> tuple[str, str]:
    """返回 (状态, 依据)。依据写进响应，排障时不用猜为什么是维修。"""
    if space.lifecycle_status == "disabled":
        return "disabled", "lifecycle_disabled"
    if space.lifecycle_status == "maintenance":
        return "maintenance", "lifecycle_maintenance"
    if lease is not None:
        if (lease.ends_on - today).days <= expiring_days:
            return "expiring", "lease_expiring_within_window"
        return "leased", "lease_active"
    if reservation is not None:
        return "reserved", "reservation_held"
    return "vacant", "no_active_lease"


def _rect_corners(space: SpaceUnit) -> list[tuple[float, float]]:
    x1, y1 = float(space.x), float(space.y)
    x2, y2 = x1 + float(space.width), y1 + float(space.height)
    corners = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    rotation = space.rotation % 360
    if rotation == 0:
        return corners
    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    rad = math.radians(rotation)
    cos, sin = math.cos(rad), math.sin(rad)
    rotated = []
    for px, py in corners:
        dx, dy = px - cx, py - cy
        rotated.append((cx + dx * cos - dy * sin, cy + dx * sin + dy * cos))
    return rotated


def _footprint(space: SpaceUnit) -> list[tuple[float, float]]:
    if space.shape == "polygon" and space.polygon:
        return [(float(point[0]), float(point[1])) for point in space.polygon]
    return _rect_corners(space)


def _bbox(space: SpaceUnit) -> tuple[float, float, float, float]:
    points = _footprint(space)
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _natural_key(code: str) -> list[Any]:
    parts: list[Any] = []
    digits = ""
    for char in code:
        if char.isdigit():
            digits += char
            continue
        if digits:
            parts.append((0, int(digits)))
            digits = ""
        parts.append((1, char.lower()))
    if digits:
        parts.append((0, int(digits)))
    return parts


def _tenant_block(tenant: Tenant | None) -> dict[str, Any] | None:
    if tenant is None:
        return None
    # 员工可见范围只到简称；企业全称、合同金额留在会员/合同模块。
    return {"id": str(tenant.id), "short_name": tenant.short_name}


def _lease_block(lease: Lease | None, today) -> dict[str, Any] | None:
    if lease is None:
        return None
    return {
        "id": str(lease.id),
        "contract_no": lease.contract_no,
        "starts_on": lease.starts_on.isoformat(),
        "ends_on": lease.ends_on.isoformat(),
        "days_to_expiry": (lease.ends_on - today).days,
    }


def _reservation_block(reservation: Reservation | None, clock: Clock) -> dict[str, Any] | None:
    if reservation is None:
        return None
    expires_at = reservation.expires_at.astimezone(clock.tz)
    return {
        "id": str(reservation.id),
        "prospect_name": reservation.prospect_name,
        "expires_at": expires_at.isoformat(),
        "expires_in_hours": round((reservation.expires_at - clock.now).total_seconds() / 3600, 1),
    }


def build_occupancy_map(
    session: Session,
    *,
    principal: Principal,
    floor_raw: str,
    site_raw: str | None,
    clock: Clock,
) -> dict[str, Any]:
    settings = get_settings()
    expiring_days = settings.expiring_days
    site_id = resolve_site(principal, site_raw)
    query = parse_floor(floor_raw)
    floor = find_floor(session, org_id=principal.org_id, site_id=site_id, query=query)

    plan = session.scalar(
        select(FloorPlan).where(
            FloorPlan.floor_id == floor.id,
            FloorPlan.org_id == principal.org_id,
            FloorPlan.deleted_at.is_(None),
            FloorPlan.is_current.is_(True),
        )
    )
    if plan is None:
        raise ApiError(
            404,
            "floor_plan_missing",
            "该楼层还没有当前版本的平面图，无法生成可渲染的房态",
            details={"floor": floor.label},
        )

    spaces = list(
        session.scalars(
            select(SpaceUnit).where(
                SpaceUnit.org_id == principal.org_id,
                SpaceUnit.site_id == site_id,
                SpaceUnit.floor_id == floor.id,
                SpaceUnit.deleted_at.is_(None),
            )
        )
    )
    current = [s for s in spaces if s.plan_id == plan.id]
    stale = [s for s in spaces if s.plan_id != plan.id]

    today = clock.today
    lease_by_space: dict[uuid.UUID, Lease] = {}
    if current:
        rows = session.scalars(
            select(Lease).where(
                Lease.org_id == principal.org_id,
                Lease.space_id.in_([s.id for s in current]),
                Lease.status == "active",
                Lease.starts_on <= today,
                Lease.ends_on >= today,
                Lease.deleted_at.is_(None),
            )
        )
        lease_by_space = {row.space_id: row for row in rows}

    reservation_by_space: dict[uuid.UUID, Reservation] = {}
    if current:
        rows = session.scalars(
            select(Reservation).where(
                Reservation.org_id == principal.org_id,
                Reservation.space_id.in_([s.id for s in current]),
                Reservation.status == "held",
                Reservation.expires_at > clock.now,
                Reservation.deleted_at.is_(None),
            )
        )
        # 同一空间理论上只有一条 held（部分唯一索引兜底），取最晚过期的一条以防历史脏数据。
        for row in sorted(rows, key=lambda r: r.expires_at):
            reservation_by_space[row.space_id] = row

    tenant_ids = {lease.tenant_id for lease in lease_by_space.values()}
    tenants: dict[uuid.UUID, Tenant] = {}
    if tenant_ids:
        rows = session.scalars(
            select(Tenant).where(
                Tenant.id.in_(tenant_ids),
                Tenant.org_id == principal.org_id,
                Tenant.deleted_at.is_(None),
            )
        )
        tenants = {row.id: row for row in rows}

    items: list[dict[str, Any]] = []
    counts = {key: 0 for key in STATUS_META}
    min_x = min_y = math.inf
    max_x = max_y = -math.inf
    for space in sorted(current, key=lambda s: (_natural_key(s.code))):
        lease = lease_by_space.get(space.id)
        reservation = reservation_by_space.get(space.id)
        status, reason = resolve_status(
            space, lease, reservation, today=today, expiring_days=expiring_days
        )
        counts[status] += 1
        box = _bbox(space)
        min_x, min_y = min(min_x, box[0]), min(min_y, box[1])
        max_x, max_y = max(max_x, box[2]), max(max_y, box[3])
        items.append(
            {
                "id": str(space.id),
                "code": space.code,
                "name": space.name,
                "kind": space.kind,
                "status": status,
                "status_label": STATUS_LABELS[status],
                "status_reason": reason,
                "floor": floor.label,
                "capacity": space.capacity,
                "attributes": space.attributes or {},
                "geometry": {
                    "shape": space.shape,
                    "x": space.x,
                    "y": space.y,
                    "width": space.width,
                    "height": space.height,
                    "rotation": space.rotation,
                    "z_index": space.z_index,
                    "polygon": space.polygon,
                },
                "tenant": _tenant_block(tenants.get(lease.tenant_id) if lease else None),
                "lease": _lease_block(lease, today),
                "reservation": _reservation_block(reservation, clock)
                if status == "reserved"
                else None,
                "updated_at": space.updated_at.isoformat() if space.updated_at else None,
            }
        )

    generated_at = clock.now.astimezone(clock.tz)
    payload: dict[str, Any] = {
        "org_id": str(principal.org_id),
        "site_id": str(site_id),
        "floor": {"level": floor.level, "label": floor.label, "name": floor.name},
        "as_of": today.isoformat(),
        "generated_at": generated_at.isoformat(),
        "timezone": clock.timezone_name,
        "expiring_within_days": expiring_days,
        "plan": {
            "id": str(plan.id),
            "floor_id": str(floor.id),
            "version": plan.version,
            "width": plan.width,
            "height": plan.height,
            "unit": plan.unit,
            "background_url": plan.background_url,
            "checksum": plan.checksum,
        },
        "bounds": None
        if not items
        else {
            "min_x": round(min_x, 1),
            "min_y": round(min_y, 1),
            "max_x": round(max_x, 1),
            "max_y": round(max_y, 1),
        },
        "summary": {
            "total": len(items),
            "by_status": counts,
            "kind": {
                "unit": sum(1 for item in items if item["kind"] == "unit"),
                "workstation": sum(1 for item in items if item["kind"] == "workstation"),
            },
            "expiring": counts["expiring"],
            "stale_geometry": len(stale),
        },
        "legend": [
            {"status": key, **meta} for key, meta in sorted(
                STATUS_META.items(), key=lambda kv: kv[1]["priority"]
            )
        ],
        "spaces": items,
    }
    return payload


def canonical_json(payload: dict[str, Any]) -> str:
    """ETag 用的稳定序列化：键排序、紧凑分隔符、不转义中文。"""
    import json

    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def etag_for(payload: dict[str, Any]) -> str:
    """按“数据内容”算 ETag，不含 generated_at 这类每次请求都会变的字段。

    否则同一批房态每次请求都会得到不同的 ETag，条件请求永远命中不了 304，
    平面图轮询等于白传整份 JSON。
    """
    import hashlib

    stable = {key: value for key, value in payload.items() if key != "generated_at"}
    digest = hashlib.sha256(canonical_json(stable).encode("utf-8")).hexdigest()
    return f'"{digest[:32]}"'
