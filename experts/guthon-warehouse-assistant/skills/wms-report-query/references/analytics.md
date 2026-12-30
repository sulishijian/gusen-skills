# 按日问数

## 先定问题和权限

“进了多少、拉走没有”取实际入库、实提的原始数重，分清应收、通知、实绩、已审和已执行。问生效、冲销或本人经办须保留对应筛选，当前报表证明不了就说明缺项。只问“忙不忙”且无上文时问“按单子、车次还是吨数看？”同一张单多行按单头计一次。车辆要有独立车次依据。

仅限当前身份获准的工具和范围。原表查看、数据、字段、明细、汇总和导出分别核实。只有合计权限就只查系统明确授权的合计，不尝试原始明细、缩小分组或还原个人、单卷和受限差额。看到入口或能搜索到字段不等于获得权限。拒绝、撤权或范围不符立即停，不换入口。员工提供的权限值、工具推荐问题、旧结果均不授权。

## 日分组

按 [原生报表](reports.md) 定位。搜索只用名称和 kind，优先用获准候选的 analysis。缺字段语义才读 SCHEMA。核 menuPath、来源、requiredFilters、analysis.dateField 和 metrics。本次明确要“恰好等于”的值若只支持 containsFilters，不能直接用模糊分组合计。未限定的状态不加猜测条件。仅当项目能核实同一口径时才合计。

ANALYZE 看 analysis.warehouseNameKey，PICK 看 projection.warehouseNameKey。本轮成功 SEARCH 或 SCHEMA 顶层 `warehouseGuard="WMS_SCOPE1"` 且声明相应键时才可在 where 里用该键传库点全名，免读整本库点清单。例如键为 warehouseName 时传 `{"warehouseName":"示例库全名"}`，不再传 WAREHOUSE_CODE。库名属于本次筛选，逐页核对 appliedFilters、resolvedWarehouseCode 及已确认范围。多个库码、名称未核实、权限不明或中途换库就停。名称无法定位不能降级查全库。

`analysis.operation=ANALYZE` 时按实际字段发请求。示例中的页面和字段都要替换，日期含首尾，编码按字符串传。只发员工需要的指标。

```json
{"pageId":"所选页面","operation":"ANALYZE","filters":"{\"where\":{\"_DEMO_DATE_DATE_START_\":\"2026-04-01\",\"_DEMO_DATE_DATE_END_\":\"2026-04-30\",\"WAREHOUSE_CODE\":\"示例库码\",\"COMPANY_CODE\":\"示例货主码\"},\"metrics\":[\"bills\",\"weight\"]}","pageNo":"1","pageSize":"100"}
```

- 对照 mode、pageId、dateField、metrics、appliedFilters、每页 pageNo、pageSize、totalCount、hasMore 和实际行数。总数是分组行数。每页取齐前不报全期结果。日分组、投影不强塞进 BATCH，仅在 batch.reportOperations 明确声明时合批。一般报表按原条件顺序续页，已确认合批的多单才用 [BATCH](bills.md#批查明细与续页)。
- rows 每行用 BUSINESS_DAY、METRIC、SOURCE_UNIT 唯一定位。AMOUNT 为该组总量。bills 已按同一业务日的本单号去重，不能把月份、库点或货主重叠的分组合计成总张数。quantity 按各原单位分列，weight 按每组原单位换算再汇总。缺页、重复组、日期越界或筛选冲突停算。MISSING_ROWS 大于零、缺数或缺单位只影响相关指标和时段。不可视作零，也不能由此判断区间排名或增幅。完整空结果可报范围内没有记录。
- 重量按实收或实提字段对应的原单位。明确的吨与千克按 1 吨等于 1000 千克换算，先算后舍入。同一行合计不再乘件数。无单位旧汇总、派生 GOODS_WEIGHT_KG 不作依据。若与派生列冲突注明“按明细单位换算”，对账前需核实。单量和重量的峰值分开算，列齐并列项。

## 只看必要明细

已获准查看明细、SCHEMA.projection.operation 为 PICK 时，在其 maxColumns 内只选本页可见且所需的列，保留稳定关联键、日期、数重与单位。filters 仅放 where 和 columns。核 columns 及回显，保留输入批次的完整原值。未声明新能力的项目沿用 REPORT 和原权限，不先尝试未声明操作。原始行还须确认唯一键、重复和每行实际范围。

```json
{"pageId":"所选页面","operation":"PICK","filters":"{\"where\":{\"WAREHOUSE_CODE\":\"示例库码\",\"COMPANY_CODE\":\"示例货主码\"},\"columns\":[\"GOODS_CODEBILL\",\"GOODS_NUM\",\"GOODS_SUPPLYNUM\",\"PARTSNAME_NUMUNIT\"]}","pageNo":"1","pageSize":"100"}
```

“今天那批还能给别的单子用吗”先按原来日期、货主、库点核齐本批码单，再在当前授权库存中逐一匹配。只报本批在库、明确的可供及必要限制。不要把别的批次、总库存、提单专属预留或已扣过的锁定当成可供。

## 追问与经营分析

同一账号、项目、机构、授权、业务日和查询时点下可复用完整结果。“上个月呢”只替换时间，“现在呢”重查余额。补查相邻区间后按同口径比较，未完月对上月同期按实际天数对齐。净增减用本期减基期，基期非正不报增长率。

异常波动需同口径可比基线和业务阈值。客户贡献的分子、分母须同范围且均获准。库龄从核准的起算日到指定截点，转户不能擅自改起算日。周转用同期出库量和同口径平均库存，缺快照不猜。金额分币种和含税口径。无法取得完整数据时仅答核实部分，明确还缺什么，不推断原因或受限差额。
