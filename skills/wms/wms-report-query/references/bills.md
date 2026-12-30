# 仓储单据

批查、列表和断点续查都要检查当前连接、账号、机构、库点、货主、日期口径及所有筛选回显，保留原始字段和嵌套权限。scope、permissions、coverage、pagination 的拒绝、失效、missingPages 或字段隐藏优先。别名同受限制。单头命中后另核明细权限。范围或总数改变停止拼页，不报“全部命中”或“未找到”。

`pageId=BILLS`。能力不明时看 `SCHEMA` 的 `examples`。目录返回 `billTypeCode`，请求字段为 `billtypeCode`。所有范围限制必须生效。入口不支持所需条件时，先找可保留原范围的获准报表，否则说明缺口。不可移除仓库、货主等限定扩大查询。

| operation | filters 内层 | 返回 |
|---|---|---|
| CATALOG | 可传 billtypeCode 编码或名称关键词 | items 的 billTypeName、billTypeCode、searchByDate、searchByCode |
| LIST / SUM | billtypeCode、startDate、endDate，含首尾日。按库见下文 | LIST 取 items 和 pagination，SUM 取 billCount，仅张数 |
| TREND | 同上加 grain | 分页的日、周或月张数 |
| FIND / DETAIL | billCode，已知类型加 billtypeCode | FIND 取单头 items，DETAIL 取 bill 和分页物资行 items |

```json
{"pageId":"BILLS","operation":"LIST","filters":"{\"billtypeCode\":\"示例类型编码\",\"startDate\":\"2026-12-01\",\"endDate\":\"2026-12-07\"}","pageNo":"1","pageSize":"100"}
```

日期注明 `dateBasis/dateField`，旧版可读行内 `DATE_BASIS`。`BILL_DATE` 为业务日期，`SYSTEM_DATE` 为系统日期，未给则注明。按 `pagination.hasMore` 翻页。先看状态再核 `coverage`。`PARTIAL` 即使 `unavailableTypes` 为空也只报可见候选，不能判唯一、未命中或补零。覆盖信息只反映获准范围，不推断其他类型的名称、数量或存在性。

## 按仓库和期间问数

问指定仓库的单量，先核本轮 SEARCH 或 SCHEMA 顶层 `warehouseGuard="WMS_SCOPE1"` 和支持的仓库条件。由工具先核仓再取数，不能把 `searchByWarehouse` 当成授权。旧服务必须另有本次已核实的本人仓库授权且能保留全部条件，否则停。无权和未核实的处理优先于下文 PARTIAL、分页续查、补零和重号消歧。

沿用本轮 `BILLS/SCHEMA`。按名称 SEARCH 或从 CATALOG 确定当前账号可见的类型，使用返回的编码。员工指定编码时只核该编码，无法定位不改用同名类型。本单号以系统核实的 `BILL_CODE` 为准，不能用内部主键或来源单号代替。新类型看实际的日期、仓库字段和权限。不要按项目名或单据名维护固定清单。

- “这个库上月开了多少张入库单”用 SUM。“列出来”用 LIST。“每天多少、哪周最高、按月画图”优先 TREND。要总数和趋势时取齐同一组趋势后相加。取全量须按 `pagination.hasMore` 续页。
- 指定仓库须有 `dateQuery.warehouseCode=true` 且类型支持 `searchByWarehouse`，传确认的 `warehouseCode`。同号多机构须再核 `searchByOrgWarehouse` 和 `dateQuery.orgCode`，一起传 `orgCode`。只知道简称时先在本次授权范围内定位，不唯一只问一次。编码保留前导零。禁止省掉仓库、机构、货主、人员或状态条件查询。
- 仅 `trend.operation=TREND` 且该类型能按日期查时才用 TREND。传 `grain` 为 day、week 或 month，单次覆盖全段。件数、吨数、仅已审核或指定货主等必须用具备全部字段和筛选的授权报表。明确拒绝立即停止。
- 当前连接返回 `appliedFilters` 时，逐项核对类型、日期、仓库、机构和粒度，条件缺失或多出未请求的筛选均不能作答。按库或趋势的 `appliedFilters` 须与已选编码、日期及粒度一致。核对 `dateBasis/dateField`。仅 OK 且覆盖完整时汇总。TREND 的 `items` 每项为 PERIOD_START、PERIOD_END 和 BILL_COUNT。周一开周，首尾周期裁到起止日。totalCount 是有记录的周期数，张数取 BILL_COUNT。仅全页核齐才给空周期补零。失败、重复、缺页、条件不一致或 REPORT_SCOPE_UNAVAILABLE 时不报零或全仓总数。

```json
{"pageId":"BILLS","operation":"TREND","filters":"{\"billtypeCode\":\"示例类型编码\",\"warehouseCode\":\"01\",\"orgCode\":\"A\",\"startDate\":\"2026-12-01\",\"endDate\":\"2026-12-14\",\"grain\":\"week\"}","pageNo":"1","pageSize":"100"}
```

## 批查单头

仅当确需批查且本次尚无能力声明时，支持 `BILLS` 的连接才查 `{"pageId":"BILLS","operation":"SCHEMA"}`。回包顶层有 `findMany.operation=FIND_MANY` 时优先使用。需逐单分页、混合请求，或只声明批量 FIND 时，按下文合为 BATCH，不逐单调用。旧版无批查时优先在类型与日期已确认时用 `LIST` 精确核号。需大量翻页或逐单 `FIND` 时先说明成本并等待员工确认。拒绝或失败不换入口重试。

