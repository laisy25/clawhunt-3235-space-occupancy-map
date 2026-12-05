"""IAM 接口桩：本单依赖 S2-IAM（身份、角色与数据范围），先用桩，线上切真接口。

为什么把 IAM 单独抽成 provider：
- 本单只消费「这个人是不是员工、属于哪个 org/site、有没有 space:occupancy:read」；
- 真实 IAM 的内网地址与超时只走环境变量，仓库里不留地址；
- 桩和真实现共用同一个 Principal 结构，切换不改路由代码。

对接点（S2-IAM 提供后只需设 IAM_BASE_URL）：
    GET {IAM_BASE_URL}/internal/v1/principals/me
        Authorization: Bearer <token>
    200 {"user_id","org_id","role","site_ids":[...],"display_name","employee_no","scopes":[...]}
    401 令牌无效/过期；5xx 视为 IAM 不可用
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.config import Settings, get_settings

EMPLOYEE_ROLES = frozenset({"employee", "space_manager", "org_admin"})
READ_SCOPE = "space:occupancy:read"

# 演示用固定 UUID：种子数据与文档示例共用，测试可断言。
DEMO_ORG_ID = uuid.UUID("0f0e0d0c-0b0a-4a4a-8a8a-000000000001")
DEMO_SITE_ID = uuid.UUID("0f0e0d0c-0b0a-4a4a-8a8a-000000000002")
DEMO_SITE_2_ID = uuid.UUID("0f0e0d0c-0b0a-4a4a-8a8a-000000000003")

# 桩令牌：只在没有 IAM_BASE_URL 时生效；生产不会用到。
DEMO_TOKENS: dict[str, dict[str, Any]] = {
    "emp-demo-token": {
        "user_id": "6c1f0b0a-0000-4000-8000-000000000101",
        "org_id": str(DEMO_ORG_ID),
        "role": "employee",
        "site_ids": [str(DEMO_SITE_ID)],
        "display_name": "演示员工",
        "employee_no": "E-1001",
        "scopes": [READ_SCOPE],
    },
    "emp-two-sites-token": {
        "user_id": "6c1f0b0a-0000-4000-8000-000000000102",
        "org_id": str(DEMO_ORG_ID),
        "role": "space_manager",
        "site_ids": [str(DEMO_SITE_ID), str(DEMO_SITE_2_ID)],
        "display_name": "演示空间主管",
        "employee_no": "E-1002",
        "scopes": [READ_SCOPE],
    },
    "emp-other-site-token": {
        "user_id": "6c1f0b0a-0000-4000-8000-000000000103",
        "org_id": str(DEMO_ORG_ID),
        "role": "employee",
        "site_ids": [str(DEMO_SITE_2_ID)],
        "display_name": "演示他馆员工",
        "employee_no": "E-1003",
        "scopes": [READ_SCOPE],
    },
    "member-demo-token": {
        "user_id": "6c1f0b0a-0000-4000-8000-000000000201",
        "org_id": str(DEMO_ORG_ID),
        "role": "member",
        "site_ids": [str(DEMO_SITE_ID)],
        "display_name": "演示会员",
        "employee_no": None,
        "scopes": [],
    },
    "contractor-demo-token": {
        "user_id": "6c1f0b0a-0000-4000-8000-000000000301",
        "org_id": str(DEMO_ORG_ID),
        "role": "contractor",
        "site_ids": [str(DEMO_SITE_ID)],
        "display_name": "演示外包",
        "employee_no": None,
        "scopes": [READ_SCOPE],
    },
}


class InvalidCredentials(Exception):
    """令牌无效或已过期 → 401。"""


class IamUnavailable(Exception):
    """IAM 超时/5xx → 503，不能当成 401 把人踢出去。"""


@dataclass(frozen=True)
class Principal:
    user_id: str
    org_id: uuid.UUID
    role: str
    site_ids: frozenset[uuid.UUID]
    display_name: str | None = None
    employee_no: str | None = None
    scopes: frozenset[str] = frozenset()

    @property
    def is_employee(self) -> bool:
        return self.role in EMPLOYEE_ROLES

    @property
    def can_read_occupancy(self) -> bool:
        return self.is_employee and READ_SCOPE in self.scopes


class PrincipalProvider(Protocol):
    def resolve(self, token: str) -> Principal: ...


def _principal_from_payload(payload: dict[str, Any]) -> Principal:
    try:
        return Principal(
            user_id=str(payload["user_id"]),
            org_id=uuid.UUID(str(payload["org_id"])),
            role=str(payload["role"]),
            site_ids=frozenset(uuid.UUID(str(s)) for s in payload.get("site_ids", [])),
            display_name=payload.get("display_name"),
            employee_no=payload.get("employee_no"),
            scopes=frozenset(str(s) for s in payload.get("scopes", [])),
        )
    except (KeyError, ValueError) as exc:
        raise InvalidCredentials("IAM 主体信息不完整") from exc


class StubIamProvider:
    """本单桩：固定令牌表；可用 IAM_STUB_TOKENS 追加或覆盖。"""

    def __init__(self, tokens: dict[str, dict[str, Any]]) -> None:
        self._tokens = tokens

    def resolve(self, token: str) -> Principal:
        payload = self._tokens.get(token)
        if payload is None:
            raise InvalidCredentials("未知令牌")
        return _principal_from_payload(payload)


class HttpIamProvider:
    """真实 IAM：内网 HTTP，显式关闭环境代理（本机回环必须 trust_env=False）。"""

    def __init__(self, base_url: str, timeout_seconds: float) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._client: httpx.Client | None = None

    def _http(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                base_url=self._base_url,
                timeout=self._timeout,
                trust_env=False,
                headers={"Accept": "application/json"},
            )
        return self._client

    def resolve(self, token: str) -> Principal:
        try:
            response = self._http().get(
                "/internal/v1/principals/me",
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.HTTPError as exc:
            raise IamUnavailable(f"IAM 请求失败：{type(exc).__name__}") from exc
        if response.status_code == 401:
            raise InvalidCredentials("IAM 拒绝令牌")
        if response.status_code >= 500:
            raise IamUnavailable(f"IAM 返回 {response.status_code}")
        if response.status_code != 200:
            raise IamUnavailable(f"IAM 返回 {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise IamUnavailable("IAM 响应不是 JSON") from exc
        if not isinstance(payload, dict):
            raise IamUnavailable("IAM 响应结构不对")
        return _principal_from_payload(payload)


def merged_stub_tokens(overrides: dict[str, Any]) -> dict[str, dict[str, Any]]:
    tokens = {token: dict(payload) for token, payload in DEMO_TOKENS.items()}
    for token, payload in overrides.items():
        if token == "__disable_demo__":
            continue
        if not isinstance(payload, dict):
            raise ValueError(f"IAM_STUB_TOKENS[{token}] 必须是对象")
        tokens[str(token)] = payload
    if overrides.get("__disable_demo__") is True:
        tokens = {}
    return tokens


def build_provider(settings: Settings) -> PrincipalProvider:
    if settings.iam_base_url:
        return HttpIamProvider(settings.iam_base_url, settings.iam_timeout_seconds)
    return StubIamProvider(merged_stub_tokens(settings.iam_stub_tokens))


def get_provider() -> PrincipalProvider:
    return build_provider(get_settings())
