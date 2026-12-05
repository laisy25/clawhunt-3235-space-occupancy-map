"""入参解析与数据范围：楼层写法、非法 UUID、缺平面图、跨馆隔离。"""

from __future__ import annotations

import pytest

from tests.factories import add_space, make_site, other_site_ctx

URL = "/api/space/occupancy-map"


def _get(client, headers, **params):
    return client.get(URL, params=params, headers=headers)


@pytest.mark.parametrize("floor", ["3", "3F", "3f", "03F", "3层"])
def test_floor_spellings_resolve_to_same_floor(client, session, employee_headers, floor):
    ctx = make_site(session, level=3, label="3F")
    add_space(session, ctx, "W-311")

    response = _get(client, employee_headers, floor=floor)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["floor"]["level"] == 3
    assert body["floor"]["label"] == "3F"
    assert len(body["spaces"]) == 1


def test_non_numeric_label_like_mezzanine_matches(client, session, employee_headers):
    ctx = make_site(session, level=0, label="M")
    add_space(session, ctx, "W-001")

    response = _get(client, employee_headers, floor="m")
    assert response.status_code == 200, response.text
    assert response.json()["floor"]["label"] == "M"


def test_unknown_floor_is_404(client, session, employee_headers):
    make_site(session)
    response = _get(client, employee_headers, floor="9F")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "floor_not_found"
    assert body["error"]["details"]["floor"] == "9F"


def test_blank_floor_is_400(client, session, employee_headers):
    make_site(session)
    response = _get(client, employee_headers, floor="   ")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_floor"


def test_missing_floor_parameter_is_422(client, session, employee_headers):
    make_site(session)
    response = client.get(URL, headers=employee_headers)
    assert response.status_code == 422


def test_invalid_site_uuid_is_400(client, session, employee_headers):
    make_site(session)
    response = _get(client, employee_headers, floor="3F", site_id="not-a-uuid")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_site_id"


def test_floor_without_plan_is_404(client, session, employee_headers):
    make_site(session, with_plan=False)
    response = _get(client, employee_headers, floor="3F")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "floor_plan_missing"


def test_same_floor_label_in_other_site_is_not_visible(
    client, session, multi_site_headers
):
    make_site(session, level=3, label="3F")
    other = other_site_ctx(session)

    own = _get(
        client,
        multi_site_headers,
        floor="3F",
        site_id="0f0e0d0c-0b0a-4a4a-8a8a-000000000002",
    )
    assert own.status_code == 200
    foreign = _get(
        client,
        multi_site_headers,
        floor="3F",
        site_id="0f0e0d0c-0b0a-4a4a-8a8a-000000000003",
    )
    assert foreign.status_code == 404
    assert foreign.json()["error"]["code"] == "floor_not_found"
    assert own.json()["site_id"] != str(other.site_id)
