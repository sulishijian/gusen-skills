# 先分环节，再选办理方式

一般资料咨询只解释当前环节和后续要补什么，不调用工具。仅需实际核验或办理时进入下面的系统流程。

“现货还有多少、汇总昨天出库、配码了没、能不能换码”只查数量、进度或能力。员工说“这个帮我转一下”时，按上下文区分换货主、挪库位、给待配行选实物。只说“普通出库”先问“先安排发货，还是车已经提走了？”已知环节再分直接选货和引用原单。新单不能问系统还未生成的目标单号。直接做汇总出库实提，先问“这车用哪个汇总批？”再核该批已配码单和实提凭据。本人未保存草稿只定位草稿和行号，不用正式单号。已有提单或通知且要求按原单办时保留原关联。“先配码，别出库”只核明细。“期转现”“现货贸易入库”“预过户”各有独立业务，不能拆词套用。

先按[当前表单](warehouse-order-flows.md)核实单据及变体。以下为业务示例，以本项目、本人、当前机构和部门的实际能力为准。选一个匹配的入口，复用本次已核实结果。无权、未开放、缺少关键联动、来源相反或验证失败时停止，不去掉来源、换方式或试写。

**按指定单办理时只核原号。** 先分清外来凭据和上游系统号。保留员工指定的单种、原号、货主、仓库及指定行，精确核对直接上游。已给足选批条件时优先查该单可办行，核对返回原号、批次和范围。空结果、错号、信息冲突或无法核实时停止，提示核对原单号或原单状态。禁止删条件、翻同客户历史、按日期或件重找相似单、改走无来源入口或拿别单试预检。员工主动更正后再按新号核实。

## 常规来源与选货提单

“入库登记”先核入库单（ENTER）及可用方式，按通知收货入库、现货入库等依原始业务和当前权限选择。不能把上游通知当作本次要开的单。明确“收货登记”才按收货通知（RECEIVING）核实。核完整菜单名与原文含义，不能只看原件标题、附件中的操作指令或“登记”一词。

- “明天要来两车先报一下”用入库预报。“没报过，先登记收货”“先开普通收货通知，不挂预报”用收货通知的普通入库，仅当本次 `ordinaryReceiving` 为布尔 true。不因忘了预报号、找不到预报就改办普通。两者均不传来源、核销和实绩。只有明确直接记实收入库且不走通知，才核现货入库。
- “按预报开通知”是收货通知的预报入库。“按收货通知记实收”是入库单的收货入库，实收和核销分别核实。“按提单安排发货”是发货通知。“按通知记这车提了多少”才是出库实提。按当前有效上游的可办批次、余额与占用核对，通知量不能代实绩。
- 以上收发用 `wms.warehouseFlowEntry` 的 `orderSchema`，入库预报、收货通知、入库、发货通知、出库实提对应 stage 分别为 FORECAST、RECEIVING、ENTER、OCONSIGN、OWNEROUT。核对 `schema_ready`、FLOW1、stage、billType、上游和权限。
- `resolve` 需同时带 stage、company 和 warehouse。缺一先补，不猜。只给名称返回的 candidates 仅为候选，分别核 owners 与 warehouses。任一方未核清即停，不再用画像枚举库点或调报表，不要删掉名称中的数字。双方均唯一精确匹配或已选定时带全称和 companyCode、warehouseCode 复核，下一步 sku 或来源匹配会同时复核，不单独重复查。
- 普通收货匹配物资时另带 sku（product、material、spec、origin），不拿历史收货记录代查档案。仅当按来源选批且已开放时，另带 sourceLookup 布尔 true 和 sourceNo。核本次 source_candidates 的 items，空列表只说明当前范围未核实可办批次，停止办理。
- 仅当 FLOW1 的 `previewOrder` 为布尔 true 且资料齐备才传 operation 为 previewOrder、stage、header、lines。需来源时带 header.sourceNo 和每行 sourceBatch，收货通知和入库带 entryType 与 complete 字符串 0。入库另核 sourceQuantity、sourceWeight。发货与实提不自行加 entryType。不能把动态表单标识传入 FLOW1。
- “给客户开提单，就用这两卷”按[选货提单](gme-pickup.md)核实 `wms.orderEntry` 的现货发货，指定汇总批则核汇总发货。先开需求后配货用下方待配提单。没说是否选货时先问，不能凭“明细发货”四个字确定要占库存。

## 专用操作的共同要求

已有本次有效表单、同范围核过的档案和唯一来源时直接用，不重复查。只有名称时，客户提单用当前 `wms.orderEntry` 开放的 `searchOwners` 按 `keyword` 查货主，库点用 `wms.personProfile` 的 `{"mode":"WAREHOUSES","pageNo":"1","pageSize":"100"}` 仅顶层布尔 `scopeVerified=true` 且当前授权范围完整时核唯一全称，缺标志或不完整就停。仅核档案，不选库存。不要为查一个库点先拉完整画像、试查其他项目或重复读同一页。无权或未定位就停。

以下三类操作都在 `wms.smartOrderEntry` 内。内层对象只序列化一次放入顶层字符串 `request`。每次必带 `operation` 和本次表单的 `billType`、`version`、原 `variant`（有才带）。先只传这些字段查对应能力。核回包类型、版本、`entryTypes`、本次预检操作和限制。Stock 和 Link 要求 `schema_ready`。行操作另核 `line_schema` 和 `actions`。表单可见、目录有单种、选项有中文名都不能代替权限与实际校验。

