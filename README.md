# 会员空间平台 · 房态查询接口（S2-SPACE-010）

按楼层返回全部空间单元与工位的当前状态，坐标直接来自该楼层当前版本的平面图数据，前端拿到即可渲染。
员工专用；会员身份与外部账号一律 403。

技术栈：Python 3.11+ / FastAPI / SQLAlchemy 2 / Alembic / PostgreSQL 16（JSONB、部分唯一索引）。
本服务只做这一个只读接口，不写库、不推送、不调第三方 SDK。

## 交付物

| 交付物 | 位置 | 说明 |
| --- | --- | --- |
| 接口实现 | `app/api/occupancy.py` | `GET /api/space/occupancy-map`，员工鉴权、数据范围、条件请求 |
| 房态聚合 | `app/services/occupancy.py` | 状态优先级、30 天到期窗口、坐标与包围盒、图例 |
| 楼层解析 | `app/services/floors.py` | `3` / `3F` / `03F` / `3层` / `B1` 归一到楼层 |
| 模型 | `app/models.py` | 空间、平面图、租约、预留、会员企业；统一审计列与软删除 |
| 迁移 | `alembic/versions/0001_space_units.py` | 8 张表、CHECK 约束、部分唯一索引，可升降级 |
| IAM 桩 | `app/services/iam.py` | 桩 / 真实 IAM 两种 provider，共用 `Principal` |
| 错误体 | `app/errors.py` | 统一 `{"error":{"code",...},"request_id"}` |
| 演示数据 | `app/seed.py` | 3F 覆盖 6 种房态，4F 验证楼层隔离；全部虚构 |
| 测试 | `tests/` | 68 条，真 PostgreSQL 16.9 跑绿 |
| 证据 | `evidence/` | `tests.txt`、`live-run.txt`、`schema.txt` |
| 接口文档 | `docs/api-occupancy-map.md` | 字段表、错误码、渲染接入建议 |

## 快速开始

```bash
python -m pip install -r requirements-dev.txt

# 连接串与 IAM 地址只从环境变量读取
export DATABASE_URL='postgresql+psycopg://user:pass@127.0.0.1:5432/space'
export SITE_TIMEZONE='Asia/Shanghai'

python -m alembic upgrade head
python -m app.seed --reset                 # 可选：写入演示楼层/空间/租约
python -m uvicorn app.main:app --port 8080
```

```bash
curl -s -H 'Authorization: Bearer emp-demo-token' \
  'http://127.0.0.1:8080/api/space/occupancy-map?floor=3F'
```

`emp-demo-token` / `member-demo-token` 等只存在于本单的 IAM 桩里，生产环境设了 `IAM_BASE_URL` 后桩自动失效。

## 测试

```bash
export TEST_DATABASE_URL='postgresql+psycopg://postgres@127.0.0.1:5432/occupancy_test'
python -m pytest
# 68 passed（evidence/tests.txt）
```

测试会 `DROP SCHEMA public CASCADE` 后执行 `alembic upgrade head`，请务必用独立测试库。

## 接口

`GET /api/space/occupancy-map?floor=3F[&site_id=<uuid>]`

| 头部 | 说明 |
| --- | --- |
| `Authorization: Bearer <token>` | 员工令牌；也接受 `X-IAM-Token` |
| `X-Request-Id` | 可选，日志串联用；缺失时服务端生成 |
| `If-None-Match` | 可选，命中则 `304`，body 为空 |

响应（节选，完整示例见 `docs/api-occupancy-map.md`）：

```json
{
  "org_id": "…", "site_id": "…",
  "floor": {"level": 3, "label": "3F", "name": "三层"},
  "as_of": "2026-12-06",
  "expiring_within_days": 30,
  "plan": {"id": "…", "version": 3, "width": 2400, "height": 1600, "unit": "mm"},
  "bounds": {"min_x": 120.0, "min_y": 200.0, "max_x": 1240.0, "max_y": 780.0},
  "summary": {"total": 10, "by_status": {"vacant": 3, "reserved": 1, "leased": 2,
              "expiring": 2, "maintenance": 1, "disabled": 1}},
  "legend": [{"status": "vacant", "label": "空置", "color": "#FFFFFF", "priority": 10}],
  "spaces": [
    {
      "code": "W-311", "kind": "workstation", "status": "expiring",
      "status_label": "30 天内到期", "status_reason": "lease_expiring_within_window",
      "geometry": {"x": 140, "y": 680, "width": 90, "height": 70,
                   "rotation": 0, "shape": "rect", "z_index": 10, "polygon": null},
      "tenant": {"id": "…", "short_name": "星海数科"},
      "lease": {"id": "…", "contract_no": "HT-DEMO-0311",
                "starts_on": "2026-02-09", "ends_on": "2026-12-20", "days_to_expiry": 14},
      "reservation": null
    }
  ]
}
```

### 状态口径

| 状态 | 含义 | 判定 |
| --- | --- | --- |
| `disabled` | 停用 | 空间 `lifecycle_status = disabled` |
| `maintenance` | 维修 | 空间 `lifecycle_status = maintenance` |
| `expiring` | 30 天内到期 | 有效租约且 `0 <= ends_on - 今天 <= 30` |
| `leased` | 已租 | 其余有效租约 |
| `reserved` | 预留 | 无有效租约，且有 `held` 且未过期的预留 |
| `vacant` | 空置 | 以上都不成立 |

