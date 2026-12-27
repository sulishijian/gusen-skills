---
name: wms-batch-query
description: 同一仓储项目批量查多个完整单号、一次取同一报表的多页或合并待续查的明细页。按当前连接能力安排只读查询，逐项标出结果与缺口。
---

# 批量查单与续页

保留每个原行、完整单号（含大小写和前导零）及已确认类型。同号不同类型分查，相同条件只查一次，按原序回填。只查员工可见范围。字段见 `wms-report-query`。

合批和续页前核对页面、菜单、业务变体、机构、岗位、权限版本及当前可见字段。入口不同或字段权限不同的请求分开规划。范围未核实、筛选未生效、明细受限、`REPORT_SCOPE_UNAVAILABLE` 或 `E_REPORT_SCOPE` 时，只说该范围暂时无法核实，不能据此报缺单、零行或零张。

## 选择最少的只读请求

- 仅复用当前身份、岗位、权限与范围均未改变的完整单头。只问总张数用 SUM，分日周月张数用 TREND，整段取数。仓库条件须由当前类型和接口明确支持，按 `wms-report-query` 保留全部限定并核对 appliedFilters。指定货主、经办人、审核状态、件重时改用能完整筛选的获准报表。
- `wms.queryReportByPage` 支持 BILLS 才取一次 `pageId=BILLS, operation=SCHEMA`，本轮限同项目、账号、机构和连接版本复用。**多个完整单号查单头**，仅当 `findMany.operation=FIND_MANY` 时优先用 BILLS/FIND_MANY，按[清单核号与续查](references/list-check.md)处理。限定日期、仓库或货主且批查不支持时，优先用能保留全部限定的获准报表，不移除条件查询。
- 仅当 SCHEMA 的 `batch` 明示下述协议时用 BATCH 合并待查单号、混合请求和已知后续页。需独立分页或没有 FIND_MANY 时，把支持的 FIND 合并一批，各项保留原类型，后端按相容条件分组。只有原生页时按实际 Schema 查询。权限拒绝即停该范围，不换入口重试。
- 无批量能力时，先查获准报表是否支持多单号。已知类型与日期范围且仅需单头，按成本选 LIST（第一页可取 100 条）或 FIND。无可靠范围直接 FIND，禁止猜日期或扩大范围。清单不能证明明细。

## BATCH 参数

外层 `pageId=BATCH`、`operation=BATCH`。将下例整体序列化一次放入顶层 `filters`，子项 `filters` 保留对象。

```json
{"requests":[{"pageId":"BILLS","operation":"FIND","filters":{"billCode":"00017"}},{"pageId":"BILLS","operation":"DETAIL","filters":{"billCode":"00018"}}]}
```

- 只组 BILLS 的 FIND、DETAIL、LIST、SUM 或已核字段的原生 REPORT、QUERY。若 `batch.billOperations` 含 TREND 且粒度受支持，可把不同类型的 TREND 放在同一批。仓库和机构编码仅在 `batch.warehouseCode`、`batch.orgCode` 及该类型对应筛选均受支持时传。禁元数据、写入、嵌套批次。类型用 `billtypeCode`。
- 各项独立 pageNo、pageSize，默认 1、10。最多 50 项，单项最多 100 条，页大小合计不超过 1000，外层 filters 不超过 96000 个 UTF-16 单元。遵守服务端更小限额。50 单明细优先合为一批，默认大小 51 项分 50＋1，页大小 100 的 12 页分 10＋2。
- 在技能目录运行 [plan_batch.py](scripts/plan_batch.py)（`python -B scripts/plan_batch.py 输入.json`）。传当前 `batch` 和 `billCodes` 字符串数组，可选 `operation`（默认 FIND 或指定 DETAIL）及共同 `billtypeCode`。混查或续页改传 `batch` 和 `requests`。仅发送各批 `arguments`。无脚本时按相同协议组装。单号与筛选只在内存或本次私有临时文件中处理，用后清理。

## 核对与继续

多单号同一条件查明细时，用 [resume_details.py](scripts/resume_details.py) [核对回包并只补缺页](references/list-check.md)。可见单头未必可见明细。仅单头、拒绝或身份变化时停止该范围，禁止重查已完成项。

脚本按首次出现顺序合并页面、操作、完整筛选、有效页码和页大小都相同的请求。保留大小写、前导零和数组顺序。先核对批内 `items[].index`（从 1 开始）、类型、单号和页码，缺项、重复索引、越界或错单留待核。

1. 有重复时，每批的 `sourceIndices[index - 1]` 列出该项在整份输入中的所有原行号（从 1 开始），成功或缺口均逐行回填，不再加 `offset`。无重复时仍按 `offset + index` 回填。只按唯一请求续查。逐项读 `result`，整批 PARTIAL 保留成功项，子项 PARTIAL 核对 coverage。FIND 多条或 DETAIL 返回 E_BILL_NOT_UNIQUE 时用 FIND 按候选页大小续查，选定后取明细。
2. 单据和趋势看 `pagination`、候选看 `candidatePagination`、报表看顶层分页。候选也占本项额度，不能按本页只有一行判唯一。无 hasMore 时比较页码乘页大小与 totalCount。只续未查页。TREND 的 totalCount 只核周期数，张数用 BILL_COUNT。页重复、不前进、提前空页或总数变化时停该项合计，标明缺口。
3. 中断或预算将尽时，内部记下缺页、原行号和续查位置，只答已核结果和未核实的范围。仅在本任务同连接、版本、项目、账号、机构、筛选及页大小下续查，否则按当前权限重新开始。
4. 按实际单头去重，区分已定位、待选和未核实，不能把单头定位当成明细已取齐。问总数只给数量和必要的缺口。问“逐张查、哪些、分别怎样”按原序给所问结果，同一状态可合并列号。区分零行、未配置、无权、部分覆盖与失败，不展示分页过程或内部参数。
