# 原生报表与目录

按当前项目的 `wms.queryReportByPage` 定义和返回值调用。若连接对原生页面声明的是小写 `schema` 和 `query`，分别用它们替代下文的 `SCHEMA` 和 `REPORT`。

仅在员工要浏览目录时用 `{"pageId":"REPORTS","operation":"CATALOG"}`。区分 `reports` 的可查询入口与 `unavailableReports` 的可见但暂不可读菜单，并展示原因。按名称搜索时使用当前菜单名和可见候选。

1. 得到实际 PageID 后调用 `{"pageId":"实际PageID","operation":"SCHEMA"}`。即使上一轮已经选过，也要按当前页面的 Schema 和权限核对原条件。
2. 读取 `filterDefinitions`、`requiredFilters` 和 `queryExample`。按该页字段和格式组装 `filters`，只问缺失的必填值或会影响结果的歧义。时间段使用该页业务日期起止字段。多个日期口径无法区分时先确认。只有快照日期的报表需确定具体快照日。
3. 以同一 PageID 查 `REPORT`，按 `rows`、`pageNo`、`pageSize`、`totalCount` 检查结果。

## 展示结果

用 Schema 的 `columns` 和 `columnLabels` 展示列，保留库区、项目号等分组字段及每条分组结果。`resultMode=SOURCE_DETAIL` 表示按单头和明细权限、报表原排序取到的原始业务明细。`omittedColumns` 中可能有页面后处理才会产生的字段，例如入库天数。若员工点名的列在其中，说明原始明细未提供，保留其他结果，不补零或自行推算。

## 入口变化

旧 PageID 返回 `E_REPORT_ENTRY_REQUIRED` 时，有名称就重新搜索一次，用最新候选和 Schema 核对原条件。目录未命中可检查同一连接是否提供该报表的专用查询工具。仍无入口时说明当前可查询目录未找到。特殊数据源或服务事件按 MCP 返回的限制说明，仅在明确拒绝访问时判断权限不足。
