# 只读匹配与选批

优先 `wms.orderEntry`，仅旧项目缺该工具时用 `wms.imageOrderEntry` 已声明的操作。只用只读的 `orderSchema`、`resolve`、`searchOwners`、`matchStock`。对象序列化一次放入顶层字符串 `request`，不传附件或识别任务号。按项目配置取编码。拒绝、超时或失败时保留进度，不换入口。

## 货主和仓库

- `searchOwners` 传 `keyword`。全称或编码唯一精确命中才直接带入。模糊命中即使仅一项也请员工选择，再单传 `ownerCode` 复核。只有 `resolve` 时传 `company` 核对 `companyStatus`。
- `resolve` 传 `warehouse` 核对全称、编码与 `warehouseStatus`。多库点按机构、库点名或编码独立编号，可用 `wms.personProfile` 的 WAREHOUSES 分页核实。保留已定的一方。
- `stockType` 取原件明确对应且已启用的方式。区分现货与汇总。按项目映射原始入库批号 `entryBatch` 和汇总批号 `summaryBatch`，卷号、合同号、码单号另列。同列歧义一次问清。

## 逐行选批

指定钢卷时先核对当前客户提单的 `orderSchema`。只有声明 `coilField` 为 `coil`，且发货方式为现货发货或明细发货时，按原样将卷号放在本行 `coil`，保留前导零和大小写。翻页、选批、重查和转做单时保留此条件。核对 `stock.GOODS_CODESTR2` 与原卷号完全一致。同规格、同批次或仅一个候选都不能代替指定卷号。汇总发货、旧服务缺能力、未返回卷号或卷号不符时保留待核，不能去掉卷号改查后判定可配。

`matchStock` 传 `stockType`、`companyCode`、`warehouseCode` 及原序 `lines`。仅明确排除库存时传 `existingStockKeys`。逐行带 `rowId`、`name`、`spec`、十进制字符串 `quantity`（非负）和 `weight`（正数）、`weightUnit`。按原件补 `quantityUnit`、`grade`、`origin`、`entryBatch`、`summaryBatch`。缺值待核。按当前上限（如 50 行）分组，跨组保留原行映射、复核累计需求。

| 行状态 | 核实方法 |
|---|---|
| `matched` | 核对 `stock.STOCK_KEY`、批号、物资属性、计数与重量单位及指定条件。现货和明细发货还需返回 `GOODS_QUALITYFLAG`，按当前服务仅 0 或明确的空值可继续。质量异议或状态未知的行待核。每键只取一次原可供 `GOODS_SUPPLYNUM`、`GOODS_SUPPLYWEIGHT`。 |
| `multiple` | 按行编号映射完整 `stockKey`，列批号、规格、产地等差别。`availableQuantity`、`availableWeight` 已扣前面匹配行，勿重复扣。 |
| `capacity_short` | 未找到一批同时满足件重。两批各 6 吨、需求 10 吨，只能说单批不足。 |
| `insufficient` | 前行扣减后累计不足，列相关行和依据。 |
| 其他 | 区分批号未找到、物资不符、单位不符、草稿已含、权限拒绝及查询失败，保留未知状态。 |

- `hasMore` 为真只给目标行传 `afterStockKey=nextStockKey` 并移除该行 `stockKey`，带全部行和原条件重查。编号接续，续页仅一条也需选择。游标缺失、重复或不前进时停止。按上次展示映射“第 3 行选 2”，尾号有歧义或候选未展全时请明确编号。
- 选定后写回完整 `stockKey`，移除分页参数。失效时清除选择并重列候选。换货主、仓库或发货方式时整单清空旧候选与选批。
- 更正品名、材质、规格、产地、卷号、批号、件重或单位时保留原行号和有效原单条件，清除该行旧选择、游标、编号与结果。“第 2 行改成 1.5，再选 2”中的旧编号失效，重列后再选。每次选择或更正后按原序重查全部可匹配行，重算原批、新批共用需求和后续候选，不拼旧回包。

## 复算同一库存的累计需求

限同一项目、账号、机构、库存类型、货主、仓库和时点。输入完整原单 `lines`、同一行号体系的最新 `rows` 和顶层 `stockType`、`companyCode`、`warehouseCode`。每行 `rowId` 唯一，保留 1 至 64 个 UTF-16 单元的原始字符串，不能截断。在本技能目录运行 [check_capacity.py](../scripts/check_capacity.py)（`python -B scripts/check_capacity.py 输入.json`）。旧数据缺发货方式时仅作件重试算。缺页、缺范围信息或指定条件未核时不能报整单可配。

将本次核实的项目、账号、会员、部门和岗位分别放入 `scope` 的 `project/account/member/department/role`，原样保留本次回包的权限与状态标记。范围已失效、只许看汇总、明细被拒绝或读取失败时，即使原行仍是 `matched`，也要停止复算。

当前草稿已有的库存键放入顶层 `existingStockKeys` 数组，不能再次计入可供。换批后若 `matched` 或 `insufficient` 仍带原库存键，原批、新批一起待核。明确指定的相同卷号指向不同库存时，即使按件计数，也要先核对货主、产地和码单。按重量发货且件数为零时，原单写明的计数单位仍须与库存相符。

先看“整单件重”。问差哪些，按“缺口清单”的原行合并报缺的件数、重量及单位，另按“待核原因”只问影响选批的条件。清单为空仍要看待核行。明细看“已匹配行复算”，差额为可供减需求。重号或多余回包先整理行号。缺数、物资不符或缺回包单行待核。同键余额、单位、物资或快照冲突整组待核，独立库存照算。

“同批待核行”未核清只报已匹配小计。仅全部关联待核行均已选该键、回包为 `insufficient` 且件重、单位、物资条件核实时，另列“含待核行的缺口试算”。如两行各 4 件、可供 7 件，第 2 行累计不足，本批试算缺 1 件，仍需重选。漏行、选批未定或证据不足时不推算。
