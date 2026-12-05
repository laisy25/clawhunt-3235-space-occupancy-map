# 房态查询接口 · API 文档（S2-SPACE-010）

- 版本：v1（2026-12-06）
- 基础路径：`/api/space`
- 认证：员工令牌（S2-IAM）
- 数据范围：`org_id` + 令牌绑定的 `site_ids`
- 响应：`application/json; charset=utf-8`

## 1. 请求

```http
GET /api/space/occupancy-map?floor=3F HTTP/1.1
Host: space.internal.example
Authorization: Bearer <employee-token>
Accept-Language: zh-CN
If-None-Match: "3b1f…"        # 可选
X-Request-Id: trace-0001        # 可选
```

| 参数 | 位置 | 必填 | 说明 |
| --- | --- | --- | --- |
| `floor` | query | 是 | 楼层。接受 `3`、`3F`、`03F`、`3层`、`B1`；非数字楼层（如 `M` 夹层）按标签精确匹配 |
| `site_id` | query | 否 | 场馆 UUID。身份只绑一个场馆时可省略；绑多个场馆时必须显式传 |
| `Authorization` | header | 是 | `Bearer <token>`；兼容 `X-IAM-Token: <token>` |
| `If-None-Match` | header | 否 | 上一次的 `ETag`；命中返回 `304` |
| `X-Request-Id` | header | 否 | 1–64 位 `[A-Za-z0-9._-]`，会回显到响应与错误体 |

## 2. 权限

| 身份 | 结果 |
| --- | --- |
| 员工（`employee` / `space_manager` / `org_admin`，且有 `space:occupancy:read`） | `200` |
| 员工但缺 scope | `403 forbidden_scope` |
| 会员（`member`） | `403 forbidden_member_portal`，响应不返回任何房态数据 |
| 外包 / 服务账号（非员工角色） | `403 forbidden_member_portal` |
| 员工但请求了数据范围外的 `site_id` | `403 forbidden_site_scope` |
| 缺令牌 / 令牌无效 | `401 unauthorized` / `401 invalid_token` |
| IAM 超时或 5xx | `503 iam_unavailable`（带 `Retry-After: 2`） |

会员 403 发生在任何数据查询之前，不会因为传了 `site_id` 而绕开。

## 3. 响应结构

### 3.1 顶层

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `org_id` / `site_id` | string(UUID) | 本次查询的组织与场馆 |
| `floor` | object | `{level:int, label:str, name:str\|null}` |
| `as_of` | string(date) | 状态计算基准日（场馆时区自然日） |
| `generated_at` | string(datetime) | 服务端生成时间（带时区）；不参与 ETag |
| `timezone` | string | 场馆时区，默认 `Asia/Shanghai` |
| `expiring_within_days` | int | 到期窗口，默认 30 |
| `plan` | object | 当前版本平面图，见 3.2 |
| `bounds` | object\|null | 全部空间轮廓的包围盒 `{min_x,min_y,max_x,max_y}`，单位与 `plan.unit` 一致 |
| `summary` | object | `total`、`by_status`（六种状态均出现，含 0）、`kind{unit,workstation}`、`expiring`、`stale_geometry` |
| `legend` | array | 按优先级升序的图例：`status`、`label`、`color`、`priority`、`description` |
| `spaces` | array | 空间/工位列表，按编码自然排序（`W-2` 在 `W-10` 前） |

### 3.2 `plan`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` / `floor_id` | string(UUID) | 平面图与楼层 |
| `version` | int | 平面图版本号 |
| `width` / `height` | int | 画布尺寸，单位见 `unit` |
| `unit` | string | 坐标单位，默认 `mm` |
| `background_url` | string\|null | 底图地址（可选） |
| `checksum` | string\|null | 底图/坐标版本校验值 |

### 3.3 `spaces[]`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | string(UUID) | 空间 ID |
| `code` | string | 空间编码（楼层内唯一） |
| `name` | string\|null | 展示名 |
| `kind` | string | `unit`（空间单元）/ `workstation`（工位） |
| `status` | string | 六种状态之一，见第 4 节 |
| `status_label` | string | 中文状态名 |
| `status_reason` | string | 命中依据：`lifecycle_disabled`、`lifecycle_maintenance`、`lease_expiring_within_window`、`lease_active`、`reservation_held`、`no_active_lease` |
| `floor` | string | 楼层标签 |
| `capacity` | int\|null | 工位/空间容纳人数 |
| `attributes` | object | 业务属性（如 `desk_type`、`has_window`），结构随空间类型 |
| `geometry` | object | 见 3.4 |
| `tenant` | object\|null | `{id, short_name}`，仅有效租约且有企业简称时返回 |
| `lease` | object\|null | `{id, contract_no, starts_on, ends_on, days_to_expiry}`；维修/停用空间若有有效租约也会返回，便于通知企业 |
| `reservation` | object\|null | 仅 `status=reserved` 时返回 `{id, prospect_name, expires_at, expires_in_hours}` |
| `updated_at` | string(datetime) | 空间记录最后更新时间 |

### 3.4 `geometry`

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `shape` | string | `rect` / `polygon` |
| `x` / `y` | int | 矩形左上角坐标（`polygon` 时为外接矩形左上角，仅作定位） |
| `width` / `height` | int | 矩形宽高 |
| `rotation` | int | 旋转角度（0–359，顺时针，绕矩形中心） |
| `z_index` | int | 叠放顺序，值大在上（工位默认 10，空间单元 0） |
| `polygon` | array\|null | 多段形的顶点 `[[x,y], …]`，`rect` 时为 `null` |

