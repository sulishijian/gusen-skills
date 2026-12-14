# 业务环节和系统能力

## GME

使用当前项目实际能力。只整理草稿时按原单或模板保留未映射字段。需录入时先核实页面、必填项、系统生成值及来源约束。查询目录和可见库点均不授予新增权限。

- 已确认当前项目类型编码，直接查 `orderSchema`。未知时在支持动态目录的连接用下例。浏览全部省略 `keyword`，按 `pagination` 逐页取齐所需范围，重复页、失败或异常空页停止并报告覆盖。
- `catalog_ready` 从 `items` 选 `billTypeName` 和 `billTypeCode`。同名列编码和环节待选。以选中编码作为 `billType` 再查，不把旧工具说明列举的类型当白名单。

```json
{"request":"{\"operation\":\"orderSchema\",\"keyword\":\"过户\",\"pageNo\":\"1\",\"pageSize\":\"100\"}"}
```

```json
{"request":"{\"operation\":\"orderSchema\",\"billType\":\"示例类型编码\"}"}
```

- `schema_ready` 按 `headerFields`、`lineFields` 映射，后续操作使用返回的 `operationBillType`。分别核实 `previewOrder`、`saveOrder` 为真和当前工具对应操作。`ocrEnabled` 只涉及识别。当前只有客户提单有已验证的保存流程。新类型可核字段，不套用客户提单流程。
- `unsupported_type`、`schema_unavailable`、`denied` 区分未接入、配置不可用、无权限。只保留员工当前可用的草稿，拒绝即停，不切换旧入口。旧版无动态目录时按当前项目已核实编码查配置。无 `orderSchema` 时仅客户提单可用明确支持的专用操作。`checkOrderPermission` 返回 `allowed` 也须整单预检和授权。

## 来源与实绩

区分纸单号、合同号、来源单号和 WMS 单号。按单号、货主、仓库、供应商及来源行查重。分批核本次凭据、累计和剩余额度，已占来源不重复扣。核业务日期、有效期和提货方式，过期注明。下列编码只举原 GME 示例。

| 环节 | 核对依据 |
|---|---|
| 预报、收货通知、入库 BT1020 | 区分货主、送货单位、收货仓。预计、送货与实收分列。签收或过磅核短溢、批次及库位，新入库无需匹配现货。关联通知核 ENTRYINF_BILLCODE、ENTRYINF_BILLBATCH、ENTRYINF_BILLTYPE |
| 客户提单 BT1022、发货通知、实提 BT1024 | 区分库存货主和提货单位。分列需求、通知、实发。按实发凭据或员工确认值核实提，核 SBILL_BILLCODE、SBILL_BILLBATCH、SBILL_BILLTYPE |
| 过户预报、代理、正式过户 BT1034 | 核原货主 COMPANY_CODE 到新货主 TRANSFER_COMPANY、过户依据、仓库、日期。按原仓批次核冻结、占用及可转部分，同批多行累计。纯货权转移不生成实物出入库 |

只有预计量则实绩待核。环节或角色冲突时保留原文并确认。

## 匹配档案

按准确编码和全称核商品、供应商、货主及仓库，结合规格和单位。可用字号、简称、分库名找候选，排除仅地区或通称相似者。相同条件同一单只查一次。货主与仓库独立编号，列系统全称、完整编码及区别，保留已确认一方。按刚显示的编号或编码复核，档案变化重列。无可靠候选或“都不是”只问该方简称或编码。失败保留草稿。
