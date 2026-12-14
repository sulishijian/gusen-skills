# 原生报表

浏览时用 `{"pageId":"REPORTS","operation":"CATALOG"}`，区分 `reports` 与 `unavailableReports`，列未接通原因。`queryable=false` 或 `E_REPORT_NOT_CONNECTED` 只说明菜单和限制。

先核对业务范围。指定库点时，按当前身份可见的库点清单精确核名和编码，再按获准的货主档案定位指定货主。只用已核实的编码填编码字段，名称只进支持名称的筛选。重名先消歧，未定位就停在该项。缺筛选不放宽范围去取全库明细。未定位、查无记录、无权和入口未接通分开说明。

1. 选中页面后用 `{"pageId":"实际PageID","operation":"SCHEMA"}`。旧版按声明用 `schema/query` 代替 `SCHEMA/REPORT`。同次翻页复用已核条件。页面、会话或权限变化后重新核实。
2. 依 `filterDefinitions`、`requiredFilters`、`queryExample` 设置筛选。业务期间和快照日分开，历史库存明细按实际字段如 `QUERY_DATE` 传 yyyy-MM-dd。只问缺失必填或影响口径的歧义。
3. 同一 PageID 查 `REPORT`，核 `rows`、`pageNo`、`pageSize`、`totalCount`。按 `columns`、`columnLabels` 显示，保留库区、项目号等分组。`SOURCE_DETAIL` 表示按单头与明细权限及原排序取出的业务行。`omittedColumns` 中的页面计算列如入库天数标未提供，不补零或推算。

库存与台账差异按各表实际对账日期字段查询。分列记录条数、去重事项和涉及库点。跨表同一来源行、同一期间和同一差异需有证据才合并，否则唯一事项数待核。库名只能在完整可见清单中精确对应唯一编码后按库去重。未出现在差异表不代表平账，平账须有同范围执行成功且无差异的证据。覆盖不全时分开报已证实平账数与未知范围。

`E_REPORT_ENTRY_REQUIRED` 有名称时重搜一次，按新 Schema 复核原条件。确实未接入可查同项目的专用工具，特殊数据源或服务事件按实际限制说明。
