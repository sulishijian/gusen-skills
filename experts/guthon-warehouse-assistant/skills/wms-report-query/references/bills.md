# 查询仓储单据

使用 `wms.queryReportByPage`，传 `pageId="BILLS"`。需要核实当前能力时用 `operation="SCHEMA"` 查看 `examples`。下表列出序列化前的 `filters`。注意目录返回的 `billTypeCode` 与请求中的 `billtypeCode` 大小写不同。

| operation | filters 内层字段 | 结果 |
|---|---|---|
| `CATALOG` | 可用 `billtypeCode` 传编码或名称关键词 | `items` 中用 `billTypeCode`、`billTypeName` 选类型，用 `searchByDate`、`searchByCode` 确认支持的查询方式 |
| `LIST` | `billtypeCode`、`startDate`、`endDate`，日期为 `yyyy-MM-dd`，含首尾两天 | `items` 是单据列表，`pagination.totalCount` 为总张数 |
| `SUM` | 与 `LIST` 相同 | `billCount` 仅表示张数 |
| `FIND` | `billCode` 必填，`billtypeCode` 可选 | `items` 是同号单头候选 |
| `DETAIL` | 与 `FIND` 相同 | `bill` 是单头，`items` 是分页物资行 |

以下为清单示例，实际查询用目录返回的类型编码。

```json
{
  "pageId": "BILLS",
  "operation": "LIST",
  "filters": "{\"billtypeCode\":\"示例类型编码\",\"startDate\":\"2026-12-01\",\"endDate\":\"2026-12-07\"}",
  "pageNo": "1",
  "pageSize": "20"
}
```

目录、清单与明细按 `pagination.hasMore` 和员工所需范围翻页。列单或统计时注明 `dateBasis` 和 `dateField`。`BILL_DATE` 表示业务日期，`SYSTEM_DATE` 表示系统日期。旧版列表可读行内 `DATE_BASIS`。零张也要注明口径，未提供时如实说明。

## 同号候选与明细分页

完整单号原样传递，保留前导零。类型未知可先只传单号，切勿借用其他工具的操作类型作为单据编码。从列表或候选继续查详情时，使用所选行的 `BILL_TYPE_CODE` 和 `BILL_CODE` 分别填入 `billtypeCode` 和 `billCode`。

- `FIND` 命中多条或 `DETAIL` 返回 `E_BILL_NOT_UNIQUE` 时，展示候选类型、机构和仓库，请员工选择。前者读 `items` 和 `pagination`，后者读 `candidates` 和 `candidatePagination`。
- 候选 `hasMore=true` 且要看下一页时，仍用同一连接的 `BILLS/FIND`，保留原 `filters` 和候选页大小，按候选页码加一。选定类型查物资行时改用 `DETAIL`，从明细第 1 页开始。同类型仍有多条时说明无法仅凭单号和类型定位，不任选一张。
- `E_BILL_NOT_FOUND` 表示当前可查范围未找到，提示核对完整单号及类型。`DETAIL_NOT_CONFIGURED` 时可报告已定位的单头，说明该类型未接入物资明细。

## 补全业务名称

机构、仓库和货主优先展示系统名称，纯数字或零开头的名称按原文保留。区分货主、提货单位、原货主和新货主。员工要核对编码时用“名称（编码）”。

按完整单号已定位单头但缺少所需名称时，只补查员工需要的字段。可用当前可见的档案入口按档案类型和准确编码核对，或用已确认的单据类型找对应业务报表。按[报表查询](reports.md)核对业务单号筛选项和名称列，以原单号查询并逐行验证本单号完全相等。原始单号、关联单号或其他业务阶段的单号不能代替本单号。同号来源多个时再核对类型、机构和仓库编码。

只把确认属于同一单据且一致的名称提到单头。不同物资行的仓库或货主有差异时随行展示。分页结果注明已核对范围，名称无法确认时保留编码并标注“名称未查到”。
