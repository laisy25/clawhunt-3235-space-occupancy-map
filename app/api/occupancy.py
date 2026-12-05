"""房态查询接口。"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_session
from app.services.clock import Clock
from app.services.iam import Principal
from app.services.occupancy import build_occupancy_map, etag_for

from .deps import get_clock, require_employee

router = APIRouter(prefix="/api/space", tags=["space"])


def _etag_matches(header: str | None, etag: str) -> bool:
    if not header:
        return False
    for candidate in header.split(","):
        candidate = candidate.strip()
        if candidate == "*":
            return True
        if candidate.startswith("W/"):
            candidate = candidate[2:].strip()
        if candidate == etag:
            return True
    return False


@router.get(
    "/occupancy-map",
    summary="按楼层查询房态（空间单元与工位）",
    description=(
        "返回指定楼层全部空间单元与工位的当前状态，坐标直接取自该楼层当前版本的平面图，"
        "可用于前端直接渲染。仅员工身份可访问；会员身份返回 403。\n\n"
        "状态优先级：disabled > maintenance > expiring（30 天内到期）> leased > reserved > vacant。"
    ),
    response_class=JSONResponse,
)
def occupancy_map(
    request: Request,
    floor: Annotated[str, Query(description="楼层：3 / 3F / 03F / 3层 / B1", examples=["3F"])],
    principal: Annotated[Principal, Depends(require_employee)],
    clock: Annotated[Clock, Depends(get_clock)],
    session: Annotated[Session, Depends(get_session)],
    site_id: Annotated[str | None, Query(description="场馆 ID；身份只绑一个场馆时可省略")] = None,
) -> Response:
    payload = build_occupancy_map(
        session,
        principal=principal,
        floor_raw=floor,
        site_raw=site_id,
        clock=clock,
    )
    etag = etag_for(payload)
    settings = get_settings()
    headers = {
        "ETag": etag,
        "Cache-Control": f"private, max-age={settings.cache_max_age_seconds}",
        "X-Request-Id": getattr(request.state, "request_id", "") or "",
    }
    if _etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return JSONResponse(content=payload, headers=headers)
