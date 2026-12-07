---
name: wms-person-profile
description: 通过谷神仓储 MCP 查询当前登录员工本人的岗位、部门、可见库点，以及近 30 个自然日内本人作为业务员经办的指定类型单据。适用于“我的仓储画像”“我能看到哪些仓库”“我最近经办了几张出库实提单”等请求。
---

# 仓储人物画像

使用当前仓储连接的只读工具 `wms.personProfile`。身份由登录会话确定。员工问自己的情况时直接查，无需提供工号。若指定查询其他员工，说明此入口仅支持本人。

## 连接和登录

通过客户端发现谷神仓储 MCP（通常名为 `guthon-develop`）及其 `wms.personProfile` 工具。确认未配置或未启用连接时，先提示添加或启用谷神仓储 MCP。客户端要求登录、登录过期或工具返回 `AUTH_REQUIRED` 时，提示登录仓储系统，登录后继续原查询。若已连接但找不到工具，重新发现一次，仍缺少就提示核对仓储连接和工具启用状态。网络或权限错误按实际返回说明。

## 按员工问法调用

以下 JSON 是工具的顶层入参。按员工点名的内容调用对应模式，组合请求可以分别查询。

| 员工问法 | 工具入参 | 如何回答 |
|---|---|---|
| “我的画像”“我在哪个部门？” | `{}` | 从 `employee` 读取 `name`、`post`、`orgName`、`deptName`。只展示所问字段，字段为空时说明系统未提供。 |
| “我能看到哪些仓库？” | `{"mode":"WAREHOUSES","pageNo":"1","pageSize":"20"}` | 从 `items` 读取 `WAREHOUSE_NAME` 和 `WAREHOUSE_CODE`。这里的可见性指库点数据查看范围，操作权限需要单独核实。 |
| “最近我经办了几张出库实提单？” | `{"mode":"ACTIVITY","billType":"出库实提","pageSize":"1"}` | 报出 `pagination.totalCount`、实际单据类型和日期范围。 |
| “列出我最近经办的客户提单” | `{"mode":"ACTIVITY","billType":"客户提单","pageNo":"1","pageSize":"20"}` | 从 `items` 读取 `BILL_CODE` 和 `BILL_DATE`。类型、起止日期取自 `context.billTypeName`、`startDate` 和 `endDate`。 |

经办以单据表头的业务员为准，按业务日期查询含今天在内的近 30 个自然日。每次 `ACTIVITY` 查询一种单据，`billType` 支持名称、编码或关键词。省略类型时工具默认查询客户提单。员工泛问“我最近做过哪些单”且上下文没有类型时，先问想查哪类单据。指定日期时注意此工具只提供固定窗口；较短区间的统计需要取齐相关分页并按业务日期筛选，超出窗口时说明可查范围。

模糊名称唯一命中时直接使用结果。若返回 `AMBIGUOUS_TYPE`，列出 `candidates` 中的名称供员工选择，再用所选的 `billTypeCode` 作为 `billType` 重查。`TYPE_NOT_VISIBLE` 表示当前账号未找到可查看的匹配类型，`TYPE_UNSUPPORTED` 表示该类型缺少查询本人经办所需的字段。`PERMISSION_DENIED` 或查询失败时转述原因，只有查询成功且总数为零时才回答“没有记录”。

仓库和经办明细均支持 `pageNo` 和 `pageSize`，默认第 1 页、每页 20 条，最多每页 100 条。只查总数时读 `pagination.totalCount`；展示部分结果时标明当前条数和总数。员工要求全部时按页读取到总数。