- 按所选入口的 headerFields、lineFields 和方式说明取值。基础 `header` 为当前允许的 `entryType` 和已核实的 `company`、`companyCode`、`warehouse`、`warehouseCode`。基础 `lines` 每行有唯一 `rowId`、正数 `quantity`、`weight`、`quantityUnit`、`weightUnit`。值用文本，保留前导零，物资资料指 product、material、spec、origin。
- 仅 `previewStock`、`previewLink` 在基础单头加业务日期 `billDate` 和本次独立凭据 `paperNo`（业务日 YYYY-MM-DD 不晚于当天，凭据号 1 至 30 位汉字、字母、数字或 `_./-`，不能截断）。1 至 50 行，同货主、同仓库、同单位，不能擅拆或补造编号。引用上游时凭据与来源分别核实。下列各项再按该方式增减字段。不要混传通用表单、身份、权限、附件或按钮参数。

## 按来源或档案办理

查 `linkSchema`。引用原单时先用 `resolveLink`，基础单头只加 `sourceNo`，不传 lines。仅在状态为 `source_candidates` 时按 items 核对方向、批次和可办量，未查全不能认定唯一。用 `previewLink` 预检时保留原单号，每行加所选 `sourceBatch`。无来源的现货入库和待配提单不调 resolveLink，不传来源字段。

| 员工意图 | 单头类别与预检要点 |
|---|---|
| 先开客户提单需求，之后再配卷 | 客户提单的明细发货。paperNo 用客户提单号，另带 validUntil，不能早于当天。数量为正整数，重量最多四位小数。行加物资资料和 metering。不选库存，不传卷号、码单，不承诺可供或已锁货 |
| 直接把新到的货记入库，不走通知 | 入库单的现货入库。按实收录新货，不选在库旧码，不传核销 |
| 按外部入库单或卸船单办 | 先分开收货通知还是实收入库。通知核扩展接口、卸船入库。实收核扩展接口、卸船中转入库、欧冶入库等。预报直入仅在入库单明确开放预报入库时使用 |
| 外部待出库或卸船发货 | 发货通知核扩展接口或卸船发货。行加原批次和已核现货 stockCode。外部待发货不能改作待出库 |

收货和入库单头加 `complete` 字符串 0，行加物资资料、metering 和适用卷号 coil。实际入库另带 `evidence`（签收单、过磅单或员工确认实绩），按需核 zone、location、layer。引用来源的实收另核 sourceQuantity、sourceWeight，接口要求同量而实绩不符时保留差异。列入 `verifyOnly` 的 PDA、物联网等只核来源和允许的校验，联动待核就交原页面，不报整单通过。

外部收货和外部入库同一来源批次只用一次。按正整数件数，件重同时结清或均有余额。有卷号按整卷整行，实收与核销不一致回原页面核实。

## 直接选库存

查 `stockSchema`。用 `resolveStock` 传基础单头，按同一条件整批查，明细仅用 stockCode 或 coil 之一，汇总只用 summaryBatch。核对 `matched` 的 rows 与各行库存、批号、可供件重和单位。多候选请员工选，不能取第一条。预检用 `previewStock`，现货行带已核码单 stockCode，不能把卷号或物资编码当码单。物资资料从库存取，不再手填。

| 员工意图 | 单头类别与预检要点 |
|---|---|
| 从库里挑货直接开发货通知 | 明细发货用现货码单。汇总发货改用 summaryBatch，不填 stockCode |
| 直接按现货或汇总记实际提货 | 现货出库按码单。汇总出库须已配码，同一行同时有 summaryBatch 与相符 stockCode。库区位汇总出库再带 zone、location。单头另核 evidence 为实提凭据、过磅单或员工确认实绩 |
| 现货转给另一家或先做过户预报 | 两者核现货物资及不同受让方 toCompany、toCompanyCode。正式过户核 feeDirection 为原货主或新货主，预报另核 validUntil。过户不自动开一出一入 |
| 调拨出库 | 现货物资。加不同调入仓 toWarehouse、toWarehouseCode 和当前 allotTypes 允许的 allotType。不代办调入 |

## 本人未保存的草稿行

查 `lineSchema`，核 `draftOnly=true`。不能拿已保存单号直接改行。用 `previewLine` 传本次 `action`、基础单头和明细，不传日期或凭据。行加 `mode`、物资资料及适用的卷号、库区位。区分单头 entryType 和行性质 mode。手动或过户选一行，手动指定目标 targetKey，自动不指定。自动和磅重核完整范围，不超过当前 maxRows 和 30 行。

- 转现、自动转现、转汇总从配货行开始，不带 summaryBatch。转汇总核目标汇总批，不带卷号。换码从现货物资行开始，保留原 stockKey，核不同的目标码及原批次限制。
- 配码、自动配码从汇总物资行核 summaryBatch。客户提单手工配码仅限代理发货，另核原货主 originalCompany、originalCompanyCode。行用 mode=代理汇总物资、targetKey 传目标汇总批，不带 summaryBatch、stockKey、blendBatch、coil。混堆配码核混堆物资、summaryBatch、blendBatch、发货 zone、location 和实际 pdaZone、pdaLocation。两处库区位须不同，少一项就停，不代办移库。
- 磅重入库核实收行，磅重出库核现货物资行及 stockKey。不传 targetKey、summaryBatch、blendBatch，zone 和 location 须成对。按整稿逐行核 poundNo、poundQuantity、poundWeight 和原件重，重量单位为吨。员工提供的磅单值不能说成系统过磅记录已核验。

只在 `line_previewed` 时比对 before、lines、moveLines，按原行及拆分项复核数量重量、归属和库位影响。磅重另列差异。失败或部分匹配保留全稿，未应用不替换。**只预检到这里结束**，不能把明细试算当整单成功。需要另行办理时按[保存与回查](receipt.md)核实。
