"""验收第 1 条：30 天内到期的工位返回 expiring。"""

from __future__ import annotations

from datetime import timedelta

from tests.factories import add_lease, add_space, add_tenant, make_site

URL = "/api/space/occupancy-map"


def _fetch(client, headers, floor="3F", **params):
    return client.get(URL, params={"floor": floor, **params}, headers=headers)


def _by_code(payload):
    return {item["code"]: item for item in payload["spaces"]}


def test_workstation_expiring_in_14_days_returns_expiring(
    client, session, employee_headers, today
):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-311", x=120, y=160)
    tenant = add_tenant(session, ctx)
    ends_on = today + timedelta(days=14)
    add_lease(session, ctx, space, tenant, ends_on=ends_on, contract_no="HT-2026-0311")

    response = _fetch(client, employee_headers)
    assert response.status_code == 200
    payload = response.json()
    item = _by_code(payload)["W-311"]

    assert item["status"] == "expiring"
    assert item["status_label"] == "30 天内到期"
    assert item["status_reason"] == "lease_expiring_within_window"
    assert item["lease"]["days_to_expiry"] == 14
    assert item["lease"]["ends_on"] == ends_on.isoformat()
    assert item["lease"]["contract_no"] == "HT-2026-0311"
    assert item["tenant"]["short_name"] == "星海数科"
    assert payload["summary"]["expiring"] == 1
    assert payload["expiring_within_days"] == 30


def test_exactly_30_days_is_still_expiring(client, session, employee_headers, today):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-312")
    tenant = add_tenant(session, ctx)
    add_lease(session, ctx, space, tenant, ends_on=today + timedelta(days=30))

    item = _by_code(_fetch(client, employee_headers).json())["W-312"]
    assert item["status"] == "expiring"
    assert item["lease"]["days_to_expiry"] == 30


def test_31_days_is_leased_not_expiring(client, session, employee_headers, today):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-313")
    tenant = add_tenant(session, ctx)
    add_lease(session, ctx, space, tenant, ends_on=today + timedelta(days=31))

    item = _by_code(_fetch(client, employee_headers).json())["W-313"]
    assert item["status"] == "leased"
    assert item["status_reason"] == "lease_active"
    assert item["lease"]["days_to_expiry"] == 31


def test_lease_ending_today_is_expiring_with_zero_days(
    client, session, employee_headers, today
):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-314")
    tenant = add_tenant(session, ctx)
    add_lease(session, ctx, space, tenant, ends_on=today)

    item = _by_code(_fetch(client, employee_headers).json())["W-314"]
    assert item["status"] == "expiring"
    assert item["lease"]["days_to_expiry"] == 0


def test_lease_ended_yesterday_falls_back_to_vacant(
    client, session, employee_headers, today
):
    """历史租约状态没来得及改成 expired 时，不能继续显示“已租”。"""
    ctx = make_site(session)
    space = add_space(session, ctx, "W-315")
    tenant = add_tenant(session, ctx)
    add_lease(session, ctx, space, tenant, ends_on=today - timedelta(days=1))

    item = _by_code(_fetch(client, employee_headers).json())["W-315"]
    assert item["status"] == "vacant"
    assert item["status_reason"] == "no_active_lease"
    assert item["lease"] is None
    assert item["tenant"] is None


def test_terminated_lease_is_ignored(client, session, employee_headers, today):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-316")
    tenant = add_tenant(session, ctx)
    add_lease(
        session,
        ctx,
        space,
        tenant,
        ends_on=today + timedelta(days=10),
        status="terminated",
    )

    item = _by_code(_fetch(client, employee_headers).json())["W-316"]
    assert item["status"] == "vacant"


def test_lease_starting_tomorrow_is_not_yet_leased(client, session, employee_headers, today):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-317")
    tenant = add_tenant(session, ctx)
    add_lease(
        session,
        ctx,
        space,
        tenant,
        starts_on=today + timedelta(days=1),
        ends_on=today + timedelta(days=200),
    )

    item = _by_code(_fetch(client, employee_headers).json())["W-317"]
    assert item["status"] == "vacant"


def test_soft_deleted_lease_is_ignored(client, session, employee_headers, today):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-318")
    tenant = add_tenant(session, ctx)
    add_lease(
        session,
        ctx,
        space,
        tenant,
        ends_on=today + timedelta(days=5),
        deleted=True,
    )

    item = _by_code(_fetch(client, employee_headers).json())["W-318"]
    assert item["status"] == "vacant"


def test_summary_counts_each_status(client, session, employee_headers, today):
    ctx = make_site(session)
    tenant = add_tenant(session, ctx)
    expiring = add_space(session, ctx, "W-321", x=10, y=10)
    leased = add_space(session, ctx, "W-322", x=100, y=10)
    vacant = add_space(session, ctx, "W-323", x=190, y=10)
    maintenance = add_space(session, ctx, "W-324", x=280, y=10, lifecycle="maintenance")
    add_lease(session, ctx, expiring, tenant, ends_on=today + timedelta(days=3))
    add_lease(session, ctx, leased, tenant, ends_on=today + timedelta(days=90))

    payload = _fetch(client, employee_headers).json()
    by_status = payload["summary"]["by_status"]

    assert by_status["expiring"] == 1
    assert by_status["leased"] == 1
    assert by_status["vacant"] == 1
    assert by_status["maintenance"] == 1
    assert by_status["reserved"] == 0
    assert by_status["disabled"] == 0
    assert sum(by_status.values()) == payload["summary"]["total"] == 4
    assert vacant.code == "W-323" and maintenance.code == "W-324"
