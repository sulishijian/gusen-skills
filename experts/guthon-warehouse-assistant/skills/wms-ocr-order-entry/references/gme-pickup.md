# 客户提单

[核实入口](warehouse-order-flows.md#gme)后用 `operationBillType`，现有客户提单为 `OFORECAST`。内层对象序列化一次放在 `request`。每行固定唯一 `rowId`，关联原单行与文件、页码，跨页同号需区分。沿用人工核对结果，档案与选货已齐可直接预检。

## 档案

[独立匹配货主与仓库](warehouse-order-flows.md#匹配档案)。仅列提货单位时另核库存货主。单头同时保留原文与系统全称。

```json
{"request":"{\"operation\":\"searchOwners\",\"keyword\":\"示例货主\"}"}
```

- `searchOwners` 查已审核可选货主。`keyword` 匹配全称、简称、编码、助记码。先查原全称或指定条件，只有 `none` 且原文有明确字号时补查字号一次。同条件包括在途请求均不重复。
- `candidates` 唯一全称或编码精确命中可带入。模糊命中即使一条仍按原序供选。`hasMore` 提示缩词，新条件重编号。“货主2”按刚显示的完整编码用 `searchOwners` 单传 `ownerCode` 复核，不能同时传 `keyword`。一致后将系统全称填 `header.company`，编码填 `companyCode`。
- 无可用结果或“都不是”请补简称、关键词或编码。拒绝、超时、不可用、回包异常停止。仅明确参数类型错误可按签名修正后重查一次。旧版仅 `resolve` 时传 `company`，核 `companyStatus` 和档案，不借用其他客商名录。
- `resolve` 传 `warehouse`，核 `warehouseStatus`。`none/multiple` 可按页查 `wms.personProfile` 的 `WAREHOUSES`，按库点专名及所属单位区分。选择复核后填 `header.warehouse` 与 `warehouseCode`。

## 库存

核当前启用的 `stockType`。明细发货（配货）、现货发货查现货，汇总发货查汇总库存。原单方式唯一对应启用项才带入。无字典且类别未定时请核页面，多项待选。其他类别按来源流程。

`matchStock` 传 `stockType`、`warehouseCode`、`companyCode` 和原序 `lines`。已有排除项才传 `existingStockKeys`。单次最多 50 行，超限可分组初查，整单另核。普通库存查询与物资编码不能替代专用匹配。

- 行含 `rowId`、`name`、`spec`，按原文补 `grade`、`origin`。`quantity` 非负、`weight` 大于零，用十进制字符串并带 `quantityUnit`、`weightUnit`。缺失不填零。`weightReview`、`quantityReview`、`batchReview` 等待核项须先解决，不能直接删标志。
- 纸单批次号 `entryBatch` 对应 `GOODS_ENTRYBATCHOLD`，汇总批号 `summaryBatch` 对应 `SUMGOODS_BATCH`。入库批号含义不清时按原列名和值确认。区分无列、未读清、卷号及合同号。
- `stock_matched` 只代表查询完成。核对 `rows` 与原行一一对应，检查货主、仓库、物资、批号、单位、扣除前行用量后的可供量及原单其他条件。`matched` 将 `stock.STOCK_KEY` 写入本行 `stockKey`。缺行、重复、不可用或余量不足只标记受影响行，不推断零库存。
- `multiple` 按行编号 `candidates`，列原始入库与汇总批号、差异字段、可供数重及单位，批号重复或缺失时展示完整库存标识。每页至多 5 条。`hasMore` 时仅该行传 `afterStockKey=nextStockKey`，移除该行 `stockKey`，保留全部行和顺序。编号接续，续页一条仍需选，空页保留先前候选。
- “第3行选2”按当时编号取完整键。批号或尾号须唯一，未查全不凭尾号选。移除游标，带全部行重做匹配，累计核同库存多行需求。条件变化重列受影响行，失效或不足时清除失效选择，按行说明原因。

## 预检与保存

整单 1–50 行齐备，用 `previewOrder` 传 `stockType`、`companyCode`、`warehouseCode`、`header`、`lines`。超限保留全单，不擅拆。行含已核 `stockKey` 和重量单位，正数量的计数单位与库存一致。

`header` 含 `paperNo` 纸质提单号、`billDate`、`company`、`warehouse`。有来源单号填 `sourceNo`，提货单位填 `acceptCompany`。`EXT_BILLCODE` 仅为候选，核标签。日期 yyyy-MM-dd，未指定 `validUntil` 时核默认值。收到预检结果后按[保存与回查](receipt.md)处理。
