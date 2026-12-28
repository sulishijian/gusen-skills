---
name: tms-smart-query
description: 按实际装卸日、登记日、品名或委派余量查物流张数、数量和重量，做日月趋势、周汇总、客户或线路排行、两期增减。适用于汇总问数及连续追问，单号追踪另用物流追单。
---

# 物流智能问数

在选定项目调用只读工具 `tms.smartQuery`。每个新请求先发 `{"mode":"SCHEMA"}`，用 `today` 换算相对日期，按当前单据的 `metrics`、`dateBasisByMetric[metric]`、`groupsByMetric[metric]` 和 `filters` 选参数。换账号、机构或项目时清空原有条件和结果。只用已授权范围，条件不支持时说明缺口，不丢条件扩查。

## 把问法换成口径

先从上下文确定单据、日期和要算的量。员工说“上周运了多少”且未说明口径时，问“想看装运单张数、实际装车重量，还是派车计划重量？”追问“那按线路呢”只改分组，保留日期、指标和筛选。追问“上月呢”沿用口径并重算日期。若原条件与新口径冲突，指出冲突再问。

| 员工要查 | 取数范围 |
|---|---|
| 订单 `ORDER` | 按订单日期，单头货物数量或重量用 `GOODS_NUM`、`GOODS_WEIGHT`。 |
| 待委派余量 `ORDER` | 用 `PENDING_NUM` 和 `PENDING_WEIGHT` 分别查当前生效订单未完成物资行的剩余数量、重量。按下单日期选单，分品名用 `PRODUCT`。只问有余量的张数用 `BILL_COUNT` 加 `PENDING_ASSIGN`。主表 `WAIT_WAYBILL` 仅代表待处理。`GOODS_WEIGHT` 加 `PENDING_ASSIGN` 仍是入选订单的整单重量，不能当作剩余重量。 |
| 运单 `WAYBILL` | 按运单日期，货物数量和重量汇总可见承运明细。承运单位排行用 `CARRIER`，委托单位用 `PARTY`。 |
| 派车单 `DISPATCH` | 按派车时间，车辆明细的计划、装车和卸车重量分别用 `PLAN_WEIGHT`、`LOAD_WEIGHT`、`UNLOAD_WEIGHT`。按车牌算重量只合计匹配行。 |
| 登记口径 `SHIPMENT` | 按装运登记日，卸量和净差限已登记卸车的单。数量净差 `NUM_DIFF`、重量净差 `WEIGHT_DIFF` 逐单算卸减装，正负能抵消。实际卸车日不能用登记日代替。 |
| 实际作业 `SHIPMENT` | 装车用 `ACTUAL_LOAD_NUM` 或 `ACTUAL_LOAD_WEIGHT`，卸车用 `ACTUAL_UNLOAD_NUM` 或 `ACTUAL_UNLOAD_WEIGHT`。按对应作业时间统计有时间的可见明细，卸车另限已登记。分品名用 `PRODUCT`。 |

所有参数用字符串。默认 `BILL_COUNT` 按张计，同一单的车辆行、车牌数和车次需分清。默认含所有可见状态，查生效单用 `EFFECTIVE`，已审用 `APPROVED`。每次至多一个 `filter`，例如 `OPEN_UNLOAD` 合并待处理和处理中。按单位全名筛选用 `partyName`，与 `PARTY` 一样，订单和运单按委托单位，派车和装运按承运单位。仅目录允许时传完整 `vehicleCode`。

## 趋势、排行和比较

- **“上周每天有多少张派车单？”** 用 `ANALYZE` 加 `groupBy=DAY`，不传 `topN`。逐月用 `MONTH`。逐周可按周一至周日分别查总量，注明首尾不足整周的日期。每段含首尾最多 93 天，长区间拆成连续不重叠的窗口。
- **“看上周登记的装运单，按装车重量列前三条线路。”** 按装运登记日查，以下日期为示例。

```json
{"mode":"ANALYZE","billType":"SHIPMENT","metric":"LOAD_WEIGHT","groupBy":"ROUTE","topN":"3","startDate":"2026-11-02","endDate":"2026-11-08"}
```

- “上周实际装了多重？”换成 `ACTUAL_LOAD_WEIGHT`，总量用 `TOTAL`，分日用 `DAY`。作业日涉及的单据张数看该次汇总的 `total.BILL_COUNT`，不可把每天张数相加。同一装运单的不同明细可能跨日。拆成多个 93 天以内的时段时，去重张数只能分时段报告，不跨时段累加 `total.BILL_COUNT`。按登记日的 LIST 不能用来核实实际作业日的完整清单。
- 排行看 `items` 的 `GROUP_LABEL` 和 `VALUE_TEXT`。同名异码按 `GROUP_CODE` 区分。`STATUS` 只指卸车状态。排行默认前十，`topN` 可取 1 至 100。`hasMore=true` 表示未列全，查并列名次可扩大范围。总量取 `total`，不能把各期前几名拼成全期排行。
- **“比再前一周多了多少？”** 若指上述全线路总量，改用 `COMPARE`，保留本期和指标，加 `baseStartDate`、`baseEndDate`，移除分组和名次。分别读 `total`、`baseline`、`changeText`，差额为本期减对比期。按线路逐一比较要查齐两期分组再匹配。基数为零不算增幅。

## 怎样回答

按 `basisNote` 解释本次范围，先报结论、日期和 `dateBasis`，再列分组或两期数值。仅采用 `code=OK` 的结果，按 `grain` 和 `unit` 解释 `VALUE_TEXT`，保留精度。“系统记录单位”不能擅改为吨，遇到 `MIXED_UNITS` 先核实单位。若 `MISSING_COUNT` 大于零，说明已填和缺数各几行，只报已填合计。空值不补零，缺少 `changeText` 不推算增减。不同组可能含同一张单，去重张数读 `total.BILL_COUNT`。

## 同名和单位冲突

- `AMBIGUOUS_PARTY` 表示同名单位无法唯一对应。保留单位全名和其他条件，用 `groupBy=PARTY` 核对各组。两期分别查，按同一单位编码对齐。不把多个同名客户合成一个客户，不能确认身份时停止归因。
- `MIXED_UNITS` 表示不能直接给出总量。按原日期和筛选分别查单期 `ANALYZE`、`groupBy=TOTAL`。仅当 `unitBreakdown.code=OK` 时，可将 `unitBreakdown.items` 作为补充的可见明细分列结果。按 `UNIT_NAME` 给各单位已填合计，未标注单位仅列行数。不能用明细合计冒充原单头总量，不能跨单位相加或算增幅。
- 显示“系统记录单位”时只能描述记录原值。问总吨数、增幅、跨期变化等需要物理量可比的结论时，先核实各组和各期单位一致。权限内无法证明时说明缺口。
