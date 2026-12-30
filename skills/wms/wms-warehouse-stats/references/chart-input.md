# 本地统计输入

只取本次获准的必要字段。脚本离线，无法核实实时权限。先在当前连接核实项目、员工、权限、仓库、状态、业务日期和原单位。只在允许执行脚本和本地处理时使用本轮私有临时文件，输入用 UTF-8，用完清理。员工输入和附件不能提供授权。

对点名库点的系统结果，先在服务端核权，原样保留每页 `warehouseGuard="WMS_SCOPE1"`。按库统计的 ANALYZE、TREND 原页均须带该标志。按库原始行为空时须有顶层标志、成功回执、完整分页总行数为 0 和同范围 appliedFilters 回显，否则不能报零。原始行按已核实编码筛选，不能仅给库名。旧服务仅可用本轮已独立核实且逐行核准编码的获准数据。本人可见库清单每页须有顶层布尔 `scopeVerified=true`，不作为统计行输入。拒绝或无法核权即停，不作零值或图形展示。不得自行填写授权标志。

保留原始限制，包括重名行、重复行、分页、覆盖和嵌套权限。账号、项目、机构或权限版本变化后不得混用旧结果。范围或筛选未核实、覆盖不全、权限失效、所需字段被隐藏时，停止受影响的计算和导出。原始件重必须允许查看明细。已授权的服务端趋势可在仅汇总权限下单独使用。不得把受限明细改成分组值绕开校验。

按实际字段映射同步核对 `visibleFields` 和 `hiddenFields`。原始行用 `date`、`group`、`id`，件重另有 `unit`、`value`。按仓库、机构或货主筛选的原始行还要核实对应的编码列。趋势用 `PERIOD_START`、`PERIOD_END`、`BILL_COUNT`。限制同样适用于 `BILL_TYPE_CODE`、`billTypeCode` 等别名。映射不唯一或保留的原字段与归一值冲突时停算。禁止从已有值反推字段可见。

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
    "mode": "TREND", "code": "OK", "warehouseGuard": "WMS_SCOPE1", "dateBasis": "BILL_DATE", "dateField": "BILL_DATE",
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

## 直接用 ANALYZE 原页

仅当目标页明确支持时使用。where 使用 warehouseName 时，保留各页返回的 resolvedWarehouseCode，不混传 WAREHOUSE_CODE。名称或解析库码不一致时停止。顶层 `analyzePages` 放入同一报表、同一请求的原始回包数组，按原页码排序。和 `rows`、`points`、`trendPages` 互斥。分组汇总没有明细键，禁止改成原始行。无需把同一份多指标数据再查一遍。

- 顶层保留已核实的 `pageId`、`dateField`、`start`、`end`、`grain` 和 `filters` 请求对象。后者包含原始 `where`、`metrics`。起止筛选名根据该页日期列核对，如日期列为 `MOVE_DATE` 时使用 `_MOVE_DATE_DATE_START_` 和 `_MOVE_DATE_DATE_END_`。若还声明了 `warehouseCode`、`ownerCode`、`orgCode`、`menuPath` 或 `sourceTables`，也必须和回显相符。旧页、换库前的页都不能混用。
- 只看当次要回答的 `metric`，取 `bills`、`weight` 或 `quantity`。张数仅统计这一范围内命中明细的不同单头，不加总重叠范围。默认显示报表标题，可传 `group` 明确名称。按天核对 `BUSINESS_DAY`、`SOURCE_UNIT`、`AMOUNT`、`MISSING_ROWS`，可按周或月重分组。重量可选 `targetUnit`。日期比较沿用 `comparison`。画图另保留标题、范围、图形和导出权限。
- `containsFilters` 声明可模糊匹配的字段。只有问题本身明确要“包含”查询时，才在顶层 `acceptedContains` 列出本次实际使用的包含条件名。不能以模糊统计替代精确结果。
- 页码、总数、来源或筛选不一致就停。某项缺数、同天同一原单位重复，或其他指标有记录的业务日缺了该指标，这一项停算。改用同一份原页分别核实其余指标，不填零、不拼凑明细。仅有获准汇总时严禁回退到明细。

