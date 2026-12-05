"""接口契约：OpenAPI、响应字段集合、健康探针。"""

from __future__ import annotations

from tests.factories import add_space, make_site

URL = "/api/space/occupancy-map"


def test_openapi_documents_the_endpoint(client):
    spec = client.get("/openapi.json").json()
    path = spec["paths"][URL]["get"]
    assert path["summary"] == "按楼层查询房态（空间单元与工位）"
    parameters = {param["name"]: param for param in path["parameters"]}
    assert parameters["floor"]["required"] is True
    assert parameters["site_id"]["required"] is False
    assert "200" in path["responses"]


def test_payload_top_level_contract(client, session, employee_headers):
    make_site(session)
    payload = client.get(URL, params={"floor": "3F"}, headers=employee_headers).json()

    assert set(payload.keys()) == {
        "org_id",
        "site_id",
        "floor",
        "as_of",
        "generated_at",
        "timezone",
        "expiring_within_days",
        "plan",
        "bounds",
        "summary",
        "legend",
        "spaces",
    }
    assert payload["as_of"] == "2026-12-06"
    assert payload["timezone"] == "Asia/Shanghai"


def test_space_item_contract(client, session, employee_headers):
    ctx = make_site(session)
    add_space(session, ctx, "W-311", attributes={"desk_type": "hot", "has_window": True})
    item = client.get(URL, params={"floor": "3F"}, headers=employee_headers).json()["spaces"][0]

    assert set(item.keys()) == {
        "id",
        "code",
        "name",
        "kind",
        "status",
        "status_label",
        "status_reason",
        "floor",
        "capacity",
        "attributes",
        "geometry",
        "tenant",
        "lease",
        "reservation",
        "updated_at",
    }
    assert item["attributes"] == {"desk_type": "hot", "has_window": True}
    assert set(item["geometry"].keys()) == {
        "shape",
        "x",
        "y",
        "width",
        "height",
        "rotation",
        "z_index",
        "polygon",
    }


def test_health_and_readiness(client):
    assert client.get("/healthz").json()["status"] == "ok"
    ready = client.get("/readyz")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"
