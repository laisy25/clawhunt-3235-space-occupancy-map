"""IAM 接入缝：桩/真实现可切换，IAM 抖动不能变成“未登录”。"""

from __future__ import annotations

from app.config import load_settings
from app.services.iam import (
    HttpIamProvider,
    IamUnavailable,
    InvalidCredentials,
    StubIamProvider,
    build_provider,
    merged_stub_tokens,
)

URL = "/api/space/occupancy-map"


class _FailingProvider:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def resolve(self, token: str):  # noqa: ANN201
        raise self.error


def test_stub_provider_is_used_without_iam_base_url(monkeypatch):
    monkeypatch.delenv("IAM_BASE_URL", raising=False)
    settings = load_settings()
    assert isinstance(build_provider(settings), StubIamProvider)


def test_http_provider_is_used_when_iam_base_url_is_set(monkeypatch):
    monkeypatch.setenv("IAM_BASE_URL", "http://127.0.0.1:5999")
    settings = load_settings()
    provider = build_provider(settings)
    assert isinstance(provider, HttpIamProvider)


def test_stub_tokens_can_be_extended_without_losing_demo_tokens():
    tokens = merged_stub_tokens(
        {
            "custom-token": {
                "user_id": "u-1",
                "org_id": "0f0e0d0c-0b0a-4a4a-8a8a-000000000001",
                "role": "employee",
                "site_ids": ["0f0e0d0c-0b0a-4a4a-8a8a-000000000002"],
                "scopes": ["space:occupancy:read"],
            }
        }
    )
    assert "emp-demo-token" in tokens
    assert "custom-token" in tokens


def test_demo_tokens_can_be_disabled_for_production_like_runs():
    assert merged_stub_tokens({"__disable_demo__": True}) == {}


def test_iam_unavailable_maps_to_503_not_401(client, session, employee_headers):
    from app.api.deps import get_provider
    from app.main import app

    app.dependency_overrides[get_provider] = lambda: _FailingProvider(
        IamUnavailable("connect timeout")
    )
    try:
        response = client.get(URL, params={"floor": "3F"}, headers=employee_headers)
    finally:
        app.dependency_overrides.pop(get_provider, None)

    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "iam_unavailable"
    assert response.headers["retry-after"] == "2"


def test_invalid_credentials_still_maps_to_401(client, session, employee_headers):
    from app.api.deps import get_provider
    from app.main import app

    app.dependency_overrides[get_provider] = lambda: _FailingProvider(
        InvalidCredentials("expired")
    )
    try:
        response = client.get(URL, params={"floor": "3F"}, headers=employee_headers)
    finally:
        app.dependency_overrides.pop(get_provider, None)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"