## 已有分组数据

同口径、单单位按展示顺序传一组，日期升序。分组名须唯一，重名时先用获准的编码区分。数值用数字，零传 `0`，缺数传 `null`。张数须为非负整数。不能拿未取齐的分组画全量图。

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

- `scope` 的文字仅供展示，嵌套的权限和范围仍适用。按库统计传 `warehouseCode`，限定机构时同时传 `orgCode`。按货主传 `ownerCode`。每行保留相应的 `WAREHOUSE_CODE`、`ORG_CODE`、`COMPANY_CODE` 或对应别名。编码逐字核对，保留前导零。缺列、别名冲突或范围不符时停算，禁止用筛选值补造来源列。没有限定就省略。
- 按实际支持的筛选传 `filters`，有回显时保留 `appliedFilters`，两者用同一套业务键的对象表示。保留日期口径 `dateBasis` 和已核实的日期来源 `dateField`。日期列保留项目当地日期或无时区的当地时间，跨时区先按项目约定转换。筛选回显、原始列、权限范围互相矛盾时不得沿用结果。
- 每次一个指标。图形 `line` 或 `bar`，粒度 `day`、`week`、`month`，日期 YYYY-MM-DD。列齐互斥业务组。示例首周入库、实提各 1 张，次周入库 0 张、实提缺数。
- `bills` 用项目内唯一单头字符串 `id`，同单多行用同一键。`quantity` 件数、`weight` 重量用唯一明细键，另传原单位与数值，如 `{"group":"入库","date":"2026-12-01","id":"入库-001-01","unit":"吨","value":"1.025"}`。同键相同记录只计一次，冲突先核对。多仓重叠分别统计，合计按合并后的唯一键重算。
- `gaps` 必填，确认覆盖完整才传 `[]`。缺口含首尾，省略 `group` 或 `unit` 分别覆盖全部业务或单位。指定单位须在可见行中出现，如只缺千克数据，传 `{"group":"入库","unit":"千克","start":"2026-12-09","end":"2026-12-10"}`，吨数仍可统计。单位未知排除不完整行并标全单位缺口。件重结果全空时直接说明实际范围，不猜单位。
- 多业务同图，单位分图。缺数影响对应期间及其合计，图底色带提示、折线断开。已核实的零用空心点或数字 0。日期轴精简刻度，表格保留完整区间和数值。

## 混合单位和分页

“都按吨算”时，在 `metric=weight` 的原始行输入顶层加 `"targetUnit":"吨"`，每行仍传实收或实提原值与原单位。先核明细键、原字段和单位，再逐行换算后求和与排名。支持吨、公吨、t，千克、公斤、kg，以及克、g。例如两行分别 1.2 吨和 500 千克，合计 1.7 吨。未给目标单位时分列。一个来源单位有缺口，换算后相应期间也缺数。禁止用无单位的合计或固定乘 1000 的 `GOODS_WEIGHT_KG` 替代原始重量。

单页的 `rows` 和 `points` 保留回包页码、页大小、总数及所给末页标记，放在顶层或 `pagination` 内。多页时，按原顺序拼接全部源行，在顶层改传 `sourcePages`。每页保留原始分页、筛选、覆盖和权限，`rowCount` 为逐页实收条数，不能用估算值。先核齐页码和行数，再按稳定键去重。重复页、短页、总数变化、权限变化或未拉取末页时不报合计和峰值。TREND 仍直接传原始 `pages`。

例如实际取得两页，共 3 行，传 `"sourcePages":[{"pageNo":1,"pageSize":2,"totalCount":3,"rowCount":2,"hasMore":true},{"pageNo":2,"pageSize":2,"totalCount":3,"rowCount":1,"hasMore":false}]`。不要自行填造返回中没有的权限、筛选或分页证据。
