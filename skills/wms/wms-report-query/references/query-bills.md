# 旧版入口与连接

只用当前项目已声明或核实的能力。仅支持原生页面时按[报表](reports.md)用已核实的 PageID 和 `schema/query`。缺少搜索扩展可用已支持的目录或请员工补名称、PageID。工具说明未列扩展时，可按该项目已验证的只读协议核实 `BILLS/SCHEMA`，不能把任意页面当作扩展。

旧版 `wms.queryBills` 只查单头，直接传顶层参数，按签名传 `pageNo`、`pageSize`。旧项目可能返回内部主键，或忽略单号大小写。未核实为本单业务单号、与请求不逐字一致或丢失前导零时，只报“单号暂时无法核实”，不能据此匹配明细或判定未命中。

- `mode=CATALOG` 可带 `billType` 名称关键词，后续用返回的 `billTypeCode` 作为 `billType`。
- `mode=LIST` 传 `billType`、`startDate`、`endDate`，yyyy-MM-dd 含首尾。读 `items`，只问张数取 `pagination.totalCount`。
- `mode=FIND` 传完整 `billCode`，可加 `billType`。按 `pagination.hasMore` 续页，同号或 `AMBIGUOUS_TYPE` 列候选待选。物资行须另有明细入口。`PARTIAL` 按 `coverage` 报缺口。

`wms.billQuery` 另用顶层 `OPT_TYPE`、`QUERY_DATE_BEGIN` 等。仅在类型、筛选与口径已确认时使用。

项目身份只按当前连接已核信息确认。连接别名、工具作者和客户端配置文件都不能替代项目证据。已连接但工具缺失时重新发现一次。按实际情况提示配置、启用或核对能力。明确未登录、401 或令牌过期时在客户端登录后重新发现，重核身份与范围。身份、机构或权限变化时不沿用原页和候选。拒绝、超时或网络错误直报原因，不换入口绕过。