## 4. 状态枚举

| status | label | 判定（优先级从高到低） |
| --- | --- | --- |
| `disabled` | 停用 | 空间 `lifecycle_status = disabled` |
| `maintenance` | 维修 | 空间 `lifecycle_status = maintenance` |
| `expiring` | 30 天内到期 | 有效租约且 `0 <= ends_on - as_of <= 30` |
| `leased` | 已租 | 其余有效租约 |
| `reserved` | 预留 | 无有效租约，且存在 `held` 且 `expires_at > 现在` 的预留 |
| `vacant` | 空置 | 以上都不成立 |

优先级高的状态覆盖低的：维修中的已租工位显示 `maintenance`，但仍带 `tenant`/`lease`。
已过期（`ends_on < as_of`）但库里仍是 `active` 的租约不参与判定，空间回落到下一优先级。

## 5. 示例（来自本机真跑，节选）

```json
{
  "org_id": "0f0e0d0c-0b0a-4a4a-8a8a-000000000001",
  "site_id": "0f0e0d0c-0b0a-4a4a-8a8a-000000000002",
  "floor": {"level": 3, "label": "3F", "name": "三层"},
  "as_of": "2026-12-06",
  "timezone": "Asia/Shanghai",
  "expiring_within_days": 30,
  "plan": {
    "id": "ab0bde2a-2748-4d3c-861a-ef26d3959db3",
    "floor_id": "d54454cc-8314-4a25-9413-3234f27f5f3a",
    "version": 3, "width": 2400, "height": 1600, "unit": "mm",
    "background_url": "/static/plans/demo-3f-v3.svg", "checksum": "demo-3f-v3"
  },
  "bounds": {"min_x": 120.0, "min_y": 200.0, "max_x": 1240.0, "max_y": 780.0},
  "summary": {
    "total": 10,
    "by_status": {"vacant": 3, "reserved": 1, "leased": 2,
                  "expiring": 2, "maintenance": 1, "disabled": 1},
    "kind": {"unit": 2, "workstation": 8},
    "expiring": 2,
    "stale_geometry": 0
  },
  "legend": [
    {"status": "vacant", "label": "空置", "color": "#FFFFFF", "priority": 10},
    {"status": "reserved", "label": "预留", "color": "#FFF3CD", "priority": 20},
    {"status": "leased", "label": "已租", "color": "#D1E7DD", "priority": 30},
    {"status": "expiring", "label": "30 天内到期", "color": "#FFE0B2", "priority": 40},
    {"status": "maintenance", "label": "维修", "color": "#F8D7DA", "priority": 50},
    {"status": "disabled", "label": "停用", "color": "#E2E3E5", "priority": 60}
  ],
  "spaces": [
    {
      "id": "871985a2-b490-4cb6-a58c-773be980b395",
      "code": "W-311",
      "name": "W-311 工位",
      "kind": "workstation",
      "status": "expiring",
      "status_label": "30 天内到期",
      "status_reason": "lease_expiring_within_window",
      "floor": "3F",
      "capacity": 1,
      "attributes": {},
      "geometry": {"shape": "rect", "x": 140, "y": 680, "width": 90,
                   "height": 70, "rotation": 0, "z_index": 10, "polygon": null},
      "tenant": {"id": "…", "short_name": "星海数科"},
      "lease": {"id": "…", "contract_no": "HT-DEMO-0311",
                "starts_on": "2026-02-09", "ends_on": "2026-12-20",
                "days_to_expiry": 14},
      "reservation": null,
      "updated_at": "2026-12-06T06:03:41.123456+08:00"
    }
  ]
}
```

## 6. 缓存与条件请求

- 响应头：`ETag`、`Cache-Control: private, max-age=10`、`X-Request-Id`。
- ETag 只由房态数据决定（不含 `generated_at`）；数据不变时同一楼层稳定，`If-None-Match` 命中返回 `304` 且 body 为空。
- 数据变了（新签/退租/状态变更）ETag 立即变，前端不会看到旧房态。
- 建议前端轮询间隔 ≥ 10s，命中 `304` 时沿用本地快照。

## 7. 渲染接入建议

1. 画布尺寸取 `plan.width × plan.height`，坐标系原点左上、y 轴向下，单位 `plan.unit`。
2. `rect` 按 `x,y,width,height` 画矩形，`rotation` 绕中心旋转；`polygon` 直接按顶点画路径，忽略 `x/y`。
3. 图例颜色取 `legend`，颜色只是默认值，可按主题覆盖。
4. 已租/到期工位在图形上叠加 `tenant.short_name` 与 `lease.ends_on`；`expiring` 建议加到期角标。
5. `z_index` 升序绘制，工位压在地块/空间单元之上。
6. `summary.stale_geometry > 0` 表示该楼层有空间仍指向旧版平面图，坐标不会返回，需平面图编辑器重新发布版本。

## 8. 变更记录

| 版本 | 日期 | 变更 |
| --- | --- | --- |
| v1 | 2026-12-06 | 首版：按楼层房态、六种状态、平面图坐标、员工鉴权、ETag |
