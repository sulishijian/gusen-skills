---
name: wms-pickup-stock-check
description: 将客户提单的图片、PDF、文本或系统明细与 GME 库存逐行核对，按行翻页选批并复核累计可供量。只交付核对结果，不建单、占库或发货。
---

# 客户提单核库存

GME 客户提单的类型为 `OFORECAST`。使用 `wms.orderEntry` 核对档案和库存，仅调用 `resolve`、`searchOwners`、`matchStock`。内层对象序列化一次作为顶层字符串 `request`，不传附件和识别任务号。仅在旧项目缺少该工具时使用 `wms.imageOrderEntry` 明确支持的相应操作。权限不足或调用失败时不改用旧入口。其他项目核实本项目约定。

## 整理提单

- 有完整系统单号时，用包内 `wms-report-query` 定位客户提单并取齐物资行，保留系统明细标识。查单类型取自可见目录或候选的单据类型编码，不能套用识图工具的 `OFORECAST`。同号未选定、明细未取齐时说明缺口。已有提单可能已占库，已提或未提量另查执行记录。
- 直接使用员工提供的明细和已校正的行。只有附件、OCR 文本或连写品名需要解析时，按[原单解析](references/attachments.md)处理。
- 每张单按原顺序分配唯一的数字字符串 `rowId`，从 `"1"` 开始。保留页码、原行和原文，补录、翻页和选批时行号不变。分开数量与重量、合同号与卷号、原始入库批号与汇总批号，保留前导零。缺值、毛净重未选、跨行合计或单位冲突的行单列待核。

## 确认货主、仓库和发货方式

1. 用 `resolve` 的 `company`、`warehouse` 查档案，分别核实 `companyStatus`、`warehouseStatus` 及系统全称和编码。只有提货单位时，请员工指定库存货主。
2. 若未唯一匹配，保留已确认的一方。支持 `searchOwners` 时用 `keyword` 查货主，选定后单独用 `ownerCode` 复核。仓库可用 `wms.personProfile` 的 `WAREHOUSES` 模式分页查可见库点。模糊或多个候选分开编号，请员工选定，保留完整编码。
3. `stockType` 取本项目已启用且原单明确或员工选定的类别。GME 传 `明细发货` 或 `现货发货` 查现货，传 `汇总发货` 查汇总库存。纸单“批次号”用 `entryBatch` 对应原始入库批号，“汇总批号”用 `summaryBatch`。含义不明时先核实原列。

## 匹配并按行选批

用 `operation=matchStock` 传 `stockType`、`companyCode`、`warehouseCode`、`lines`。仅在草稿明确排除已有库存时传 `existingStockKeys`。行内传 `rowId`、`name`、`spec`、`quantity`、`weight`、`weightUnit`，按原单补 `quantityUnit`、`grade`、`origin`、`entryBatch`、`summaryBatch`。数量和重量传十进制字符串，重量须大于零。按原顺序提交信息齐全的行，单次最多 50 行。超过时分组初查，同一库存跨组累计复核前不下整单结论。

顶层 `stock_matched` 仅表示查询完成。将 `rows` 按 `rowId` 对回原单，缺行、重号和未匹配行保留待核。

- **matched** 记录 `stock.STOCK_KEY`，核对计数单位、重量单位、卷号和员工指定条件。只有取得可比系统字段才能确认。多行使用同一库存时，将累计需求分别与 `stock.GOODS_SUPPLYNUM`（可供数）、`stock.GOODS_SUPPLYWEIGHT`（可供重量）核对，避免重复相加库存原值。
- **multiple** 将该行 `candidates` 独立编号，列批号、可供量、单位等差异，保留编号对应的完整 `stockKey`。候选可供量已扣前面匹配行的用量。若 `hasMore` 为真，下一页只给该行传 `afterStockKey=nextStockKey`，保留原条件、全部行与顺序，编号接续。游标缺失或不前进时停止翻页。
- **选定后** 可直接用该行已展示的编号选中候选。只报尾号且有歧义或未展示项时请指定编号。移除分页条件，给对应行填完整 `stockKey`，带所有可匹配行按原顺序重查，复核累计需求。选择失效或余量不足时，指出原行，清掉失效选择后重列候选。更换货主、仓库或物资条件后重查受影响行及共用库存的行。
- **其他状态** 区分单位缺失或不符、单行余量不足、累计不足、无符合项、权限不足及查询失败。缺少专用入口时可按 `wms-stock-query` 提供可见库存线索，保留选批待核状态。

先列原单号、货主、仓库，按原顺序列「原单行｜品名规格及批号｜需求及单位｜系统候选或批次｜核对结果」。注明已核行数、待核行数和待补字段。流程到此结束。
