"""FastAPI 应用装配。

启动只做装配，不建表、不连 IAM：建表走 Alembic，IAM 到第一次请求才调用，
数据库连不上时 /healthz 仍然可用（存活探针），/readyz 才报 503。
"""

from __future__ import annotations

import re
import uuid

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import __version__
from app.api.occupancy import router as occupancy_router
from app.db import get_session
from app.errors import ApiError, install_error_handlers

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def create_app() -> FastAPI:
    app = FastAPI(
        title="会员空间平台 · 空间与租约",
        version=__version__,
        description=(
            "Stage ii 空间与租约模块。本服务只实现 S2-SPACE-010「房态查询接口」。"
            "身份依赖 S2-IAM（可用桩，见 README「对接点」）。"
        ),
        openapi_tags=[{"name": "space", "description": "空间、楼层与房态"}],
    )

    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):  # noqa: ANN001, ANN202
        incoming = request.headers.get("x-request-id", "")
        request.state.request_id = incoming if REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        response = await call_next(request)
        response.headers.setdefault("X-Request-Id", request.state.request_id)
        return response

    install_error_handlers(app)
    app.include_router(occupancy_router)

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/readyz", include_in_schema=False)
    def readyz(session: Session = Depends(get_session)) -> JSONResponse:
        try:
            session.execute(text("SELECT 1"))
        except SQLAlchemyError as exc:
            raise ApiError(503, "database_unavailable", "数据库暂不可用") from exc
        return JSONResponse({"status": "ready", "version": __version__})

    return app


app = create_app()
