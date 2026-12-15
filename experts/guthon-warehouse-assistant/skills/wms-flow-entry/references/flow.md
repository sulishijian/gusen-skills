# 收发专用流程（FLOW1）

仅在当前业务匹配下方专用协议时使用。其他单据按[动态表单](dynamic.md)核对。表中字段只供这个接口使用。当前表单若新增了接口无法承载的必填项、关键值或特殊联动，保留草稿，转原页面核实。可用[本地预查](../scripts/check_draft.py)核对 FLOW1 参数，不能据此认定已获预检或保存权限。

核对结果中的 `question` 仅提示一项仍需员工提供的信息。`issues` 的行序用于程序定位，提问按原始页码和行号。仅在数字行号唯一且对应原行时沿用问题中的行号。看到“本次列表第几行”或跨页重号时，先对回原件，不能拿局部行序当原单行号。缺货主编码、仓库编码时先匹配已获准的档案。空问题不能当作核对通过。

批次和卷号只差英文字母大小写时按重复处理，前导零仍须保留。混合单位分开合计，数量或重量超出接口精度时保留原数并标明待核。只有 `draft_checked` 才能继续检查专用预检条件。不得因有合计就提交。私有笔记 note 仅留在草稿，不得传给专用接口。

员工修改未提交的明细时，可按[本地输入](dynamic.md)把 scope、schemaScope、本次 FLOW1 的 schema 和原草稿 draft 放在同一对象，另加 `edit`，例如 `{"rowId":"02","field":"spec","before":"1.2","value":"1.5"}`。draft 只含 stage、header、lines。只匹配原始行标识，“02”和“2”不可互换。改来源、批次或行标识须重新定位来源，不用改单元格的方式替换。修改后核对整单，原确认失效，保存前须重新预检。此输入仅供本地核对，不传 MCP。

只使用当前项目元数据确认的 `wms.warehouseFlowEntry`。应用层原名、身份、项目或连接不清就停。唯一顶层参数为字符串 request，内层对象序列化一次。以下均为虚构格式，不得照用示例编号。

| 环节 | stage | 直接上游 | 额外要求 |
|---|---|---|---|
| 入库预报 | FORECAST | 无 | 不传上游字段。物料档案需唯一匹配 |
| 收货通知 | RECEIVING | 入库预报 | 单头 entryType 为 预报入库、complete 为字符串 0 |
| 入库 | ENTER | 收货通知 | 单头 entryType 为 收货入库、complete 为字符串 0。每行填写 sourceQuantity 和 sourceWeight，为确认核销数重。按库点要求补 zone、location，按品名要求补 layer |
| 发货（出库通知） | OCONSIGN | 客户提单 | 按普通现货提单明细选批，核在库及可用量 |
| 出库实提 | OWNEROUT | 发货（出库通知） | 核实本次实际提货及凭据，不能直接套用通知数重 |

1. 先查能力。例如 `{"request":"{\"operation\":\"orderSchema\",\"stage\":\"RECEIVING\"}"}`。仅接受 status 为 schema_ready、protocol 为 FLOW1、stage 一致。当前编码以 billType 为准，来源看 sourceType。previewOrder、saveOrder、orderStatus 各为布尔 true 才能办理相应动作。预检关闭时预检调用零次，保存或回查关闭时保存调用零次。没有权限只说明当前不能办理，不泄露受限信息。
2. 需要匹配档案时，内层传 `{"operation":"resolve","stage":"ENTER","company":"示例货主","warehouse":"示例仓库"}`，可另传 companyCode 精确核货主。只用本轮可见且核实的全称及编码。候选不唯一时请本人选择，未找到不得用其他项目替代。
3. 预检内层对象如下。数值均为不带单位的字符串。明细 1 到 50 行，按原行号核算。整单一个货主、一个库点、一个直接来源、同一套单位。每次分批必须有自己真实且唯一的业务凭据号 paperNo，将写在备注中。它与上游系统号、合同号、销售提单号、钢卷号分别核实。没有独立凭据号不能自编。

