---
name: wms-person-profile
description: 查谷神仓储当前员工本人的岗位、部门、可见仓库或近 30 个自然日作为业务员经办的单据。
---

# 本人画像

`wms.personProfile` 只读，按所选项目当前会话确定身份，不传他人工号。换项目、账号或机构重查。组合问题分开请求，分别说明成功项与缺口。

| 所问范围 | 顶层参数与输出 |
|---|---|
| 岗位、部门 | `{}` 取 `employee` 的 `name/post/orgName/deptName`，只报所问项，空值标未提供 |
| 可见库点 | `{"mode":"WAREHOUSES","pageNo":"1","pageSize":"100"}` 读 `WAREHOUSE_NAME/WAREHOUSE_CODE`，可见不授予操作权限 |
| 本人经办 | `{"mode":"ACTIVITY","billType":"客户提单","pageSize":"1"}` 按单头业务员查，整个窗口张数读 `pagination.totalCount`。明细或短区间每页最多 100，读 `items` 中 `BILL_CODE/BILL_DATE` |

每次一种类型。名称、编码或关键词均可。泛问先补类型，避免误用默认客户提单。`AMBIGUOUS_TYPE` 列 `candidates` 名称和编码，选定后用 `billTypeCode` 传 `billType`。`TYPE_NOT_VISIBLE` 当前不可见，`TYPE_UNSUPPORTED` 缺经办所需字段。

核 `context.billTypeName/startDate/endDate`，含今天近 30 日。短区间取齐后按业务日含首尾筛选。超窗只报交集与未覆盖日期。`pageNo/pageSize` 用正整数字符串，默认 1、20。全量按原条件续页，重复、提前空页、总数变化或失败停止并报覆盖，完整成功才报零。

谷神仓储 MCP 已连接但缺工具时重新发现一次。按实际提示配置、启用或核权限。`AUTH_REQUIRED` 或登录过期请在客户端登录后继续，`PERMISSION_DENIED` 或网络异常如实说明。
