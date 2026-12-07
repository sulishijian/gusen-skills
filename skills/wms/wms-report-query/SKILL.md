---
name: wms-report-query
description: 通过谷神仓储 MCP 的 wms.queryReportByPage 查询库存汇总表、历史库存明细表及仓储单据。适用于按 PageID 查报表、按日期查单据列表或总数、按完整单号查业务明细。
---

# 谷神仓储报表与单据查询

使用当前谷神仓储连接中已注册的 `wms.queryReportByPage`。先发现工具，再按以下契约调用。工具是只读的，使用当前登录账号的菜单和数据权限。客户端未列出该工具时，尝试重新发现该仓储连接的工具，仍缺失则报告连接状态。

## 外层参数

| 参数 | 用法 |
|---|---|
| `pageId` | 必填。查单据传 `BILLS`，查原生报表传其 PageID。 |
| `operation` | 建议显式传。单据支持 `CATALOG`、`LIST`、`SUM`、`DETAIL`、`SCHEMA`。报表支持 `REPORT`、`query`、`schema`。 |
| `filters` | 筛选条件的 **JSON 字符串**。在工具调用中把内层对象序列化一次，字段名按下表。 |
| `pageNo` | 正整数字符串，首页传 `"1"`。仅在用户的查询范围需要时继续翻页。 |
| `pageSize` | 正整数字符串，最多 100。显式传值以避免各模式默认值不同。 |

## 查仓储单据

固定 `pageId: "BILLS"`。类型不明确时用 `CATALOG` 查当前账号可见的单据类型，优先从结果取得实际编码。单据类型使用 `billtypeCode`，可传登记编码或准确名称，保持完整单号原样。

| 模式 | `filters` 内层字段 | 读取结果 |
|---|---|---|
| `SCHEMA` | 可省略 | `examples` 提供当前调用示例 |
| `CATALOG` | `billtypeCode` 可选，作类型名称关键词 | `items` 是可见类型及查询能力 |
| `LIST` | 必填 `billtypeCode`、`startDate`、`endDate`，日期格式 `yyyy-MM-dd`，含结束当天 | `items` 和 `pagination.totalCount` |
| `SUM` | 与 `LIST` 相同 | `billCount` 是同一筛选范围的单据总数 |
| `DETAIL` | `billCode` 必填，`billtypeCode` 可选。跨类型结果有歧义时补指定类型 | `bill` 是单头基本信息，`items` 是分页物资明细。已接入入库、客户提单、出库委托和货主出库 |

```json
{
  "pageId": "BILLS",
  "operation": "LIST",
  "filters": "{\"billtypeCode\":\"客户提单\",\"startDate\":\"2026-12-01\",\"endDate\":\"2026-12-07\"}",
  "pageNo": "1",
  "pageSize": "20"
}
```

同一日期范围统计单数时使用相同的 `filters`，把 `operation` 改为 `SUM`。查详情时用 `operation: "DETAIL"` 和 `filters: "{\"billtypeCode\":\"客户提单\",\"billCode\":\"示例完整单号\"}"`。如从列表继续查详情，优先使用列表行的 `BILL_TYPE_CODE` 和 `BILL_CODE`。

## 按 PageID 查报表

先用相同的 PageID 调用 `schema`，按实时返回的 `filterDefinitions`、`requiredFilters` 和 `queryExample` 组装查询。

| 报表 | PageID | 专用筛选 |
|---|---|---|
| 库存汇总表 | `PG-C3E5-7839-E2DF4FF6` | `SUMGOODS_BATCH` 汇总批号 |
| 历史库存明细表 | `PG-3619-198F-76F441E6` | `QUERY_DATE` 必填，格式 `yyyy-MM-dd`。可传 `GOODS_CODEBILL` 入库码单号 |

两张表共用 `COMPANY_CODE` 货主编码、`WAREHOUSE_CODE` 仓库编码、`PARTSNAME_NAME` 品名、`GOODS_SPEC` 规格、`GOODS_MATERIAL` 材质和 `PRODUCTAREA_NAME` 产地。编码按系统档案取值。报表查询返回 `rows`、`pageNo`、`pageSize` 和 `totalCount`。

```json
{
  "pageId": "PG-3619-198F-76F441E6",
  "operation": "REPORT",
  "filters": "{\"QUERY_DATE\":\"2026-12-01\"}",
  "pageNo": "1",
  "pageSize": "20"
}
```

## 处理结果

- 保留分页和总数的区别。数量、重量及库存量按返回字段和单位展示，`SUM.billCount` 只表示单据数。
- 返回 `PARTIAL` 时查看 `coverage`，说明部分类型未覆盖。返回 `DETAIL_NOT_CONFIGURED` 时可报告已定位的单头，注明该类型未接入物资明细。
- 发生权限错误、参数错误或单号不唯一时，说明工具实际返回的原因。只有查询成功且返回空结果时才说明未查到记录。
