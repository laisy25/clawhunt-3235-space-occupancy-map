"""状态优先级与占用推导：维修/停用压过租约，租约压过预留，过期即回空置。"""

from __future__ import annotations

from datetime import timedelta

from tests.factories import (
    add_lease,
    add_reservation,
    add_space,
    add_tenant,
    make_site,
)

URL = "/api/space/occupancy-map"


def _items(client, headers):
    response = client.get(URL, params={"floor": "3F"}, headers=headers)
    assert response.status_code == 200, response.text
    return {item["code"]: item for item in response.json()["spaces"]}


def _payload(client, headers):
    response = client.get(URL, params={"floor": "3F"}, headers=headers)
    assert response.status_code == 200
    return response.json()


def test_maintenance_beats_lease_but_still_shows_tenant(
    client, session, employee_headers, today
):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-361", lifecycle="maintenance")
    tenant = add_tenant(session, ctx)
    add_lease(session, ctx, space, tenant, ends_on=today + timedelta(days=120))

    item = _items(client, employee_headers)["W-361"]
    assert item["status"] == "maintenance"
    assert item["status_reason"] == "lifecycle_maintenance"
    assert item["tenant"]["short_name"] == "星海数科"
    assert item["lease"]["days_to_expiry"] == 120
    assert item["reservation"] is None


def test_disabled_beats_reservation(client, session, employee_headers, clock):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-362", lifecycle="disabled")
    add_reservation(session, ctx, space, expires_at=clock.now + timedelta(hours=24))

    payload = _payload(client, employee_headers)
    item = payload["spaces"][0]
    assert item["status"] == "disabled"
    assert item["status_reason"] == "lifecycle_disabled"
    assert item["reservation"] is None
    assert payload["summary"]["by_status"]["reserved"] == 0


def test_active_hold_is_reserved(client, session, employee_headers, clock):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-363")
    add_reservation(session, ctx, space, expires_at=clock.now + timedelta(hours=48))

    item = _items(client, employee_headers)["W-363"]
    assert item["status"] == "reserved"
    assert item["status_reason"] == "reservation_held"
    assert item["reservation"]["expires_in_hours"] == 48.0
    assert item["reservation"]["prospect_name"] == "候选客户（演示）"
    assert item["tenant"] is None and item["lease"] is None


def test_expired_hold_is_vacant(client, session, employee_headers, clock):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-364")
    add_reservation(session, ctx, space, expires_at=clock.now - timedelta(minutes=30))

    item = _items(client, employee_headers)["W-364"]
    assert item["status"] == "vacant"
    assert item["reservation"] is None


def test_cancelled_hold_is_vacant(client, session, employee_headers, clock):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-365")
    add_reservation(
        session,
        ctx,
        space,
        expires_at=clock.now + timedelta(hours=10),
        status="cancelled",
    )

    item = _items(client, employee_headers)["W-365"]
    assert item["status"] == "vacant"


def test_lease_beats_hold(client, session, employee_headers, today, clock):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-366")
    tenant = add_tenant(session, ctx)
    add_lease(session, ctx, space, tenant, ends_on=today + timedelta(days=100))
    add_reservation(session, ctx, space, expires_at=clock.now + timedelta(hours=10))

    item = _items(client, employee_headers)["W-366"]
    assert item["status"] == "leased"
    # 租约优先时不再回预留块，避免前端出现“已租又有预留”的矛盾展示
    assert item["reservation"] is None


def test_soft_deleted_space_is_not_returned(client, session, employee_headers):
    ctx = make_site(session)
    add_space(session, ctx, "W-367", x=10, y=10)
    add_space(session, ctx, "W-368", x=200, y=10, deleted=True)

    payload = _payload(client, employee_headers)
    codes = [item["code"] for item in payload["spaces"]]
    assert codes == ["W-367"]
    assert payload["summary"]["total"] == 1


def test_legend_covers_six_statuses_in_priority_order(client, session, employee_headers):
    make_site(session)
    legend = _payload(client, employee_headers)["legend"]

    assert [row["status"] for row in legend] == [
        "vacant",
        "reserved",
        "leased",
        "expiring",
        "maintenance",
        "disabled",
    ]
    assert [row["priority"] for row in legend] == sorted(row["priority"] for row in legend)
    labels = {row["status"]: row["label"] for row in legend}
    assert labels["expiring"] == "30 天内到期"
    assert labels["disabled"] == "停用"


def test_tenant_block_only_exposes_short_name(client, session, employee_headers, today):
    ctx = make_site(session)
    space = add_space(session, ctx, "W-369")
    tenant = add_tenant(session, ctx, short_name="星海数科")
    add_lease(session, ctx, space, tenant, ends_on=today + timedelta(days=60))

    item = _items(client, employee_headers)["W-369"]
    assert set(item["tenant"].keys()) == {"id", "short_name"}
    assert item["tenant"]["short_name"] == "星海数科"
    assert "monthly_fee_fen" not in item["lease"]
    assert "contract_no" in item["lease"]
