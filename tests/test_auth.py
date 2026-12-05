"""验收第 3 条：会员身份访问返回 403；同时把身份/数据范围的边界一次钉死。"""

from __future__ import annotations

from datetime import timedelta

from tests.factories import add_lease, add_space, add_tenant, make_site

URL = "/api/space/occupancy-map"


def _get(client, headers=None, floor="3F", **params):
    return client.get(URL, params={"floor": floor, **params}, headers=headers or {})


def test_member_identity_gets_403(client, session, member_headers, today):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-311")
    tenant = add_tenant(session, ctx, short_name="星海数科")
    add_lease(session, ctx, space, tenant, ends_on=today + timedelta(days=90))

    response = _get(client, member_headers)
    assert response.status_code == 403
    body = response.json()
    assert body["error"]["code"] == "forbidden_member_portal"
    # 403 响应不能顺手把房态带出来：会员连空间列表都看不到
    assert "spaces" not in body
    assert "plan" not in body
    assert "星海数科" not in response.text


def test_member_cannot_escape_by_passing_site_id(client, session, member_headers):
    make_site(session)
    response = _get(client, member_headers, site_id="0f0e0d0c-0b0a-4a4a-8a8a-000000000002")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_member_portal"


def test_missing_token_is_401_with_www_authenticate(client):
    response = _get(client)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"
    assert response.headers["www-authenticate"].startswith("Bearer")


def test_unknown_token_is_401(client):
    response = _get(client, {"Authorization": "Bearer nope-not-a-token"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_token"


def test_malformed_authorization_header_is_401(client):
    response = _get(client, {"Authorization": "Basic YWJjOmRlZg=="})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_contractor_with_scope_is_still_forbidden(client, session):
    """外包有读权限但不在员工角色集合里，同样进不来。"""
    make_site(session)
    response = _get(client, {"Authorization": "Bearer contractor-demo-token"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_member_portal"


def test_employee_of_another_site_gets_403(client, session, employee_headers):
    make_site(session)
    response = _get(
        client,
        employee_headers,
        site_id="0f0e0d0c-0b0a-4a4a-8a8a-000000000003",
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_site_scope"


def test_multi_site_employee_must_name_site(client, session, multi_site_headers):
    make_site(session)
    response = _get(client, multi_site_headers)
    assert response.status_code == 400
    body = response.json()
    assert body["error"]["code"] == "site_id_required"
    assert len(body["error"]["details"]["site_ids"]) == 2


def test_multi_site_employee_can_read_named_site(client, session, multi_site_headers):
    make_site(session)
    response = _get(
        client,
        multi_site_headers,
        site_id="0f0e0d0c-0b0a-4a4a-8a8a-000000000002",
    )
    assert response.status_code == 200, response.text
    assert response.json()["site_id"] == "0f0e0d0c-0b0a-4a4a-8a8a-000000000002"


def test_single_site_employee_may_pass_own_site_explicitly(
    client, session, employee_headers
):
    make_site(session)
    response = _get(
        client,
        employee_headers,
        site_id="0f0e0d0c-0b0a-4a4a-8a8a-000000000002",
    )
    assert response.status_code == 200


def test_iam_token_header_fallback_works(client, session):
    make_site(session)
    response = client.get(
        URL, params={"floor": "3F"}, headers={"X-IAM-Token": "emp-demo-token"}
    )
    assert response.status_code == 200


def test_error_body_carries_request_id(client):
    response = client.get(
        URL, params={"floor": "3F"}, headers={"X-Request-Id": "req-abc-123"}
    )
    assert response.status_code == 401
    assert response.json()["request_id"] == "req-abc-123"
    assert response.headers["x-request-id"] == "req-abc-123"
