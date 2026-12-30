# 核对本次办理方式

只在本项目 `wms.smartOrderEntry` 的 `orderSchema` 已核实本单、当前入口和 `methodGuide` 后使用。旧项目未提示这些方式时，不试调新操作。只看对应的一节。**“试一下、先预检、别保存”到预检就停。** 不发应用、保存或审批请求。只问“能不能办”查能力即停。仅有草稿、查到来源、可供充足都不能答预检通过。

## 每次请求

- 顶层仅传字符串 `request`，内层对象序列化一次。无法保证格式不发。客户端报错、参数校验失败、拒绝或超时均立即停止，不重试、不换入口。只查本次对应的方式，内层只有 operation、billType、version 和原 variant（有才带）。后续请求保留同一组表单标识，只换 operation 并增加下文指定的字段。不要传 stage、员工身份、页面参数或空字段。
- `methodGuide` 只指路。检查返回的 billType、version、状态、`entryTypes`、动作和当次字段。通用表单只能起草时也应独立查指定方式。未开放、返回矛盾或拒绝就停，不换方式或账户试办。查看、可编辑、按钮可用、来源和库存行可见分别核权，不能拿单头权限推断明细。不向员工披露受限对象。切换项目、账套、机构、部门、账号、权限、入口或版本立即隔离旧稿、候选和回执。
- 基础 `header` 只含 `entryType, company, companyCode, warehouse, warehouseCode`。业务类别必须在本次 `entryTypes` 中，货主和仓库用当前授权档案的全称与编码。先从已核表单、来源或受权查询补齐，员工只需说明业务名称。不能从其他货主、同名仓库或上次对话挪用。待配提单只有名称时，用本项目 `wms.orderEntry` 的 `searchOwners` 传 keyword 核货主，不调 matchStock。确需核本人授权清单才用 `wms.personProfile` 的 `{"mode":"WAREHOUSES","pageNo":"1","pageSize":"100"}`，只接受顶层布尔 `scopeVerified=true` 且覆盖完整授权范围的结果。按全称唯一匹配，缺标志或不完整就停，不为猜名遍历库点。
- 库存和来源须返回 `schema_ready`，选批仅在 `resolve` 指明该操作时调用，预检独立核对 `preview`。预检传 `header` 和 `lines`。在基础单头加业务日 `billDate`（YYYY-MM-DD，不晚于业务当天）和本次真实凭据号 `paperNo`（1 至 30 位汉字、字母、数字或 `_./-`，不能截断），禁止编造。明细 1 至 50 行，同一套单位。每行都带 `rowId, quantity, weight, quantityUnit, weightUnit`，保留原行号及前导零，件重是正数字符串，明细不可用总数平摊。下文只列增补项。

预检另按本次能力核业务时间。仅当 `billTimeSupported` 为布尔 true，允许在预检单头带 `billTime`，用 HH:mm:ss，只有 HH:mm 时补 :00。按 `businessDate` 核业务日。当天缺时间交服务端预检确定，历史补录和允许的未来计划缺时间先问。核对并固定预检回显的时间，改动后重新预检确认。旧入口不能保留指定时间时停在草稿。选批和保存不额外传时间。

## 直接选在库物资或汇总批

查 `stockSchema`。需要选货时用 `resolveStock`，只带基础单头及 `lines`，每行仅给 `stockCode` 或 `coil` 之一，汇总方式只给 `summaryBatch`。一次查多行，检索键去重。现货不选期货、混堆或受限库存。按 `matched` 的 `rows` 逐一对回卷号、码单、汇总批、单位与可供件重。空结果、不唯一、部分命中都不默认选货。同一次预检不能重复引用同一码单，汇总发货同批只用一行，分行实提同时核实物和汇总可供。核清后 `previewStock`。

| 本次业务 | 对应类别及预检增补项 |
|---|---|
| “从库里挑这几卷发货” | 发货通知的明细发货，每行加 `stockCode`。按汇总发货则只加 `summaryBatch`。 |
| “货直接提走了，记实提” | 现货出库加 `stockCode`。汇总出库同时要 `summaryBatch` 和已配的 `stockCode`，库区位汇总出库再加 `zone, location`。实提单头均需 `evidence`，按真实依据取实提凭据、过磅单或员工确认实绩。 |
| “转给另一家”“调到另一个库” | 现货物资每行加 `stockCode`。过户和过户预报单头加 `toCompany, toCompanyCode`，过户另核 `feeDirection` 是原货主还是新货主，预报另核 `validUntil`。调拨出库加 `toWarehouse, toWarehouseCode` 和本次 `allotTypes` 中的 `allotType`。原、目标双方都须有权，不能自动调入。 |

## 待配需求、直接收货入库和指定来源

查 `linkSchema`。下表前两种**不调 resolveLink**，不传任何来源、核销或库存标识。涉及物料的行在件重基础上加 `product, material, spec, origin, metering`，来自唯一匹配的档案或原批次。

