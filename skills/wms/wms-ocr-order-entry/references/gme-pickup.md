# 客户提单

仅办理要落实库存的提单。员工说“先开需求、以后再配货”时，按[待配提单](entry-methods.md#按来源或档案办理)核实。此处的明细发货也会选货，不能拿来替代待配需求。

[核实入口](warehouse-order-flows.md#gme)后用 `operationBillType`，现有客户提单为 `OFORECAST`。内层对象序列化一次放在 `request`。每行固定唯一 `rowId`，关联原单行与文件、页码，跨页同号需区分。沿用人工核对结果，档案与选货已齐可直接预检。

## 档案

[独立匹配货主与仓库](warehouse-order-flows.md#匹配档案)。仅列提货单位时另核库存货主。单头同时保留原文与系统全称。

```json
{"request":"{\"operation\":\"searchOwners\",\"keyword\":\"示例货主\"}"}
```

- `searchOwners` 查已审核可选货主。`keyword` 匹配全称、简称、编码、助记码。只查原全称或指定条件，`none` 就停，请员工核对名称，不自行缩词。同条件包括在途请求均不重复。
- `candidates` 唯一全称或编码精确命中可带入。模糊命中即使一条仍按原序供选。`hasMore` 提示缩词，新条件重编号。“货主2”按刚显示的完整编码用 `searchOwners` 单传 `ownerCode` 复核，不能同时传 `keyword`。一致后将系统全称填 `header.company`，编码填 `companyCode`。
- 无可用结果或“都不是”请补简称、关键词或编码。拒绝、参数错误、超时、不可用、回包异常立即停止，不改参重试。旧版仅 `resolve` 时传 `company`，核 `companyStatus` 和档案，不借用其他客商名录。
- `resolve` 传 `warehouse`，核 `warehouseStatus`。`none/multiple` 先请员工核对全名或区分项。仅明确要列可见库点时按权限分页查 `wms.personProfile` 的 `WAREHOUSES`，每页须成功且顶层布尔 `scopeVerified=true`，缺标志或身份不符立即停。选择复核后填 `header.warehouse` 与 `warehouseCode`。

## 库存

核当前启用的 `stockType`。明细发货（配货）、现货发货查现货，汇总发货查汇总库存。原单方式唯一对应启用项才带入。无字典且类别未定时请核页面，多项待选。其他类别按来源流程。

`matchStock` 传 `stockType`、`warehouseCode`、`companyCode` 和原序 `lines`。已有排除项才传 `existingStockKeys`。同一货主、仓库和库存类型按原行序整批提交，勿逐行调用。单次最多 50 行，超限可分组初查，整单另核。普通库存查询与物资编码不能替代专用匹配。

- 行含 `rowId`、`name`、`spec`，按原文补 `grade`、`origin`。`quantity` 非负、`weight` 大于零，用十进制字符串并带 `quantityUnit`、`weightUnit`。缺失不填零。`weightReview`、`quantityReview`、`batchReview` 等待核项须先解决，不能直接删标志。
- 纸单批次号 `entryBatch` 对应 `GOODS_ENTRYBATCHOLD`，汇总批号 `summaryBatch` 对应 `SUMGOODS_BATCH`。入库批号含义不清时按原列名和值确认。区分无列、未读清、卷号及合同号。
- 有指定卷号时核对当前 orderSchema。仅当声明 `coilField=coil` 且为现货或明细发货时，在匹配和预检的原行都带 `coil`，逐字符核对返回的 `GOODS_CODESTR2`，保留前导零。质量异议、指定卷号无法验证、汇总库存指定卷号都转待核。无权或无合格候选不等于库存为零。
- 更正卷批号、货主、仓库、品规、件重或单位后清掉失效选项、游标、旧预检和授权。重新匹配整单，按批次累计复核，不复用旧编号。
- `stock_matched` 只代表查询完成。核对 `rows` 与原行一一对应，检查货主、仓库、物资、批号、单位、扣除前行用量后的可供量及原单其他条件。`matched` 将 `stock.STOCK_KEY` 写入本行 `stockKey`。缺行、重复、不可用或余量不足只标记受影响行，不推断零库存。
- `multiple` 按行编号 `candidates`，列原始入库与汇总批号、差异字段、可供数重及单位，批号重复或缺失时展示完整库存标识。每页至多 5 条。`hasMore` 时仅该行传 `afterStockKey=nextStockKey`，移除该行 `stockKey`，保留全部行和顺序。编号接续，续页一条仍需选。空页、重复页或游标未前进立即停，保留已核候选，不判唯一。
- “第3行选2”按当时编号取完整键。批号或尾号须唯一，未查全不凭尾号选。移除游标，带全部行重做匹配，累计核同库存多行需求。条件变化重列受影响行，失效或不足时清除失效选择，按行说明原因。

## 预检与保存

整单 1–50 行齐备，用 `previewOrder` 传 `stockType`、`companyCode`、`warehouseCode`、`header`、`lines`。超限保留全单，不擅拆。行含已核 `stockKey` 和重量单位，正数量的计数单位与库存一致。

`header` 含 `paperNo` 纸质提单号、`billDate`、`company`、`warehouse`。`sourceNo` 仅填原件明确的来源单号。不要把纸单号重复填入。`acceptCompany` 对应本项目收货单位，须按当前表单核实角色，不拿提货人、运输公司或库存货主代填。OCR 给出的 `EXT_BILLCODE`、`DATAS_ACCEPTCORPNAME` 仅为候选，回看原文标签。业务日期用 yyyy-MM-dd。仅在本次能力 `billTimeSupported` 严格为布尔 true 时，预检另传 `header.billTime`，保留 HH:mm:ss，HH:mm 补 :00。当日无时间由服务端预检带出，按本次 businessDate 核实，其他允许日期缺时间先问。旧入口无法承载明确时间就停在草稿。未指定 `validUntil` 时核默认值，不把业务时间代入有效期。有效期不能早于提单日期或当前业务日。

有 `pickupHeaderInputs`、`pickupLineInputs` 时，按本次能力核对单头和行字段。原稿保留页码和修订记录，定位信息留在本地。若要求带司机、车牌、合同号、加工或其他业务条件而当前入口未承接，或返回 `reason=unmapped`，指出具体未带入项，保留全稿交页面核实。不能删除要求、挪到无关字段或换入口重试。仅员工明确撤回该要求后重新核对。预检单头按当前映射核原纸单号、来源号、收货单位、有效期和发货方式。

收到预检结果后按[保存与回查](receipt.md)处理。