按单种分组。指定名称而编码未知，仍要限定类型。连接已验证支持精确全称且名称唯一时可以全称作为 `filters.billtypeCode`，否则先定向取码。比如查“入库预报”，用下例核对目录，完整分页后取唯一全称匹配且可按单号查的 `billTypeCode`。无匹配或不唯一时停下确认。仅员工确实未限定类型、对象已确定为单号且允许跨类型时才省略 `billtypeCode`。

```json
{"pageId":"BILLS","operation":"CATALOG","filters":"{\"billtypeCode\":\"入库预报\"}","pageNo":"1","pageSize":"100"}
```

在对话内按首次出现顺序去重，保留所有原行映射、大小写和前导零。每批 1–100 个完整单号字符串，遵守更小的 `maxCodes`。不启动命令或生成中间文件。

```json
{"pageId":"BILLS","operation":"FIND_MANY","filters":"{\"billCodes\":[\"0001\",\"Ab02\",\"ab02\"],\"billtypeCode\":\"示例类型编码\"}","pageNo":"1","pageSize":"100"}
```

整批共用全局分页，默认每页 100 条。保持筛选与页大小，按 `pagination.hasMore` 续页，核对累计条数与 `pagination.totalCount`。取齐且覆盖完整后才能判本范围未命中。`PARTIAL`、缺页、重复页或总数矛盾只报已见候选，其余待核。不可切换到 BATCH、逐号查询、跨单种或查明细来消除覆盖缺口。

按 `items` 的 `BILL_CODE` 和 `BILL_TYPE_CODE` 精确回填原行，传全称时核对 `BILL_TYPE_NAME` 或已核编码，禁止按位置配对。跨页同号多条列候选待选。有额外范围限定但批查无法保留时不走此批查。批查仅返回单头，物资行按选定单据查 `DETAIL`。

## 批查明细与续页

仅在 `BILLS/SCHEMA` 的 `batch.pageId` 和 `batch.operation` 都为 BATCH 时启用。多张单要看货用 DETAIL。相同条件的多页用原页面和原筛选。多个单据类型的统计分别成项，需要 TREND 时确认 `batch.billOperations` 含 TREND。只允许声明的只读操作，批内不放 FIND_MANY、元数据、写入或其他批次。

```json
{"pageId":"BATCH","operation":"BATCH","filters":"{\"requests\":[{\"pageId\":\"BILLS\",\"operation\":\"DETAIL\",\"filters\":{\"billCode\":\"0001\"}},{\"pageId\":\"BILLS\",\"operation\":\"DETAIL\",\"filters\":{\"billCode\":\"0002\"}}]}"}
```

仅合并同一身份、同一查询范围内页面、操作、完整筛选、页码和页大小都相同的请求。保留每个请求对应的原始行号。分批后先按该批 index 找到请求，再还原所有行号。谷小仓的 `sourceIndices` 只在本地对应原行，不能传给 MCP。行数和不同单据张数分开报。不得合并业务明细或写入请求。

子项 filters 为对象，子项页码从 1 开始，默认每页 10 条。每批最多 50 项，每项最多 100 条，页大小合计不超过 1000，外层 filters 不超过 96000 个 UTF-16 单元。遵守服务端更小限额。按 `items[].index` 从 1 对回请求，逐项看 result，核对单号、类型、页码与范围。PARTIAL 保留成功项，明确区分重号、无权限和缺页。只补尚未完成的页。旧连接用已确认的只读报表或单次入口，拒绝不换入口。

## 同号与明细

本单号由服务端按顺序核实，优先取有效登记的 `BILL_NO_FIELD`，再看唯一标注“单据号”“业务单号”或“单据号码”的字段，最后才认与本表对应的唯一 `*_BILLCODE`。同一层有多个候选就停，不能降级猜字段。该规则仅用于理解返回状态，不向员工索取字段名，也不把这些元数据传入筛选。

保留完整单号、大小写和前导零。首尾空格先核实。列表续查用原 `BILL_TYPE_CODE`、`BILL_CODE`。单查与批查都须逐字核对，已选类型时还要核对返回类型。`FIND` 多条或 `DETAIL` 返回 `E_BILL_NOT_UNIQUE` 时列类型、机构和仓库待选。前者取 `items/pagination`，后者取 `candidates/candidatePagination`。即使只返回一行也要核对总数和 `hasMore`。用 `FIND`、原筛选与实际候选页大小续查。选定类型后 `DETAIL` 从第一页开始。同类型仍多条则无法唯一定位。

`E_BILL_NOT_FOUND` 仅表示当前可见范围未找到。`DETAIL_NOT_CONFIGURED` 可交付已定位单头，注明明细未接入。`E_DETAIL_UNAVAILABLE` 说明明细未核实。`QUERY_UNAVAILABLE` 或 `E_REPORT_SCOPE` 时不采信该项行数和合计。重号、不可关联、缺页、权限不明或单号不符均不能当作零行。

## 名称补全

仅对已核权的结果显示机构、仓库、货主的系统名称，保留数字名和角色，不展示仓库编码。仅对所问缺项用可见档案按准确编码核实，或按[报表](reports.md)核对本单号筛选与名称列。逐行比对本单号、类型、机构及仓库，来源单号和关联单号不可替代。本单一致值可提至单头，行间差异随行列。部分页注明范围，未核实名称的仓库不展示编码。
