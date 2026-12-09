---
name: wms-pickup-stock-check
description: 用客户提单图片、PDF、已识别文本或者已选系统单据的明细逐行核对 GME 库存、批次、数量和重量，支持候选翻页、按行选批与累计可供量复核。
---

# 客户提单核库存

使用员工当前连接的 `wms.imageOrderEntry`。各操作的内层对象序列化一次，放入顶层字符串参数 `request`；仅 submit 另有顶层 `file`。下文是内层字段。当前 GME 客户提单类型为 `OFORECAST`。其他项目按实际工具能力处理。

## 取得同一张提单的原始行

- 已有 Markdown、员工贴出的明细或本轮 OCR 结果，直接复用。Markdown 传 `{ "operation": "parseRows", "markdown": "原文" }`。已有系统完整单号时先用 wms-report-query 取该客户提单的物资行，保留系统明细标识。已有单据可能占用库存；库存核对结果描述当前可供口径，已提或未提数量另查执行记录。
- 图片可直接读清时按原件逐行提取。需要云识别时，仅处理员工允许发给 SoMark 的本次附件。JPG、PNG、WebP 不超过 5 MB 可用 submit，内层传 operation 和 fileName，顶层 file 传原始 Base64。上传返回 ticket 后，只用 query 加同一 ticket 轮询，成功取 documentRows.rows 和 markdown；需要表头时用 extract 加同一 ticket。不确定提交是否受理时保留现场，有 ticket 继续查询。
- PDF 先取已有文本；扫描 PDF 或其他受支持的图片可按包内 wms-oxr 的限制和外发条件识别，成功取 Markdown 再 parseRows。手工校正和已解析行随重试保留。
- 每行固定一个顺序 rowId，用数字字符串，从 "1" 开始，另记原页、原行和原文。连写描述可用 extractLines，每批最多 10 个带 rowId、description 的对象，按 rowId 合回。核对原表的品名、规格、材质、产地、数量、重量和各自单位。数量与重量使用十进制字符串；保留批号前导零。重量缺失、毛净重待选、跨行总量或单位冲突时标待核对。合同号、卷号、入库批号如含义不同须分别保留。

## 确认匹配范围

用 resolve 的内层字段 company、warehouse 匹配货主和仓库，按 companyStatus、warehouseStatus 以及返回的档案全称和编码核对。票面明确的货主与提货单位分别保留。只写了提货单位时请员工指定库存货主。多个或模糊候选让员工选；可用当前项目支持的 searchOwners 按 keyword 查货主、按 ownerCode 复核选择。仓库需要更多候选时可用当前连接的 wms.personProfile（WAREHOUSES）按页查可见库点。编码使用系统原值。

按单上明确的方式或员工选定且项目启用的业务类别使用 stockType。明细发货、现货发货查现货，汇总发货查汇总库存。业务类别不明时只问缺的条件。纸单“批次号”在 GME 提单按原始入库批号 entryBatch 匹配，明确的“汇总批号”走 summaryBatch。其他批次或卷号标签按实际定义核实。

## 整单匹配与选批

内层用 `operation=matchStock`，传 stockType、companyCode、warehouseCode、lines；已有草稿明确排除的库存键才传 existingStockKeys。每行传 rowId、name、spec、quantity、weight、weightUnit，按原单补 quantityUnit、grade、origin、entryBatch、summaryBatch。GME 当前要求数值形式的数量及大于零的重量；缺失就保留待核，单独完成信息齐全的行。当前单次上限 50 行；超过时分组仅作初查，同一库存跨组累计可供量需整单复核后才给结论。

读取返回的 rows，逐行看 status。顶层 stock_matched 只说明此次查询完成。

- matched：记录 stock.STOCK_KEY，核对所有员工指定的条件、计数单位及卷号等关键标识。接口未覆盖的条件只有取得可比的系统字段后才能确认；列明可供数量或重量及其单位。
- multiple：每行独立编号候选，列实际批号和可供量等区别。hasMore 为真时，对该行传 afterStockKey=nextStockKey，保留原查询条件和全部行顺序，编号接续。员工选中后取已展示候选的完整 stockKey，移除分页条件，带所有可匹配行按原顺序再次 matchStock，核对重复用到同一库存的累计需求。若失效或不足，重列该行。
- 其他行状态按返回原因逐行处理。没有候选只表示在所查货主、仓库、物资属性和可供条件下无符合项。权限不足、单位缺失和余量不足分别说明。没有专用匹配入口时仍可按 wms-stock-query 列可见库存线索，未能核实选货和可供量的行保留待核对。

答复先列原单号、货主、仓库，再按原顺序列“原单行｜品名规格及批号｜需求及单位｜系统候选或批次｜核对结果”。报出已核对行数与待核行数，只问影响待核行的字段。此次核对结束于查询结果，不触发建单、占库或发货。
