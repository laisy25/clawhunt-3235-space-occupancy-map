"""缓存与请求追踪：房态是高频只读接口，ETag 让平面图轮询几乎不传大 body。"""

from __future__ import annotations

from datetime import timedelta

from tests.factories import add_lease, add_space, add_tenant, make_site

URL = "/api/space/occupancy-map"


def _get(client, headers, floor="3F", extra=None):
    merged = dict(headers)
    merged.update(extra or {})
    return client.get(URL, params={"floor": floor}, headers=merged)


def test_etag_header_and_private_cache_control(client, session, employee_headers):
    make_site(session)
    response = _get(client, employee_headers)
    assert response.status_code == 200
    assert response.headers["etag"].startswith('"')
    assert response.headers["cache-control"] == "private, max-age=10"


def test_if_none_match_returns_304_without_body(client, session, employee_headers):
    make_site(session)
    first = _get(client, employee_headers)
    etag = first.headers["etag"]

    second = _get(client, employee_headers, extra={"If-None-Match": etag})
    assert second.status_code == 304
    assert second.content == b""
    assert second.headers["etag"] == etag


def test_weak_etag_also_matches(client, session, employee_headers):
    make_site(session)
    etag = _get(client, employee_headers).headers["etag"]
    response = _get(client, employee_headers, extra={"If-None-Match": f"W/{etag}"})
    assert response.status_code == 304


def test_stale_etag_returns_full_payload(client, session, employee_headers, today):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-311")
    tenant = add_tenant(session, ctx)
    etag = _get(client, employee_headers).headers["etag"]

    # 新签一条租约后 ETag 必须变，否则前端会一直看旧房态
    add_lease(session, ctx, space, tenant, ends_on=today + timedelta(days=90))
    response = _get(client, employee_headers, extra={"If-None-Match": etag})
    assert response.status_code == 200
    assert response.headers["etag"] != etag
    assert response.json()["spaces"][0]["status"] == "leased"


def test_request_id_is_generated_when_absent(client, session, employee_headers):
    make_site(session)
    response = _get(client, employee_headers)
    request_id = response.headers["x-request-id"]
    assert len(request_id) == 32
    assert all(char in "0123456789abcdef" for char in request_id)


def test_request_id_is_echoed_when_valid(client, session, employee_headers):
    make_site(session)
    response = _get(
        client, employee_headers, extra={"X-Request-Id": "trace-0001"}
    )
    assert response.headers["x-request-id"] == "trace-0001"


def test_etag_is_stable_while_data_is_unchanged(client, session, employee_headers):
    """时间往前走一秒不能让 ETag 变，否则条件请求永远拿不到 304。"""
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from app.api.deps import get_clock
    from app.main import app
    from app.services.clock import Clock

    make_site(session)
    now = datetime(2026, 12, 6, 9, 30, tzinfo=ZoneInfo("Asia/Shanghai"))
    app.dependency_overrides[get_clock] = lambda: Clock(now=now, timezone_name="Asia/Shanghai")
    first = _get(client, employee_headers)
    etag = first.headers["etag"]

    app.dependency_overrides[get_clock] = lambda: Clock(
        now=now + timedelta(seconds=1), timezone_name="Asia/Shanghai"
    )
    second = _get(client, employee_headers, extra={"If-None-Match": etag})
    assert second.status_code == 304
    assert second.headers["etag"] == etag
