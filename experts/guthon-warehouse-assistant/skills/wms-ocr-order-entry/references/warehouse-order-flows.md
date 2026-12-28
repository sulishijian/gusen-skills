# 业务环节和系统能力

## 按本次表单选单

只整理草稿时保留原文和未映射项。做单按当前项目、账号、机构、岗位及数据范围核实权限。查得到目录或库点不代表有新增权。手工数据直接核对，图片先整单核稿。已有本次匹配的表单直接使用。

- 当前项目支持 `wms.smartOrderEntry` 时先用它查 `orderSchema`。已知本次确切编码可直接传 `billType`。否则按名称检索，完整业务名且工具支持精确匹配时可加 `autoSelect` 为 `exact`。浏览全部省略 `keyword`。
- `schema_ready` 直接核对本次名称、实际 billType 和入口，要求 protocol 为 WMS_FORM1、canDraft 为 true 且有 version。匹配就复用该表单，不再查一次。`ambiguous` 且有 variants 时，只用本次可见业务名澄清，确定后带原 variant 取表单，无法区分时停下。
- `catalog_ready` 仅提供候选。按 `pagination` 取齐所需范围。漏页、失败或异常空页不能判定唯一。根据 `items` 的 billTypeName、billTypeCode、来源和环节选定后才带 billType 查表单。同名或模糊匹配先问业务区别，不要求员工报编码。以下为两种独立请求。

```json
{"request":"{\"operation\":\"orderSchema\",\"keyword\":\"过户\",\"pageNo\":\"1\",\"pageSize\":\"100\"}"}
```

```json
{"request":"{\"operation\":\"orderSchema\",\"billType\":\"示例类型编码\"}"}
```

## 选择办理入口

- 先按[办理方式](entry-methods.md)判断是否需要专用入口。表单的 `methodGuide` 是线索，`mode=draft` 只限制通用表单。需要专用操作时先核当前方式的独立能力与权限，不先填通用字段，不把拒绝当成可改走其他入口的信号。以下 FIELD_ID 和 checkDraft 只用于动态表单。

- 动态表单按 headerFields、lineFields 和 sections 分区，将当前可见、可编辑的 FIELD_ID 与文本值填入 header、lines 和 sections 对应的行。保留原行号、前导零和单位。按 required、hasDefault、choices 和来源核实，只问当前最关键的一项。隐藏、系统生成或只读项不问不传。不能猜联动或默认值。
- 有真实输入且当前表单开放 `checkDraft` 时，用原 billType、version、选定的 variant（有则必带）和本次完整草稿核对一次。没填的区域省略，不能整段照搬表单定义。仅单头有值的内层示例为 `{"operation":"checkDraft","billType":"示例类型","version":"示例版本","variant":"示例入口","header":{"MODE":"示例方式"}}`。有附加行时形如 `{"sections":{"Extra":[{"REF":"0007"}]}}`，只用本表单实际区域和字段标识。已有明细不得因本次只补单头而丢失。
- 按 `needs_review` 的 first 核对本次可见、可编辑的区域、原行和缺项。空稿或只提示“录入内容”时回到本次表单，优先问尚缺的必填联动项。无明确必填时，可先问有无对应的可见来源凭据，不把选填项说成必填。员工问下一步就只答一句，例如“在哪个仓库办？”不能再发空请求凑答案。`draft_checked` 只是字段核对。仅当 mode 为 native，previewOrder、saveOrder、orderStatus 均为 true，没有待核字段、条件和权限问题，且本单无需专用流程时，可用同份完整草稿调用 `previewOrder`。动态入口 mode 为 draft 时只核草稿。
- 预检前选定唯一办理入口。落实库存的客户提单用 `wms.orderEntry` 独立核实本单类型、权限和选批，按该服务的 operationBillType 办理。按通知等常规来源收发时用 `wms.warehouseFlowEntry` 的 FLOW1 核实 billType、stage、来源及权限。stageHint 只作提示。待配提单、直接选现货、汇总、外部来源或草稿行操作分别核实本次专用方式。专用规则不完整、类型或来源不符、无法承载当前必填项或关键联动时只交付草稿。不能用通用保存替代专用校验。
- 仅明确旧项目未接入动态工具时，才从 `wms.orderEntry` 查原目录和配置。旧版无动态目录时用本次已核实的编码。旧项目连此工具也未接入时，才可由 `wms.imageOrderEntry` 承担它明确支持的原操作。若无 orderSchema，只可使用已明确支持的客户提单专用操作。旧配置按原协议核对，列名、数据类型、ocrEnabled 或 checkOrderPermission 的 allowed 均不能证明可保存。
- 各专用或旧入口独立核实新增权限、预检、保存和回查能力。没有预检权限不调用预检，没有保存或回查能力不保存。
- `denied` 即停。`unsupported_type`、`schema_unavailable`、权限不明或校验失败只保留授权范围内的草稿，不换入口尝试。`schema_changed` 重新取表单，清除失效的默认值、选项和授权。已尝试保存且结果未知时只按原回执回查，不重新选单。

## GME

选货提单在本项目示例中按[专用入口规则](#选择办理入口)核实本次 operationBillType，不能把示例编码带到其他项目。下表仅举例说明来源与实绩。区分纸单号、合同号、来源单号和 WMS 单号。按单号、货主、仓库、供应商及来源行查重。分批核本次凭据、累计和剩余额度，已占来源不重复扣。

| 环节 | 核对依据 |
|---|---|
| 预报、收货通知、入库 BT1020 | 区分货主、送货单位、收货仓。预计、送货与实收分列。签收或过磅核短溢、批次及库位，新入库无需匹配现货。关联通知核 ENTRYINF_BILLCODE、ENTRYINF_BILLBATCH、ENTRYINF_BILLTYPE |
| 客户提单 BT1022、发货通知、实提 BT1024 | 区分库存货主和提货单位。分列需求、通知、实发。按实发凭据或员工确认值核实提，核 SBILL_BILLCODE、SBILL_BILLBATCH、SBILL_BILLTYPE |
| 过户预报、代理、正式过户 BT1034 | 核原货主 COMPANY_CODE 到新货主 TRANSFER_COMPANY、过户依据、仓库、日期。按原仓批次核冻结、占用及可转部分，同批多行累计。纯货权转移不生成实物出入库 |

只有预计量则实绩待核。预报量、已收和未收分开说，发货通知不能证明已实提或车辆已离场。按当前项目业务日核实收、实提日期，未来日期先问实际发生日。当前单种、直接上游环节或来源类型相互矛盾时停下核对，不套用相反方向的来源。凭据号与系统单号相同先核原件和项目规则，不能自动改号。

## 匹配档案

按准确编码和全称核商品、供应商、货主及仓库，结合规格和单位。可用字号、简称、分库名找候选，排除仅地区或通称相似者。相同条件同一单只查一次。货主与仓库独立编号，列系统全称、完整编码及区别，保留已确认一方。按刚显示的编号或编码复核，档案变化重列。无可靠候选或“都不是”只问该方简称或编码。失败保留草稿。
