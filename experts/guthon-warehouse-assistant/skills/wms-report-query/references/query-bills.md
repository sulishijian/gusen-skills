# 旧版入口与连接

只用当前项目已声明或核实的能力。仅支持原生页面时按[报表](reports.md)用已核实的 PageID 和 `schema/query`。缺少搜索扩展可用已支持的定向目录或请员工补业务名称，不遍历目录。工具说明未列扩展时，可按该项目已验证的只读协议核实 `BILLS/SCHEMA`，不能把任意页面当作扩展。

旧版 `wms.queryBills` 只查单头，直接传顶层参数，按签名传 `pageNo`、`pageSize`。旧项目可能返回内部主键，或忽略单号大小写。未核实为本单业务单号、与请求不逐字一致或丢失前导零时，只报“单号暂时无法核实”，不能据此匹配明细或判定未命中。

- `mode=CATALOG` 可带 `billType` 名称关键词，后续用返回的 `billTypeCode` 作为 `billType`。
- `mode=LIST` 传 `billType`、`startDate`、`endDate`，yyyy-MM-dd 含首尾。读 `items`，只问张数取 `pagination.totalCount`。
- `mode=FIND` 传完整 `billCode`，可加 `billType`。按 `pagination.hasMore` 续页，同号或 `AMBIGUOUS_TYPE` 列候选待选。物资行须另有明细入口。`PARTIAL` 按 `coverage` 报缺口。

`wms.billQuery` 另用顶层 `OPT_TYPE`、`QUERY_DATE_BEGIN` 等。仅在类型、筛选与口径已确认时使用。

## 原入口的精确定位

只有旧项目未声明直接核名、缺已核编码、符合访问权限且原查询确需编码时才补档案。只核员工所问项，不作日常前置步骤。

- 仓库优先复用当前权限下完整清单。确需翻大量档案先说明成本并等待员工确认，再按 `wms.personProfile` 的 WAREHOUSES 在当前可见范围取齐，按声明分页，旧接口每页上限 100。不查 PROFILE。只有完整可见范围中全称唯一才采信，不用第一条代替唯一匹配。
- 货主仅在原项目已声明且获准时按原流程用 `wms.orderEntry` 的只读 searchOwners。request 为序列化一次的 JSON 字符串。完整候选、全名唯一才取编码。不查其他档案，不调用保存或预检。
- 名称不唯一请员工补充区分信息。已有精确核名能力时用它。核名失败、重名、拒绝、超时或无法核权就停，不换入口，不试更宽条件。

## 连接范围

项目身份只按当前连接已核信息确认。连接别名、工具作者和客户端配置文件都不能替代项目证据。已连接但工具未呈现时，只精确发现所需原名一次，未找到或无权限就停，不试其他入口。未接入时，可请项目管理员按 [WorkBuddy 自定义连接器说明](https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Connector) 核对。未限定只查系统时，独立获准的表内查询可用 `wms-table-query`，不要用待查号码清单证明系统在单。401、身份失效或令牌过期就停，不请求凭据，不切换账号、连接或附件绕查。后续新查询重核身份与范围。身份、机构或权限变化时不沿用原页和候选。拒绝、超时或网络错误直报原因，不换入口绕过。