| 本次业务 | `previewLink` 增补项 |
|---|---|
| “先开提单，晚点配卷” | 客户提单的明细发货，`paperNo` 填客户提单号，单头加 `validUntil`，有效期不得早于当天。数量为正整数，重量最多四位小数。按需求录物料，不能答已锁货或保证可供。 |
| “没开通知，货已到直接收进来” | 入库单的现货入库。单头加 `complete="0"` 和实收 `evidence`，按实收录物料。按需带 `coil, zone, location, layer`，不选旧码单。 |
| “按外部单收货”“按预报直接入库” | 收货通知和入库均加 `sourceNo`、`complete="0"`，物料行加 `sourceBatch`，保留来源卷号。实际入库另带 `evidence`，每行单独确认核销 `sourceQuantity, sourceWeight`，按需加库区位、层数。实收依据限过磅单、签收单或员工确认实绩。 |
| “按外部待出库单开通知”“按卸船单发货” | 发货通知的扩展接口或卸船发货。单头加 `sourceNo`，行在件重基础上只加 `sourceBatch, stockCode`，分别核来源和实物可供。待发货不能代替待出库。 |

引用原单先 `resolveLink`，只给基础单头加 `sourceNo`，不传 lines。核对 `source_candidates` 的 `items`、原单方向、可办批次、状态和余额。按预报开收货通知、按收货通知入库仍走 [FLOW1](flow.md)。收货通知的卸船入库与实收的卸船中转入库、欧冶入库各用原来源。外部单须先核清业务系统及方向，不能见“外部”就默认扩展接口。扩展接口、卸船和欧冶逐批核可办量，带卷号的原行整卷承接。实收与核销不同须回原页面核对，不能擅改为相等。属于 `verifyOnly`（如 PDA、物联网）只核对来源。系统要求回原页面时答“已核对来源，仍需在原页面核实设备联动，未保存”，不能当成成功预检。

## 本人未保存的独立草稿

查 `lineSchema`，须为 `line_schema`、`WMS_LINE1` 且 `draftOnly=true`。单头类别与 `actions` 中的操作分别核对。已保存或页面正在编辑的原单不能用此入口修改。用 `previewLine` 加 `action`、基础单头及 `lines`，不传业务日、凭据号或计量方式。每行带 `rowId, mode, product, material, spec, origin, quantity, weight, quantityUnit, weightUnit`。手选及过户一次一行，自动处理或整稿磅重最多 30 行。按卷必须是整数。

| 动作 | 原行与目标 |
|---|---|
| 转现、自动转现、转汇总 | `mode=配货`。手动 `targetKey` 选实物码单，转汇总选汇总批。自动不传目标。均不带 summaryBatch，转汇总不带 coil。 |
| 配码、自动配码 | 汇总物资带 `summaryBatch`，手动 `targetKey` 为码单，自动不传目标。客户提单手工配码仅限代理发货，单头另核 `originalCompany, originalCompanyCode`，行用 `mode=代理汇总物资`、`targetKey` 传目标汇总批，不能带 summaryBatch、stockKey、blendBatch、coil。 |
| 混堆配码 | 混堆物资核 `summaryBatch, blendBatch, targetKey` 和发货 `zone, location`、PDA 的 `pdaZone, pdaLocation`，两处库区位须不同。逐行核 `moveLines`，不能声称已移库。 |
| 换码 | 现货物资核旧 `stockKey` 和不同的新 `targetKey`。有关联汇总批时保留，不另加出库行。 |
| 磅重入库、磅重出库 | 入库为实收，出库为现货物资带 `stockKey`。不传 targetKey、summaryBatch、blendBatch，zone 和 location 须成对。整稿逐行加 `poundNo, poundQuantity, poundWeight`，重量单位为吨。仅员工提供的磅单草稿，未核实原磅单。 |

## 预检与回查

- `previewed` 核对单头、逐行、总件重和 `orderToken`。草稿 `line_previewed` 核对 `before, lines, moveLines` 与 `actionToken`，配码拆分要件重守恒，磅重核差异。部分匹配不覆盖原稿。只预检就答“预检通过，未保存”或“换码预检通过，原稿未改”，到此结束。
- 仍有试办限制时不得进入这一步。仅在员工要求办理、当前动作开放、已展示整单差异和影响且本人逐单明确确认后，保留原表单标识，额外只带原令牌和 `confirm="YES"` 一次。库存 `saveStock → stockStatus`，来源 `saveLink → linkStatus`，先核 `save` 和 `receipt` 均已开放。仅 `saved` 且核实原单号 `billCode`、方式、总件重及行数 `lineCount` 后答已保存。明细由服务端逐行核对，回执不必有 lines。草稿 `applyLine → lineStatus` 只用 `actionToken`，`line_applied` 仅表示生成独立新稿，未保存单据。
- 回查只带原表单标识、原状态操作和原令牌，不带 confirm。保存或应用后超时、`save_unknown`、`line_unknown`、过期、仅查到预检或回查不符，一律待核实，不重发、不换号、不跨身份或流程查询。拒绝或权限变更不显示旧结果。令牌始终不对员工展示。
