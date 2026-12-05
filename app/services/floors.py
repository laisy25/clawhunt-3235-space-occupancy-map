"""楼层入参解析：`3` / `3F` / `03F` / `3层` 都归到 level=3；`B1` 归到 -1。

为什么不一刀切只收数字：前端平面图常按楼层档位传 `3F`，运维脚本又常传 `3`，
两边都能用才不会在联调时来回改。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import Floor

_LEVEL_RE = re.compile(r"^(?:-?\d{1,3})(?:f|层)?$", re.IGNORECASE)
_BASEMENT_RE = re.compile(r"^b(-?\d{1,2})$", re.IGNORECASE)


@dataclass(frozen=True)
class FloorQuery:
    raw: str
    level: int | None


def parse_floor(raw: str) -> FloorQuery:
    value = (raw or "").strip()
    if not value:
        raise ApiError(400, "invalid_floor", "floor 不能为空")
    basement = _BASEMENT_RE.match(value)
    if basement:
        return FloorQuery(raw=value, level=-abs(int(basement.group(1))))
    if _LEVEL_RE.match(value):
        digits = re.sub(r"(f|层)$", "", value, flags=re.IGNORECASE)
        return FloorQuery(raw=value, level=int(digits))
    # 非数字楼层（例如 `M` 夹层、`R` 屋顶）按 label 精确匹配
    return FloorQuery(raw=value, level=None)


def find_floor(session: Session, *, org_id, site_id, query: FloorQuery) -> Floor:
    stmt = select(Floor).where(
        Floor.org_id == org_id,
        Floor.site_id == site_id,
        Floor.deleted_at.is_(None),
    )
    if query.level is not None:
        stmt = stmt.where(Floor.level == query.level)
    else:
        stmt = stmt.where(func.lower(Floor.label) == query.raw.lower())
    floor = session.scalar(stmt)
    if floor is None:
        raise ApiError(
            404,
            "floor_not_found",
            "该场馆下没有这个楼层",
            details={"floor": query.raw, "site_id": str(site_id)},
        )
    return floor
