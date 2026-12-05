"""可复跑的证据采集：pytest 全量输出 + 真实 HTTP 请求记录，写成 UTF-8（LF）。

用法：
    TEST_DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5789/occupancy3235 \
        python scripts/collect_evidence.py --tests
    DEMO_BASE_URL=http://127.0.0.1:5792 python scripts/collect_evidence.py --live
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "evidence"
EMPLOYEE = {"Authorization": "Bearer emp-demo-token"}
MEMBER = {"Authorization": "Bearer member-demo-token"}


def collect_tests() -> int:
    env = os.environ.copy()
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    result = subprocess.run(
        [sys.executable, "-m", "pytest"],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    text = result.stdout + (("\n" + result.stderr) if result.stderr.strip() else "")
    EVIDENCE.mkdir(exist_ok=True)
    target = EVIDENCE / "tests.txt"
    target.write_text(text, encoding="utf-8", newline="\n")
    print(text[-1200:])
    print(f"exit={result.returncode} -> {target} ({target.stat().st_size} bytes)")
    return result.returncode


def _client() -> httpx.Client:
    base_url = os.environ.get("DEMO_BASE_URL", "http://127.0.0.1:5792")
    return httpx.Client(base_url=base_url, timeout=10.0, trust_env=False)


def _dump(response: httpx.Response) -> str:
    return json.dumps(response.json(), ensure_ascii=False, indent=2, sort_keys=True)


def collect_live() -> int:
    client = _client()
    lines: list[str] = []
    lines.append("房态接口 · 真实 HTTP 运行记录")
    lines.append(f"时间：{datetime.now().astimezone().isoformat(timespec='seconds')}")
    lines.append("服务：python -m uvicorn app.main:app（本机 127.0.0.1:5792）")
    lines.append("数据库：PostgreSQL 16.9，Alembic 0001_space_units，app.seed 写入 3F/4F 演示数据")
    lines.append("")

    health = client.get("/healthz")
    ready = client.get("/readyz")
    lines.append(f"== 健康探针 ==\nGET /healthz -> {health.status_code} {health.text}")
    lines.append(f"GET /readyz  -> {ready.status_code} {ready.text}\n")

    response = client.get(
        "/api/space/occupancy-map", params={"floor": "3F"}, headers=EMPLOYEE
    )
    payload = response.json()
    lines.append("== 1) 员工查询 3F 房态 ==")
    lines.append("GET /api/space/occupancy-map?floor=3F")
    lines.append("Authorization: Bearer emp-demo-token")
    lines.append(f"HTTP {response.status_code}")
    lines.append(f"ETag: {response.headers.get('etag')}")
    lines.append(f"Cache-Control: {response.headers.get('cache-control')}")
    lines.append(f"X-Request-Id: {response.headers.get('x-request-id')}")
    lines.append("")
    lines.append("plan: " + json.dumps(payload["plan"], ensure_ascii=False, sort_keys=True))
    lines.append("bounds: " + json.dumps(payload["bounds"], ensure_ascii=False, sort_keys=True))
    lines.append(
        "summary: " + json.dumps(payload["summary"], ensure_ascii=False, sort_keys=True)
    )
    lines.append("")
    lines.append(
        "code       kind         status        tenant.short_name  lease.ends_on  geometry(x,y,w,h,rotation,shape)"
    )
    for item in payload["spaces"]:
        geometry = item["geometry"]
        tenant = (item["tenant"] or {}).get("short_name", "-")
        ends_on = (item["lease"] or {}).get("ends_on", "-")
        lines.append(
            f"{item['code']:<10} {item['kind']:<12} {item['status']:<13} "
            f"{tenant:<17} {ends_on:<13} "
            f"({geometry['x']},{geometry['y']},{geometry['width']},{geometry['height']},{geometry['rotation']},{geometry['shape']})"
        )
    expiring = next(item for item in payload["spaces"] if item["status"] == "expiring")
    lines.append("")
    lines.append("expiring 样例（验收 1）：")
    lines.append(
        json.dumps(
            {
                "code": expiring["code"],
                "status": expiring["status"],
                "status_label": expiring["status_label"],
                "lease": expiring["lease"],
                "tenant": expiring["tenant"],
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
    )
    geometry = payload["spaces"][0]["geometry"]
    lines.append("")
    lines.append("geometry 样例（验收 2）：")
    lines.append(json.dumps(geometry, ensure_ascii=False, sort_keys=True))
    lines.append("")

    for floor_value in ("3", "03F", "3层"):
        alias = client.get(
            "/api/space/occupancy-map", params={"floor": floor_value}, headers=EMPLOYEE
        )
        lines.append(
            f"floor={floor_value!r} -> HTTP {alias.status_code}, "
            f"floor.label={alias.json()['floor']['label']}, total={alias.json()['summary']['total']}"
        )
    lines.append("")

    etag = response.headers["etag"]
    conditional = client.get(
        "/api/space/occupancy-map",
        params={"floor": "3F"},
        headers={**EMPLOYEE, "If-None-Match": etag},
    )
    lines.append("== 2) ETag 条件请求 ==")
    lines.append(f"If-None-Match: {etag}")
    lines.append(f"HTTP {conditional.status_code}, body={conditional.content!r}, "
                 f"ETag={conditional.headers.get('etag')}")
    lines.append("")

    member = client.get(
        "/api/space/occupancy-map", params={"floor": "3F"}, headers=MEMBER
    )
    lines.append("== 3) 会员身份访问（验收 3）==")
    lines.append("Authorization: Bearer member-demo-token")
    lines.append(f"HTTP {member.status_code}")
    lines.append(member.text)
    lines.append("")

    anonymous = client.get("/api/space/occupancy-map", params={"floor": "3F"})
    lines.append("== 4) 无令牌 ==")
    lines.append(f"HTTP {anonymous.status_code}（WWW-Authenticate: {anonymous.headers.get('www-authenticate')}）")
    lines.append(anonymous.text)
    lines.append("")

    missing = client.get(
        "/api/space/occupancy-map", params={"floor": "9F"}, headers=EMPLOYEE
    )
    lines.append("== 5) 不存在的楼层 ==")
    lines.append(f"GET ?floor=9F -> HTTP {missing.status_code}")
    lines.append(missing.text)
    lines.append("")

    unknown = client.get(
        "/api/space/occupancy-map",
        params={"floor": "3F"},
        headers={"Authorization": "Bearer not-a-real-token"},
    )
    lines.append("== 6) 伪造令牌 ==")
    lines.append(f"HTTP {unknown.status_code}")
    lines.append(unknown.text)
    lines.append("")

    other_floor = client.get(
        "/api/space/occupancy-map", params={"floor": "4F"}, headers=EMPLOYEE
    )
    lines.append("== 7) 4F（楼层隔离）==")
    lines.append(
        f"HTTP {other_floor.status_code}, codes="
        f"{[item['code'] for item in other_floor.json()['spaces']]}"
    )
    lines.append("")

    lines.append("== 8) OpenAPI 片段 ==")
    spec = client.get("/openapi.json").json()
    lines.append(json.dumps(spec["paths"]["/api/space/occupancy-map"], ensure_ascii=False, indent=2))

    EVIDENCE.mkdir(exist_ok=True)
    target = EVIDENCE / "live-run.txt"
    target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines[:40]))
    print(f"... -> {target} ({target.stat().st_size} bytes)")
    return 0


def collect_schema() -> int:
    """把真实库的表结构、约束、索引与行数写成 schema.txt。"""
    from sqlalchemy import create_engine, text

    url = os.environ.get("DATABASE_URL") or os.environ.get("DEMO_DATABASE_URL")
    if not url:
        raise SystemExit("需要 DATABASE_URL（真实 PostgreSQL 连接串）")
    engine = create_engine(url)
    lines: list[str] = ["房态接口 · 真实 PostgreSQL 库结构与约束", ""]
    with engine.connect() as conn:
        version = conn.execute(text("SHOW server_version")).scalar_one()
        current = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
        lines.append(f"PostgreSQL {version}；alembic_version = {current}")
        lines.append("")
        tables = [
            row[0]
            for row in conn.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"
                )
            )
        ]
        for table in tables:
            lines.append(f"== {table} ==")
            columns = conn.execute(
                text(
                    "SELECT column_name, data_type, is_nullable, column_default "
                    "FROM information_schema.columns "
                    "WHERE table_schema='public' AND table_name=:table ORDER BY ordinal_position"
                ),
                {"table": table},
            ).all()
            for name, data_type, nullable, default in columns:
                suffix = f" default {default}" if default else ""
                lines.append(f"  {name:<20} {data_type:<26} null={nullable}{suffix}")
            constraints = conn.execute(
                text(
                    "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
                    "WHERE conrelid = to_regclass(:table) ORDER BY conname"
                ),
                {"table": table},
            ).all()
            for name, definition in constraints:
                lines.append(f"  CONSTRAINT {name}: {definition}")
            indexes = conn.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes "
                    "WHERE schemaname='public' AND tablename=:table ORDER BY indexname"
                ),
                {"table": table},
            ).all()
            for name, definition in indexes:
                lines.append(f"  INDEX {name}: {definition}")
            count = conn.execute(text(f'SELECT count(*) FROM "{table}"')).scalar_one()
            lines.append(f"  rows: {count}")
            lines.append("")

    EVIDENCE.mkdir(exist_ok=True)
    target = EVIDENCE / "schema.txt"
    target.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines[:25]))
    print(f"... -> {target} ({target.stat().st_size} bytes)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tests", action="store_true")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--schema", action="store_true")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    if not (args.tests or args.live or args.schema or args.all):
        parser.error("需要 --tests / --live / --schema / --all")
    code = 0
    if args.tests or args.all:
        code |= collect_tests()
    if args.live or args.all:
        code |= collect_live()
    if args.schema or args.all:
        code |= collect_schema()
    return code


if __name__ == "__main__":
    raise SystemExit(main())
