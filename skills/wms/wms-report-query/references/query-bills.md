# 旧版入口与连接

只用当前项目已声明或核实的能力。仅支持原生页面时按[报表](reports.md)用已核实的 PageID 和 `schema/query`。缺少搜索扩展可用已支持的定向目录或请员工补业务名称，不遍历目录。工具说明未列扩展时，可按该项目已验证的只读协议核实 `BILLS/SCHEMA`，不能把任意页面当作扩展。

旧版 `wms.queryBills` 只查单头，直接传顶层参数，按签名传 `pageNo`、`pageSize`。旧项目可能返回内部主键，或忽略单号大小写。未核实为本单业务单号、与请求不逐字一致或丢失前导零时，只报“单号暂时无法核实”，不能据此匹配明细或判定未命中。

- `mode=CATALOG` 可带 `billType` 名称关键词，后续用返回的 `billTypeCode` 作为 `billType`。
- `mode=LIST` 传 `billType`、`startDate`、`endDate`，yyyy-MM-dd 含首尾。读 `items`，只问张数取 `pagination.totalCount`。
- `mode=FIND` 传完整 `billCode`，可加 `billType`。按 `pagination.hasMore` 续页，同号或 `AMBIGUOUS_TYPE` 列候选待选。物资行须另有明细入口。`PARTIAL` 按 `coverage` 报缺口。

`wms.billQuery` 另用顶层 `OPT_TYPE`、`QUERY_DATE_BEGIN` 等。仅在类型、筛选与口径已确认时使用。

## 原入口的精确定位

只有旧项目未声明直接核名、缺已核编码、符合访问权限且原查询确需编码时才补档案。只核员工所问项，不作日常前置步骤。

- 仓库仅复用同一连接、本人、操作机构及本次权限下的已核证据。不能把档案、单据历史或员工报的编码当授权。确需核本人清单时用 `wms.personProfile` 的 `WAREHOUSES`，不查 PROFILE。成功且每页顶层 `scopeVerified=true`（布尔真）才可使用。首取一页，最多 100，不为猜库名遍历目录。缺标志、缺页、身份不符、重名或只给简称无法核实时就停。完整授权范围为空或确定的全称、编码在完整清单外，按无权处理。仅完整清单中精确唯一匹配才可按已核码限定取数，旧入口不支持仓库条件就停。
- 货主仅在原项目已声明且获准时按原流程用 `wms.orderEntry` 的只读 searchOwners。request 为序列化一次的 JSON 字符串。完整候选、全名唯一才取编码。不查其他档案，不调用保存或预检。
- 名称不唯一请员工补充区分信息。已有精确核名能力时用它。核名失败、重名、拒绝、超时或无法核权就停，不换入口，不试更宽条件。

## 连接范围

项目身份只按当前连接已核信息确认。连接别名、工具作者和客户端配置文件都不能替代项目证据。已连接但工具未呈现时，只精确发现所需原名一次，未找到或无权限就停，不试其他入口。未接入时，可请项目管理员按 [WorkBuddy 自定义连接器说明](https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Connector) 核对。未限定只查系统时，独立获准的表内查询可用 `wms-table-query`，不要用待查号码清单证明系统在单。401、身份失效或令牌过期就停，不请求凭据，不切换账号、连接或附件绕查。后续新查询重核身份与范围。身份、机构或权限变化时不沿用原页和候选。拒绝、超时或网络错误直报原因，不换入口绕过。