```json
{
  "operation":"previewOrder","stage":"ENTER",
  "header":{"paperNo":"DEMO-01","billDate":"2026-12-14","company":"示例货主","warehouse":"示例仓库","companyCode":"001","warehouseCode":"002","sourceNo":"DEMO-SH-01","entryType":"收货入库","complete":"0","evidence":"过磅单"},
  "lines":[{"rowId":"01","sourceBatch":"0001","product":"热轧卷","material":"Q235B","spec":"5.5*1500","origin":"示例厂","quantity":"1","quantityUnit":"卷","weight":"9.95","weightUnit":"吨","metering":"磅计","coil":"DEMO-C01","sourceQuantity":"1","sourceWeight":"10"}]
}
```

- 每行保留原始 `rowId` 文本与页码、行号的对应关系，保留前导零。专用入口的行标识最多 40 个 UTF-16 单元，不能截短或按回包顺序重排。入库预报、收货通知、入库的数量和入库核销数量均须为正整数，重量独立核对。实收、核销分别核对可用余额，不得用其中一个补另一个。
- 只有实绩环节传 evidence，入库用“过磅单”“签收单”或“员工确认实绩”，出库实提还可用“实提凭据”。必须真的有此依据。日期按真实业务日，实绩不取未来日期。
- 核对上游单和逐行状态。作废、已完成、手动完成或 PDA 已在办的来源不能仅凭正余额引用。发货按当前实物码单合计，实提还需扣除已执行和拣货占用。不能拿其他提单的锁定量作本单可用量。
- 除预报外，必须传 header.sourceNo 和每行 sourceBatch，标识上游系统单号和批次。coil 有卷号时填写。不要传空占位、无关字段、表名、按钮、成本、身份、整张源单或图片。不能以可见的汇总反推无权查看的明细。特殊业务如混堆配码、代理、PDA 作业中、直出或以发代验等，未获明确支持就留给原业务页面。
- 返回 previewed 只代表预检，保存前把返回的 header、lines、总数重、凭据落备注和业务影响向员工说清。回执绑定本人本项目本机构本部门和环节。预检约 30 分钟有效。
- 逐行以 `lines[].coil` 为最终卷号。按原始 rowId 精确匹配 `sourceCoilRows` 数组，向员工注明对应行的卷号由来源带出。它不是列表位置。与原稿冲突、对应不明时停下核对。若返回 `carNoMasked`，只按原样显示脱敏车号，例如“车号 ***08”。短号只显示“***”，没有则省略，不反推、不补全。上述两个返回字段不写入下一次请求。
- 来源带出的卷号也参加整单查重。同卷多行或按卷计数出现非整数时，预检返回 `review_required`，先问是否分切、分批、重复录入或计量单位有误。不能自动合并、取整、改单位、删卷号或直接保存。
- 确认后内层只传 `{"operation":"saveOrder","stage":"ENTER","orderToken":"原预检令牌","confirm":"YES"}`。回查只传 `{"operation":"orderStatus","stage":"ENTER","orderToken":"原预检令牌"}`。一单一回执，禁止跨环节、账户、项目或部门借用。
- 仅 saved、detailsVerified 为 true 且有对应 bill.BILL_CODE 时报告已保存。核验包括来源类型、原单号与批次，入库另核核销数重，发货和实提另核实物码单。历史凭据只允许回查当前权限下的原号。返回 review_required 且 detailsVerified 为 false 时，有可见原号就说“已有单号，明细待核，请勿重开”，无权查看则不报号。不得从当前库存倒推原明细或重建回执。
- save_unknown 若带已核明细和单号，说明“单据已核实，来源占用待确认”，仅以原回执查状态。其余 save_unknown、超时、尝试保存后只查到 previewed 或 expired 一律待核实。原回执无法核实就交授权人员核查。禁止重发、换号、解锁、绕过校验或尝试其他工具。
