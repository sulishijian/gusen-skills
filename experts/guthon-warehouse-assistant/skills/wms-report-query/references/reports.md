# 原生报表

浏览时用 `{"pageId":"REPORTS","operation":"CATALOG"}`，区分 `reports` 与 `unavailableReports`，列未接通原因。`queryable=false` 或 `E_REPORT_NOT_CONNECTED` 只说明菜单和限制。

1. 选中页面后用 `{"pageId":"实际PageID","operation":"SCHEMA"}`。旧版按声明用 `schema/query` 代替 `SCHEMA/REPORT`。同次翻页复用已核条件。页面、会话或权限变化后重新核实。
2. 依 `filterDefinitions`、`requiredFilters`、`queryExample` 设置筛选。业务期间和快照日分开，历史库存明细按实际字段如 `QUERY_DATE` 传 yyyy-MM-dd。只问缺失必填或影响口径的歧义。
3. 同一 PageID 查 `REPORT`，核 `rows`、`pageNo`、`pageSize`、`totalCount`。按 `columns`、`columnLabels` 显示，保留库区、项目号等分组。`SOURCE_DETAIL` 表示按单头与明细权限及原排序取出的业务行。`omittedColumns` 中的页面计算列如入库天数标未提供，不补零或推算。

`E_REPORT_ENTRY_REQUIRED` 有名称时重搜一次，按新 Schema 复核原条件。确实未接入可查同项目的专用工具，特殊数据源或服务事件按实际限制说明。
