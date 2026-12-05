"""验收第 2 条：接口响应包含平面图坐标（可直接渲染）。"""

from __future__ import annotations

import math
import uuid

from app.models import SpaceUnit
from tests.factories import add_lease, add_plan, add_space, add_tenant, make_site

URL = "/api/space/occupancy-map"


def _get(client, headers, floor="3F"):
    response = client.get(URL, params={"floor": floor}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def _by_code(payload):
    return {item["code"]: item for item in payload["spaces"]}


def test_every_space_carries_floor_plan_coordinates(client, session, employee_headers):
    ctx = make_site(session)
    a = add_space(session, ctx, "U-301", kind="unit", x=120, y=240, width=400, height=300)
    b = add_space(session, ctx, "W-311", x=700, y=240, width=80, height=60)
    payload = _get(client, employee_headers)
    items = _by_code(payload)

    for code, model in (("U-301", a), ("W-311", b)):
        geometry = items[code]["geometry"]
        assert geometry == {
            "shape": "rect",
            "x": model.x,
            "y": model.y,
            "width": model.width,
            "height": model.height,
            "rotation": 0,
            "z_index": 0,
            "polygon": None,
        }
        assert isinstance(geometry["x"], int) and isinstance(geometry["y"], int)
        # 坐标必须与库里那张平面图的坐标系一致
        stored = session.get(SpaceUnit, uuid.UUID(items[code]["id"]))
        assert (stored.x, stored.y, stored.width, stored.height) == (
            geometry["x"],
            geometry["y"],
            geometry["width"],
            geometry["height"],
        )

    plan = payload["plan"]
    assert plan["id"] == str(ctx.plan.id)
    assert plan["width"] == 2400 and plan["height"] == 1600
    assert plan["unit"] == "mm"
    assert plan["version"] == 7


def test_polygon_space_keeps_vertices(client, session, employee_headers):
    ctx = make_site(session)
    polygon = [[900, 300], [1080, 300], [1080, 420], [960, 480], [900, 420]]
    add_space(
        session,
        ctx,
        "U-305",
        kind="unit",
        shape="polygon",
        polygon=polygon,
        x=900,
        y=300,
        width=180,
        height=180,
    )

    item = _by_code(_get(client, employee_headers))["U-305"]
    assert item["geometry"]["shape"] == "polygon"
    assert item["geometry"]["polygon"] == polygon

    bounds = _get(client, employee_headers)["bounds"]
    assert bounds == {"min_x": 900.0, "min_y": 300.0, "max_x": 1080.0, "max_y": 480.0}


def test_rotated_rect_bounds_cover_rotated_corners(client, session, employee_headers):
    ctx = make_site(session)
    add_space(session, ctx, "W-330", x=500, y=500, width=100, height=100, rotation=45)
    payload = _get(client, employee_headers)

    bounds = payload["bounds"]
    half_diagonal = 100 * math.sqrt(2) / 2
    expected_min = 550 - half_diagonal
    expected_max = 550 + half_diagonal
    assert abs(bounds["min_x"] - expected_min) < 0.2
    assert abs(bounds["min_y"] - expected_min) < 0.2
    assert abs(bounds["max_x"] - expected_max) < 0.2
    assert abs(bounds["max_y"] - expected_max) < 0.2
    assert payload["spaces"][0]["geometry"]["rotation"] == 45


def test_spaces_from_stale_plan_are_not_rendered_but_counted(
    client, session, employee_headers
):
    ctx = make_site(session)
    add_space(session, ctx, "W-341", x=10, y=10)
    old_plan = add_plan(session, ctx, version=6, current=False)
    add_space(session, ctx, "W-342", x=200, y=10, plan=old_plan)

    payload = _get(client, employee_headers)
    codes = [item["code"] for item in payload["spaces"]]
    assert codes == ["W-341"]
    # 旧版本平面图上的空间不能混进来（坐标会对不上），但要让人看得见这个数
    assert payload["summary"]["stale_geometry"] == 1
    assert payload["plan"]["version"] == 7


def test_spaces_are_sorted_naturally_by_code(client, session, employee_headers):
    ctx = make_site(session)
    for index, code in enumerate(["W-10", "W-2", "W-1"]):
        add_space(session, ctx, code, x=index * 200, y=10)

    codes = [item["code"] for item in _get(client, employee_headers)["spaces"]]
    assert codes == ["W-1", "W-2", "W-10"]


def test_non_vacant_spaces_still_expose_geometry(client, session, employee_headers, today):
    from datetime import timedelta

    ctx = make_site(session)
    tenant = add_tenant(session, ctx)
    leased = add_space(session, ctx, "W-351", x=100, y=100)
    add_lease(session, ctx, leased, tenant, ends_on=today + timedelta(days=100))
    add_space(session, ctx, "W-352", x=300, y=100, lifecycle="maintenance")
    add_space(session, ctx, "W-353", x=500, y=100, lifecycle="disabled")

    items = _by_code(_get(client, employee_headers))
    for code, status in (("W-351", "leased"), ("W-352", "maintenance"), ("W-353", "disabled")):
        assert items[code]["status"] == status
        assert items[code]["geometry"]["x"] is not None
        assert items[code]["geometry"]["width"] > 0
        assert items[code]["geometry"]["height"] > 0
