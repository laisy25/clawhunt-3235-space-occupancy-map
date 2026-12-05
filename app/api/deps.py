"""路由依赖：取令牌 → 换主体 → 校验员工身份与数据范围。"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.errors import ApiError
from app.services.clock import Clock, build_clock
from app.services.iam import (
    InvalidCredentials,
    IamUnavailable,
    Principal,
    PrincipalProvider,
    get_provider,
)

AUTH_HEADER = "authorization"
TOKEN_HEADER = "x-iam-token"
WWW_AUTHENTICATE = {"WWW-Authenticate": 'Bearer realm="space-occupancy"'}


def extract_token(request: Request) -> str:
    raw = request.headers.get(AUTH_HEADER, "").strip()
    if raw:
        parts = raw.split(None, 1)
        if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
            raise ApiError(
                401,
                "unauthorized",
                "Authorization 头格式应为 Bearer <token>",
                headers=WWW_AUTHENTICATE,
            )
        return parts[1].strip()
    fallback = request.headers.get(TOKEN_HEADER, "").strip()
    if fallback:
        return fallback
    raise ApiError(
        401,
        "unauthorized",
        "缺少访问令牌",
        headers=WWW_AUTHENTICATE,
    )


def get_principal(
    request: Request,
    provider: Annotated[PrincipalProvider, Depends(get_provider)],
) -> Principal:
    token = extract_token(request)
    try:
        return provider.resolve(token)
    except InvalidCredentials as exc:
        raise ApiError(
            401, "invalid_token", "令牌无效或已过期", headers=WWW_AUTHENTICATE
        ) from exc
    except IamUnavailable as exc:
        # IAM 抖动不是身份问题：返回 503 让网关重试，不把人误判成未登录。
        raise ApiError(
            503,
            "iam_unavailable",
            "身份服务暂时不可用，请稍后重试",
            headers={"Retry-After": "2"},
        ) from exc


def require_employee(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
    if not principal.is_employee:
        # 会员/外包是合法身份，只是没有这个入口的权限：403 而不是 401。
        raise ApiError(
            403,
            "forbidden_member_portal",
            "该接口仅对员工开放，会员端与外部账号无权访问",
        )
    if not principal.can_read_occupancy:
        raise ApiError(403, "forbidden_scope", "当前员工身份缺少 space:occupancy:read 权限")
    return principal


def get_clock() -> Clock:
    return build_clock()
