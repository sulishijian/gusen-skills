---
name: wms-report-query
description: 通过谷神仓储 MCP 的 wms.queryReportByPage 按员工说的报表或单据名称查找当前账号可查询的入口。适用于模糊名称匹配、按 PageID 查报表、按日期查单据列表或总数、按完整单号查业务明细。
---

# 谷神仓储报表与单据查询

使用当前谷神仓储连接中的 `wms.queryReportByPage`。工具是只读的，按当前登录账号的菜单和数据权限查询。

## 查询前检查谷神 MCP

先用当前客户端可用的工具发现或连接状态入口，检查谷神仓储 MCP（通常名为 `guthon-develop`）和 `wms.queryReportByPage`。根据实际状态处理：

- **确认没有安装或配置谷神仓储 MCP**。先提示「当前客户端未安装或配置谷神仓储 MCP，请先添加连接」，本轮暂停查询。已配置但关闭时，提示启用连接。
- **确认未登录或登录已过期**。如果客户端显示需要授权，或调用返回明确的未登录、401、令牌过期，先提示「请先登录谷神仓储 MCP，登录后我再继续查询」。用户登录后重新发现工具并继续原查询。
- **已连接但工具未列出**。重新发现一次仓储工具。仍缺少时，提示「谷神 MCP 已连接，但当前连接没有仓储报表查询工具」，请核对连接目标或工具是否启用。
- **暂时无法确认连接状态**。说明实际观察到的错误。工具未列出、网络超时和报表权限不足分别处理，只有取得相应证据时才判断未安装或未登录。

发现工具且连接可用后，直接按下文调用。登录通过客户端提供的流程完成。

## 员工只知道名称时

先确定员工要看哪类数据，再从原话中分出名称、日期、仓库、货主和单号。向 MCP 搜索时传名称关键词；执行时再按目标页面的 Schema 填入已知筛选条件。选候选或翻页时沿用原条件。

| 员工要查的内容 | 调用方式 |
|---|---|
| “查本月出库实提报表”“看这张报表里的明细” | 搜索报表用 `kind=REPORT`。命中后读 `SCHEMA`，把本月换算为实际起止日期，使用报表自身的业务日期字段查 `REPORT`。日期字段有多个业务含义且上下文无法区分时再询问。 |
| “本月出库实提有几张单”“列一下本月实提单” | 搜索单据用 `kind=BILL`。问张数用 `BILLS/SUM`，问单据清单用 `BILLS/LIST`。 |
| “看这张实提单的明细” | 复用上下文已选的完整单号，走 `BILLS/DETAIL`，展示该单物资行。缺单号时问是哪张单。 |
| “看出库实提明细” | 有单号或已选单据时查该单；有报表上下文时查报表行。两种都说得通时，只问“要看跨单的报表明细，还是某一张单的物资行？” |

员工明确要报表时，以报表搜索结果为准。候选的 `queryable=false` 或直接调用返回 `E_REPORT_NOT_CONNECTED` 时，说明匹配到的菜单，并依据 `reason` 或 `message` 解释当前限制。员工无需重新连接或逐页配置。完整名称在同一类里优先；同时存在报表与单据候选且用户未指定类型时，列出两者让员工选。搜索只用当前可见目录，目录中同名的不同入口继续让员工选。

给了 PageID 时直接查对应 `SCHEMA`。相对日期按当前业务时区换算；只有快照日期字段的报表须确定具体快照日。员工明确的条件若无法映射到 Schema，应先说明并核对，不得静默省略。

名称模糊时调用 `SEARCH`。只有明确是报表或单据时才把 `kind` 限定为 `REPORT` 或 `BILL`，其余传 `ALL` 或省略。

```json
{
  "pageId": "SEARCH",
  "operation": "SEARCH",
  "filters": "{\"keyword\":\"历史库存\",\"kind\":\"REPORT\"}"
}
```

- `UNIQUE` 时用唯一候选继续。可查询的报表按 `pageId` 取 `SCHEMA`，必填筛选齐全后直接查。`queryable=false` 时说明工具给出的具体原因。单据用 `billTypeCode` 和员工的查询意图选择 `LIST` 或 `SUM`，按单号查详情走 `DETAIL`。必填筛选缺失时只问缺的值。
- `MULTIPLE` 时列出最贴近员工用词的候选名称，必要时标明报表或单据类型，让员工确认一个。员工选定后沿用此前的日期和筛选条件。`hasMoreCandidates` 为真时可请员工补充一个关键词缩小范围。
- `NO_MATCH` 时说明在当前账号可查询的目录里没找到对应入口，请员工补充关键字、正式名称或 PageID。`E_SEARCH_UNAVAILABLE` 时说明搜索暂未完成。

谷神用当前登录员工校验页面查看权限与数据权限，最终查询还会按所用入口校验，单据详情会检查明细权限。候选里的 `operations` 表示该入口支持的查询方式，`FIND` 表示能按完整单号定位单头。员工问可查哪些入口时可展示权限筛选后的目录。问具体能查哪些机构、仓库或货主时，以谷神返回的权限范围为准。只有查询结果时，说明本次查询覆盖到的范围。

## 外层参数

