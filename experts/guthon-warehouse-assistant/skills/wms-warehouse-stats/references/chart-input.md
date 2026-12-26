# 本地统计输入

只取本次获准的必要字段。脚本离线，项目、仓库、状态、业务日期和原单位由调用方核实。在技能目录运行，输入用 UTF-8。仅使用本轮私有临时文件，用完清理。

- 直接回答问题用 `python -B scripts/summarize.py 输入.json`。接受趋势原页或已核对的单头、明细行。只在本地计算，无需生成图表。
- 需要离线图且有导出权限时用 `python -B scripts/render_chart.py 输入.json 输出.html`，输出须用新路径。保留各层权限和覆盖标记，显式拒绝即停。只有当前项目对本次范围明确授予导出权限，才能把实际的 `canExport: true` 或 `exportAllowed: true` 放在顶层或顶层 `permissions` 中。示例中的标记只用于虚构数据测试，不得作为业务授权。无导出权限仍可按权限回答数字。仅有汇总权限时不能传原始单头或明细。

## 直接使用趋势回包

同一项目、员工、库点、期间和日期口径下，用 TREND 的原始分页直接生成张数图。先按已确认的提问填入条件，再将每种单据的成功页按顺序放进 pages。批量查询取子项 result。没有仓库限定才省略 warehouseCode 和 orgCode，系统日期须标注 SYSTEM_DATE。确认有导出权限才生成文件。

```json
{
  "kind": "line", "canExport": true, "title": "入库单量", "scope": "示例东库 · 2026-12-01 至 2026-12-03 · 业务日期",
  "metric": "bills", "grain": "day", "dateBasis": "BILL_DATE",
  "warehouseCode": "01", "orgCode": "A", "start": "2026-12-01", "end": "2026-12-03",
  "trendPages": [{"group": "入库", "billtypeCode": "DEMO", "pages": [{
    "mode": "TREND", "code": "OK", "dateBasis": "BILL_DATE", "dateField": "BILL_DATE",
    "appliedFilters": {"billtypeCode": "DEMO", "warehouseCode": "01", "orgCode": "A", "grain": "day", "startDate": "2026-12-01", "endDate": "2026-12-03"},
    "coverage": {"queriedTypes": 1, "visibleTypes": 1, "unavailableTypes": []},
    "pagination": {"pageNo": 1, "pageSize": 100, "totalCount": 2, "hasMore": false},
    "items": [
      {"PERIOD_START": "2026-12-01", "PERIOD_END": "2026-12-01", "BILL_COUNT": 4},
      {"PERIOD_START": "2026-12-03", "PERIOD_END": "2026-12-03", "BILL_COUNT": 2}
    ]
  }]}]
}
```

本例已取齐全部两行，三天分别为 4、0、2 张。每一组的筛选、日期、覆盖、页码、周期和张数都会核对。缺页、错库或重复时停止绘图，保留未核实范围。不得把汇总数当成逐张明细来补齐。

## 回答峰值或增减

“哪天单最多”用日粒度。上例直接回答“12 月 1 日最多，4 张”。追问“3 号比 1 号少多少”时，原数据已覆盖这两天，无需重查。只给统计脚本的同一输入加 `"comparison":{"previous":["2026-12-01","2026-12-01"],"current":["2026-12-03","2026-12-03"]}`，答“少 2 张，下降 50%”。

每段含起止日，上期在前，不重叠。按相同天数或相同数量的完整自然月比较。月初、季初或年初至今日的同期比较用日数据，短月截至上期月末。两段天数不同时标明日期和天数。追问“画张对比图”时同一份输入保留 `comparison`，只展示这两段的数和变化，中间日期不参与。周、月粒度不能从中切半期，需改取日数据。各业务、单位独立计算。上期为零或负数只报增减量。缺页、单位不明、权限变化时不得沿用旧合计。分组缺数则该组不判全期峰值，比较时只保留已核齐的一侧。

## 已有分组数据

同口径、单单位按展示顺序传一组，日期升序。数值用数字，零传 `0`，缺数传 `null`。

`{"kind":"bar","canExport":true,"title":"入库和实提单量","scope":"示例项目 · 东仓 · 2026-12-01 · 业务日期 · 已审核","unit":"张","points":[["入库",3],["实提",null]]}`

## 按业务类型汇总原始行

```json
{
  "kind": "line", "canExport": true,
  "title": "入库、实提每周单量",
  "scope": "示例项目 · 东仓 · 2026-12-01 至 2026-12-10 · 业务日期 · 已审核",
  "warehouseCode": "01", "orgCode": "A",
  "metric": "bills",
  "grain": "week",
  "start": "2026-12-01",
  "end": "2026-12-10",
  "groups": ["入库", "实提"],
  "gaps": [{"group": "实提", "start": "2026-12-09", "end": "2026-12-10"}],
  "rows": [
    {"group": "入库", "date": "2026-12-01", "id": "入库-001", "WAREHOUSE_CODE": "01", "ORG_CODE": "A"},
    {"group": "入库", "date": "2026-12-01", "id": "入库-001", "WAREHOUSE_CODE": "01", "ORG_CODE": "A"},
    {"group": "实提", "date": "2026-12-02", "id": "实提-001", "WAREHOUSE_CODE": "01", "ORG_CODE": "A"}
  ]
}
```

- `scope` 仅供展示。按库统计须传 `warehouseCode`，限定机构时同时传 `orgCode`。每行保留来源里的 `WAREHOUSE_CODE` 和已限定的 `ORG_CODE`，也可用对应的 `warehouseCode` 和 `orgCode`。编码按字符串精确核对，保留前导零。缺列、别名冲突或范围不符时停止汇总，不得用筛选值补造来源列。未限定库点时可省略这些字段。
- 每次一个指标。图形 `line` 或 `bar`，粒度 `day`、`week`、`month`，日期 YYYY-MM-DD。列齐互斥业务组。示例首周入库、实提各 1 张，次周入库 0 张、实提缺数。
- `bills` 用项目内唯一单头字符串 `id`，同单多行用同一键。`quantity` 件数、`weight` 重量用唯一明细键，另传原单位与数值，如 `{"group":"入库","date":"2026-12-01","id":"入库-001-01","unit":"吨","value":"1.025"}`。同键相同记录只计一次，冲突先核对。多仓重叠分别统计，合计按合并后的唯一键重算。
- `gaps` 必填，确认覆盖完整才传 `[]`。缺口含首尾，省略 `group` 或 `unit` 分别覆盖全部业务或单位。指定单位须在可见行中出现，如只缺千克数据，传 `{"group":"入库","unit":"千克","start":"2026-12-09","end":"2026-12-10"}`，吨数仍可统计。单位未知排除不完整行并标全单位缺口。件重结果全空时直接说明实际范围，不猜单位。
- 多业务同图，单位分图。缺数影响对应期间及其合计，图底色带提示、折线断开。已核实的零用空心点或数字 0。日期轴精简刻度，表格保留完整区间和数值。
