---
name: tms-bill-query
description: 物流单据查找、按日期列单和查看物资或车辆明细。员工问订单、运单、派车单、装运单的状态、单号、客户或车牌时使用。
---

# 物流查单

仅调用本项目的 `tms.logisticsExpert`。新请求先用 `{"mode":"SCHEMA"}` 读取可见目录。模式、类型和筛选码均用大写，参数值为字符串。未用字段省略，完整编号按文本保留大小写、标点和前导零。

| billType | 业务含义 | 日期与 partyName | DETAIL 的一行 |
|---|---|---|---|
| ORDER | 订单 | 订单日期、委托单位 | 订单物资行，含计划时点及委派、派车、装卸回写量 |
| WAYBILL | 运单 | 运单日期、委托单位 | 承运明细，含承运单位和数量、重量 |
| DISPATCH | 派车单 | 派车时间、承运单位 | 车辆明细，含车牌、路线、计划量与装卸回写量 |
| SHIPMENT | 装运单 | 装运登记时间、承运单位 | 物资装卸行，含实际填写的装车、卸车时间和量 |

## 参数和核对

- 已知类型和完整单号时用 `{"mode":"FIND","billType":"ORDER","billCode":"DEMO-0001"}`。核实返回的 `BILL_CODE` 和 `billType`。多个单号按类型及原始文本去重，按提问次序逐一回填。找不到就标未查到，不换类型试搜。
- 问货物、车次或实际装卸日期时，核实 `canDetail=true` 后把 FIND 换成 DETAIL，保留单号和类型，加 `pageNo`、`pageSize`。主表有单而本次明细为空，只能说明明细未查到。不要把单头量按行重复累加。
- 日期清单可传 `{"mode":"LIST","billType":"DISPATCH","startDate":"2026-11-01","endDate":"2026-11-02","pageNo":"1","pageSize":"50"}`。含起止日，超过 93 天拆成连续且不重叠的窗口。可加目录中的一项 `filter`、精确全称 `partyName`，仅 `canVehicle=true` 时可加完整 `vehicleCode`。车牌过滤返回整张相关单，复核车辆明细时仍需逐行匹配车牌。
- 限定条件不受支持时，先说明缺口。不能默默去掉条件改查全量。工具不支持模糊单号、定位、任意字段查询或按司机检索。根据用户给定的有限单据集合，可以在其可见明细中逐条核对。

## 分页和状态

LIST、DETAIL、TRACE 都从第 1 页开始，每页 1 至 100 条。要全量时逐页核实 `pagination.pageNo/pageSize/totalCount/hasMore` 和本页实际行数。按单据类型加单号区分主表，明细再加 `LINE_ID`。条数或排序变动、重复键、空页仍有下一页时停止合计并说明未查全。缺项、查询失败和零记录分别报告。

先读 `DOCUMENT_STATE` 的单据、提交和审核，再看 `PROGRESS` 中各节点。订单、运单、派车的 `DATA_BILLSTATE` 为 0 新增、1 生效、-1 作废。查生效用 `EFFECTIVE`，已审用 `APPROVED`。提交、审核与运输履约分开判断。`DATA_SUBMITSTATE` 的 0、1 分别为未提交、已提交。`DATA_AUDIT` 的 0、1、2、-1 分别为待审、已审、在审、弃审。状态为空或代码不明写“待核实”。已审核不能推出已经装车，关闭不能推出已经卸完。

问剩余可委派的订单时，按 `PENDING_ASSIGN` 列单。只有 `DETAIL` 返回 `PENDING_ASSIGN=1` 的物资行才纳入核对，用 `PENDING_NUM` 和 `PENDING_WEIGHT` 读当前余量。对不上时用 `tms-business-review` 核对单头、可见物资行和回写。