优先级自上而下，一个空间只出一个状态；`status_reason` 给出命中的依据，排障不用猜。
「有效租约」= `status=active` 且 `starts_on <= 今天 <= ends_on` 且未软删除。已过期但状态还没改成
`expired` 的租约不算占用，空间回到 `vacant`，由夜间任务补账。

租户只出**简称**（员工可见），企业全称、合同金额留在会员/合同模块；会员连接口都进不来。

### 错误码

| HTTP | code | 场景 |
| --- | --- | --- |
| 400 | `invalid_floor` | `floor` 为空白 |
| 400 | `invalid_site_id` | `site_id` 不是合法 UUID |
| 400 | `site_id_required` | 身份可访问多个场馆但未传 `site_id` |
| 401 | `unauthorized` / `invalid_token` | 缺令牌 / 令牌无效或过期 |
| 403 | `forbidden_member_portal` | 会员、外包等非员工身份 |
| 403 | `forbidden_scope` | 是员工但缺 `space:occupancy:read` |
| 403 | `forbidden_site_scope` | 场馆不在该身份的数据范围内 |
| 404 | `floor_not_found` / `floor_plan_missing` | 楼层不存在 / 该楼层没有当前版本平面图 |
| 503 | `iam_unavailable` | IAM 超时或 5xx，可重试（带 `Retry-After: 2`） |

## 数据与配置来源

| 数据 / 配置 | 来源 | 获取方式 |
| --- | --- | --- |
| 空间、工位、坐标 | 空间管理（本服务同库表 `space_units`） | 同库读取，只取未软删 |
| 平面图画布与版本 | 平面图编辑器（`floor_plans`） | 同库读取 `is_current` 那一版 |
| 租约与到期日 | 签约/租约模块（`leases`） | 同库读取 active 且覆盖今天 |
| 预留占位 | 招商工作台（`reservations`） | 同库读取 held 且未过期 |
| 会员企业简称 | 会员数据中台（`tenants`） | 同库读取，只出 `short_name` |
| 身份/角色/数据范围 | S2-IAM（依赖工单） | 本单用桩；设 `IAM_BASE_URL` 切真接口 |
| 数据库连接 | 客户私有云 | 环境变量 `DATABASE_URL` |
| 时区与到期窗口 | 运维下发 | `SITE_TIMEZONE`、`OCCUPANCY_EXPIRING_DAYS` |

## 对接点（S2-IAM）

```http
GET {IAM_BASE_URL}/internal/v1/principals/me
Authorization: Bearer <token>

200 {
  "user_id": "...", "org_id": "...", "role": "employee",
  "site_ids": ["..."], "display_name": "...", "employee_no": "...",
  "scopes": ["space:occupancy:read"]
}
401 令牌无效/过期；5xx 视为 IAM 不可用（本服务转 503，不误判成未登录）
```

超时 `IAM_TIMEOUT_SECONDS`（默认 1.5s），HTTP 客户端显式 `trust_env=False`，避免本机回环被系统代理劫持。

## 设计取舍

- **状态不落库**：物理状态（正常/维修/停用）在空间表，占用状态由租约/预留的有效期推导，避免「空间表状态」和「租约」两份真相打架。
- **平面图版本**：只渲染当前版本平面图上的空间；旧版本坐标会错位，因此排除并在 `summary.stale_geometry` 里计数，让人看得见数据要修。
- **ETag 不含 `generated_at`**：否则每次请求都变，条件请求永远命中不了 304。ETag 只随房态数据变。
- **查询预算**：一次请求固定 6 条 SQL（楼层、平面图、空间、租约、预留、企业），40 个工位也不放大；`tests/test_query_budget.py` 用 SQLAlchemy 事件计数守住。
- **索引**：`(site_id, floor_id)` 覆盖楼层扫描；`leases(status, ends_on)` 与 `reservations(expires_at)` 覆盖有效占用筛选；`uq_leases_active_space`、`uq_reservations_held_space` 用部分唯一索引把「一个空间不能同时两条有效占用」压到数据库层。
- **越权不可绕过**：会员 403 发生在任何数据查询之前，响应里不带空间、平面图或企业名。

## 范围外（本单不做）

- 房态写接口（改状态、维修单、换租户）：属于空间管理与运维工单。
- 平面图编辑与坐标维护：由平面图编辑器负责，本服务只读。
- WebSocket/SSE 实时推送：一期用 ETag + 轮询；如需推送另立工单。
- 访问审计落库与导出报表：本期只有 `X-Request-Id` 与访问日志。
- 跨场馆汇总与驾驶舱视图：由管理驾驶舱调用多楼层接口聚合。

## 目录结构

```
app/
  api/            # 路由与鉴权依赖
  services/       # 房态聚合、楼层解析、IAM 桩、时钟
  config.py       # 环境变量
  db.py           # 引擎/会话
  errors.py       # 统一错误体
  models.py       # SQLAlchemy 2 模型
  main.py         # 应用装配、探针
  seed.py         # 演示数据
alembic/          # 迁移
docs/             # 接口文档
scripts/          # 证据采集（可复跑）
tests/            # pytest
evidence/         # 本轮真跑输出
```