| 参数 | 用法 |
|---|---|
| `pageId` | 必填。按名称搜索传 `SEARCH`，查单据传 `BILLS`，浏览报表目录传 `REPORTS`，查原生报表传实际 PageID。 |
| `operation` | 建议显式传。按名称搜索传 `SEARCH`。单据支持 `CATALOG`、`LIST`、`SUM`、`DETAIL`、`SCHEMA`。报表支持 `REPORT`、`query`、`schema`。 |
| `filters` | 筛选条件的 **JSON 字符串**。在工具调用中把内层对象序列化一次，字段名按下表。 |
| `pageNo` | 正整数字符串，首页传 `"1"`。仅在用户的查询范围需要时继续翻页。 |
| `pageSize` | 正整数字符串，最多 100。显式传值以避免各模式默认值不同。 |

## 查仓储单据

查单据时传 `pageId: "BILLS"`。类型不明确时用 `CATALOG` 查当前账号可见的单据类型。有名称线索时优先按关键词筛选。结果有 `pagination.hasMore` 时按需继续翻页。后续查询把目录里的 `billTypeCode` 填入 `filters.billtypeCode`，完整单号保持原样。

| 模式 | `filters` 内层字段 | 读取结果 |
|---|---|---|
| `SCHEMA` | 可省略 | `examples` 提供当前调用示例 |
| `CATALOG` | `billtypeCode` 可选，传类型编码或名称关键词 | `items` 返回 `billTypeCode`、`billTypeName`、`searchByDate`、`searchByCode`，分别用于选类型、判断能否按日期或按单号查询 |
| `LIST` | 必填 `billtypeCode`、`startDate`、`endDate`，日期格式 `yyyy-MM-dd`，含结束当天 | `items` 和 `pagination.totalCount` |
| `SUM` | 与 `LIST` 相同 | `billCount` 是单据总数，`dateBasis` 和 `dateField` 说明按哪个日期统计 |
| `DETAIL` | `billCode` 必填，`billtypeCode` 可选。跨类型结果有歧义时补指定类型 | `bill` 是单头基本信息，`items` 是分页物资明细。具体明细能力以返回状态为准 |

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

展示列表和汇总时注明实际日期口径。`dateBasis=BILL_DATE` 表示业务日期，`SYSTEM_DATE` 表示系统日期，具体字段以 `dateField` 为准。汇总为 0 时也保留日期口径。旧版本列表可从行内的 `DATE_BASIS` 读取口径。响应缺少口径时说明工具未返回。

- `E_BILL_NOT_FOUND` 表示当前可查询范围内没有找到该单号。提示核对完整单号及单据类型。
- `E_BILL_NOT_UNIQUE` 时展示 `candidates` 中可用于区分的类型、机构或仓库。候选类型明确后，将该行的 `BILL_TYPE_CODE` 填入 `filters.billtypeCode` 重查。同一类型仍有多条时，说明详情入口无法仅凭单号和类型定位。若 `candidatePagination.hasMore` 为真，注明当前展示的候选数量及总数。

## 按 PageID 查报表

用户问有哪些报表时，调用 `{"pageId":"REPORTS","operation":"CATALOG"}`。`reports` 是可查询的入口，`unavailableReports` 列出菜单可见但目前无法读取的报表和原因。用户给了名称时走 `SEARCH`，给了 PageID 时直接取该页面的 `SCHEMA`。

以本次 MCP 返回的目录和候选为准。符合条件的原生报表新增并启用后，可按名称搜索。改名后展示当前菜单名。停用或删除后，只展示目录中仍可查询的入口。即使上一轮已经选中，查询时仍以该 PageID 当前的 Schema 和权限为准。日期范围使用该页 Schema 列出的起止字段。客户项目通过本技能和 MCP 查询。遇到特殊的数据源或服务事件时，以 MCP 返回的能力和原因作答。

获取 PageID 后，调用 `{"pageId":"实际PageID","operation":"SCHEMA"}`。按实时返回的 `filterDefinitions`、`requiredFilters` 和 `queryExample` 组装 `REPORT` 请求。各报表的字段名、日期格式和必填项以当前 Schema 为准。结果读取 `rows`、`pageNo`、`pageSize` 和 `totalCount`。

用 Schema 的 `columns` 和 `columnLabels` 展示列。报表返回库区、项目号等分组字段时一并展示，保留每条分组结果。`resultMode=SOURCE_DETAIL` 表示原始业务明细，按单头、明细权限和报表原有排序取数。`omittedColumns` 列出页面后处理或显示转换才会产生的字段，例如入库天数。有员工点名的字段在其中时，说明本次原始明细未提供该字段，保留其余结果；不可把缺失值作为零或自行推算。

旧 PageID 返回 `E_REPORT_ENTRY_REQUIRED` 时，有报表名称就按名称重新搜索一次，按最新候选和 Schema 核对原有筛选条件。目录未命中时可检查当前连接是否有查询同一报表的专用工具。仍无入口时，说明当前账号可查询的目录里未找到该报表；只有平台明确返回权限不足时，才说明缺少对应权限。

## 处理结果

- 保留分页和总数的区别。数量、重量及库存量按返回字段和单位展示，`SUM.billCount` 只表示单据数。
- 返回 `PARTIAL` 时查看 `coverage`，说明部分类型未覆盖。返回 `DETAIL_NOT_CONFIGURED` 时可报告已定位的单头，注明该类型未接入物资明细。
- 权限错误、参数错误按工具实际返回的原因说明。列表或报表成功返回 0 条时，注明本次筛选条件和查询范围。
