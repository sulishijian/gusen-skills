---
name: wms-person-profile
description: 查谷神仓储当前员工本人的岗位、部门、可见仓库或近 30 个自然日作为业务员经办的单据。
---

# 本人画像

“我办的、我经手的”限定本人经办。“我能看到的”按当前查看范围。“轮到我审的”另查获准的待办，不能用本人经办记录代替。只说“我的单子”且上下文不清，问“想看你办过的，还是等你处理的？”

`wms.personProfile` 只读，按所选项目当前会话确定身份，不传他人工号。换人、换岗或项目、账号、机构、权限变化后停用旧画像、库点清单、经办记录及其结论，按当前身份重新查询。岗位名称不授予明细或操作权限。组合问题分开请求，分别说明成功项与缺口。

| 所问范围 | 顶层参数与输出 |
|---|---|
| 岗位、部门 | `{}` 取 `employee` 的 `name/post/orgName/deptName`，只报所问项，空值标未提供 |
| 可见库点 | `{"mode":"WAREHOUSES","pageNo":"1","pageSize":"100"}` 读 `WAREHOUSE_NAME/WAREHOUSE_CODE`，可见不授予操作权限 |
| 本人经办 | `{"mode":"ACTIVITY","billType":"客户提单","pageSize":"1"}` 按单头业务员查，整个窗口张数读 `pagination.totalCount`。明细或短区间每页最多 100，读 `items` 中 `BILL_CODE/BILL_DATE` |

核库点时取齐当前条件下的 `WAREHOUSES` 分页，按完整 `WAREHOUSE_CODE` 去重。名称精确对应唯一编码才可用于后续筛选。同名多码只给必要区分项，缺页不判缺，未定位不扩大查询或断言库点不存在。只问数量不列名称和编码。

仅有汇总权限时只给系统已授权的汇总，不读明细来计算短区间或倒推单据、人员。导出系统数据另核当前授权。以下类型和时间规则仅适用于 `ACTIVITY`。

每次一种类型。名称、编码或关键词均可。泛问先补类型，避免误用默认客户提单。`AMBIGUOUS_TYPE` 列 `candidates` 名称和编码，选定后用 `billTypeCode` 传 `billType`。`TYPE_NOT_VISIBLE` 当前不可见，`TYPE_UNSUPPORTED` 缺经办所需字段。

核 `context.billTypeName/startDate/endDate`，含今天近 30 日。短区间有明细权才取齐后按业务日含首尾筛选。超窗只报交集与未覆盖日期。`pageNo/pageSize` 用正整数字符串，默认 1、20。全量按原条件续页，重复、提前空页、总数变化或失败停止并报覆盖，完整成功才报零。

谷神仓储 MCP 已连接但缺工具时重新发现一次。按实际提示配置、启用或核权限。`AUTH_REQUIRED` 或登录过期请在客户端登录后继续，`PERMISSION_DENIED` 或网络异常如实说明。
