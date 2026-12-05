"""查询预算：一屏房态一次请求，不能出现 N+1（100 个工位也还是 6 条 SQL 以内）。"""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import event

from app.db import get_engine
from tests.factories import add_lease, add_space, add_tenant, make_site

URL = "/api/space/occupancy-map"


def _count_selects(callable_):
    statements: list[str] = []

    def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", before_cursor_execute)
    try:
        result = callable_()
    finally:
        event.remove(engine, "before_cursor_execute", before_cursor_execute)
    return result, statements


def test_floor_with_many_spaces_uses_bounded_query_count(
    client, session, employee_headers, today
):
    ctx = make_site(session)
    tenant = add_tenant(session, ctx)
    for index in range(40):
        space = add_space(session, ctx, f"W-{index:03d}", x=(index % 8) * 120, y=(index // 8) * 100)
        if index % 3 == 0:
            add_lease(
                session,
                ctx,
                space,
                tenant,
                ends_on=today + timedelta(days=10 + index),
                contract_no=f"HT-{index:04d}",
            )

    response, statements = _count_selects(
        lambda: client.get(URL, params={"floor": "3F"}, headers=employee_headers)
    )

    assert response.status_code == 200
    assert len(response.json()["spaces"]) == 40
    # floor / plan / spaces / leases / reservations / tenants = 6
    assert len(statements) <= 6, [s.split()[0:6] for s in statements]


def test_payload_size_is_reasonable_for_a_floor_snapshot(
    client, session, employee_headers
):
    ctx = make_site(session)
    for index in range(40):
        add_space(session, ctx, f"W-{index:03d}", x=(index % 8) * 120, y=(index // 8) * 100)

    response = client.get(URL, params={"floor": "3F"}, headers=employee_headers)
    assert response.status_code == 200
    # 40 个空间 + 平面图元信息，JSON 体积应在 60KB 以内（gzip 后更小）
    assert len(response.content) < 60_000
