---
name: wms-batch-query
description: 同一仓储项目批量查多个完整单号、一次取同一报表的多页或合并待续查的明细页。按当前连接能力安排只读查询，逐项标出结果与缺口。
---

# 批量查单与续页

保留每个原行、完整单号（含大小写和前导零）及已确认类型。同号不同类型分查，相同条件只查一次，按原序回填。只查员工可见范围。字段见 `wms-report-query`。

## 选择最少的只读请求

- 仅复用当前身份、岗位、权限与范围均未改变的完整单头。按时段、货主或仓库汇总优先用能覆盖全部条件的报表。只问张数且筛选齐全时用 SUM。需要物资行才取目标单 DETAIL。
- `wms.queryReportByPage` 支持 BILLS 才取一次 `pageId=BILLS, operation=SCHEMA`，本轮限同项目、账号、机构和连接版本复用。**多个完整单号查单头**，仅当 `findMany.operation=FIND_MANY` 时优先用 BILLS/FIND_MANY，按[清单核号与续查](references/list-check.md)处理。限定日期、仓库或货主且批查不支持时，优先用能保留全部限定的获准报表，不移除条件查询。
- 仅当 SCHEMA 的 `batch` 明示下述协议时用 BATCH 合并待查单号、混合请求和已知后续页。只有原生页时按实际 Schema 查询。权限拒绝即停该范围，不换入口重试。
- 无批量能力时，先查获准报表是否支持多单号。已知类型与日期范围且仅需单头，按成本选 LIST（第一页可取 100 条）或 FIND。无可靠范围直接 FIND，禁止猜日期或扩大范围。清单不能证明明细。

## BATCH 参数

外层 `pageId=BATCH`、`operation=BATCH`。将下例整体序列化一次放入顶层 `filters`，子项 `filters` 保留对象。

```json
{"requests":[{"pageId":"BILLS","operation":"FIND","filters":{"billCode":"00017"}},{"pageId":"BILLS","operation":"DETAIL","filters":{"billCode":"00018"}}]}
```

- 仅 BILLS 的 FIND、DETAIL、LIST、SUM 和已核字段的原生 REPORT、QUERY。禁元数据、写入、嵌套批次。类型用 `billtypeCode`。各项独立 `pageNo`、`pageSize`，默认 1、10。每批最多 50 项、单页 ≤100 条、页大小合计 ≤1000、外层 filters ≤96000 个 UTF-16 单元。服务端更小限额优先。默认大小 51 项分 50＋1，页大小 100 的 12 页分 10＋2。
- 在技能目录运行 [plan_batch.py](scripts/plan_batch.py)（`python -B scripts/plan_batch.py 输入.json`）。传当前 `batch` 和 `billCodes` 字符串数组，可选 `operation`（默认 FIND 或指定 DETAIL）及共同 `billtypeCode`。混查或续页改传 `batch` 和 `requests`。仅发送各批 `arguments`。无脚本时按相同协议组装。单号与筛选只在内存或本次私有临时文件中处理，用后清理。

## 核对与继续

1. 批内按 `offset` 加 `items[].index`（从 1 开始）对回请求，核对类型、单号、页码。缺项、重号、越界、错单留待核。逐项读 `result`，整批 PARTIAL 保留成功项，子项 PARTIAL 核对 coverage。FIND 多条或 DETAIL 返回 E_BILL_NOT_UNIQUE 时用 FIND 按候选页大小续查，选定后取明细。
2. 单据看 `pagination`、候选看 `candidatePagination`、报表看顶层分页。无 hasMore 时比较页码乘页大小与 totalCount。只续未查页。页重复、不前进、提前空页或总数变化时停该项合计，标明缺口。
3. 中断或预算将尽时交付进度和缺失页码、原行号。仅在本任务同连接、版本、项目、账号、机构、筛选及页大小下续查，否则按当前权限重新开始。
4. 先报按实际单头去重的已定位、待选和未核实单数，再按原序列结果。单头已定位与明细已取齐分列。区分零行、未配置、无权、部分覆盖与失败。省略内部参数。
