# 清单核号与续查

限同项目、账号、机构、查询及权限。清单只核单头。日期、仓库、货主、状态等范围限定须保留。入口不能满足时先改用支持全部条件的获准报表，否则说明缺口。清单总数不能代替目标总数。拒绝访问即停。仅单头可见时可回答单头问题，不能转查明细。需要物资行时仅对有明细权限的已选目标取 DETAIL。

## 多单号 FIND_MANY

仅在 BILLS/SCHEMA 返回 `findMany.operation=FIND_MANY` 时使用。每批 1–100 个完整单号字符串，按原值精确去重，保留大小写、前导零及所有原行映射。指定单种时必须带 `billtypeCode`，优先使用当前编码。仅在系统支持精确全称且已核唯一时直接传名称。否则先用 BILLS/CATALOG 按该名称筛选，唯一匹配且允许按单号查询才取码。实参示例

```json
{"pageId":"BILLS","operation":"FIND_MANY","filters":"{\"billCodes\":[\"0001\",\"0002\"],\"billtypeCode\":\"示例类型\"}","pageNo":"1","pageSize":"100"}
```

按 `items` 的 `BILL_CODE`、`BILL_TYPE_CODE` 对回原行，不按数组位置。整批共用 `pagination`，默认每页 100 条。核对 `totalCount` 和 `hasMore`，跨页同号多条待选。取齐前不判缺。PARTIAL 即使未列出不可查的类型也只报可见候选，不依据覆盖信息推断受限业务。覆盖范围变化时停止合并。覆盖不全不换 BATCH 逐号探查。

## 单类型 LIST

核对指定仓库时使用支持的 warehouseCode，必要时连同 orgCode 一起传。每页 appliedFilters 必须与原筛选完全相同。逐行核对 WAREHOUSE_CODE 和已选的 ORG_CODE，缺列、错库或换机构均停止汇总。不要把这些条件放进 FIND_MANY 或 DETAIL。

仅用已核实的起止日期、类型与日期口径。业务日期用 `BILL_DATE`，系统日期可投影到同名列或返回 `SYSTEM_DATE`。两列并存须在系统日期口径下一致。核对实际使用的原日期字段、返回列及字段可见范围。日期隐藏、缺失、越界或 `DATE_BASIS` 矛盾时停止完整性判断。

## 本地核对

以下脚本供维护人员离线验证，员工核号不执行脚本、不写文件。规划批次用 [plan_batch.py](../scripts/plan_batch.py)，核对回包用 [match_list.py](../scripts/match_list.py)。离线规划单种核号只传已核的 `billtypeCode` 编码、原序 `billCodes` 和 SCHEMA 原样返回的 `findMany`。只校验第一轮参数，后续按分页续查。其他批次传 `batch` 与 `requests`，或按同单种传 `batch`、`billCodes`、`billtypeCode`、`operation`（FIND 或 DETAIL）。

核对时传本批原序 `billCodes`（可重复）、实际请求的 `filters` 字符串与原始 `pages`。指定单种时另传已核 `billtypeCode` 编码，检查筛选没有丢失或更换单种。按类型、批次分开核对，保留页内顺序。例如

```json
{"billCodes":["0008","0017","0008"],"filters":"{\"billtypeCode\":\"示例入库\",\"startDate\":\"2026-12-01\",\"endDate\":\"2026-12-07\"}","pages":[{"code":"OK","mode":"LIST","dateBasis":"BILL_DATE","dateField":"示例日期","pagination":{"pageNo":1,"pageSize":100,"totalCount":1,"hasMore":false},"items":[{"BILL_TYPE_CODE":"示例入库","BILL_CODE":"0008","BILL_DATE":"2026-12-02"}]}]}
```

第 1、3 行对应第 1 页第 1 行，只计一张。第 2 行仅本范围未命中。按页行取获准的所问字段。缺页时按“下一组页码”原条件、原页大小续查后再核。相同页重送可复用。内容冲突、总数漂移、重复单头、提前空页或覆盖不全时仅保留可证候选。

清单各页及其权限信息须属于同一身份和范围。整页被限制为仅单头时，同批较早页也不再据此展开明细。单行独有的限制只约束对应单号。切换账号、机构或权限版本后废弃旧结果。

## 本地范围核验

- 清单可附本地 `scope`，明细续查必须提供。除 project、account、org、epoch 外，仅在本轮有依据时补充连接、人员与岗位（connection、member、department、role）、入口（pageId、menuId、variant）、版本（schemaVersion、permissionVersion）及字段（visibleFields、hiddenFields）。字段按名称集合比对，顺序变化不算换权限。
- 这些是本地核对信息，不是新增的 MCP 参数。不要改写原始回包，不要自行填“已核实”。旧连接没有扩展信息时沿用原协议，外部仍须核对身份和权限。看不到明细、授权范围未核实或前后两页的字段权限不同，停止受影响单据，其他已核实单据照常回答。
- 指定仓库或机构的 LIST 必须逐页校验 `appliedFilters`。普通 LIST、FIND_MANY 和 DETAIL 不要求接口额外回显筛选。已有回显就要与请求逐项一致，续页不能丢失。操作机构与单头的业务机构分开核实，不用其中一项替代另一项。
- 保留 `scope`、`permissions`、`coverage` 和 `pagination` 中的限制。仅字段标识核对可兼容大小写和下划线写法，例如 `detailId` 和 `DETAIL_ID`。同一字段有矛盾值或映射不唯一就停。单号、货主和仓库编码按原文比较。缺页声明与页数矛盾时先核实范围，不凭 `hasMore=false` 下结论。

## 多张单据明细续查

只用于当前任务里已有明细权限、同一类型或无需限类型的完整单号。按下列规则在当前对话核对，离线回归可用 [resume_details.py](../scripts/resume_details.py)。

1. 输入包含 `scope`、`query`、`rounds`。scope 用本轮已核实的 project、account、org、epoch 四个非空字符串。epoch 须覆盖连接、版本、岗位和权限变化，不存令牌。query 沿用 plan_batch 的 batch、billCodes、`operation=DETAIL` 和已确认的共同 billtypeCode。保留原查询，筛选或身份有变即停。
2. 首次 `rounds=[]`，只把“续查”数组里的每个对象作为一次 `wms.queryReportByPage` 调用的参数。每轮按发送顺序把原始 BATCH 回包组成 responses，连同本轮重新核实的 scope 作为一个对象追加到 rounds，按相同规则核对。批内按 index 核对，不能按返回位置猜。若一个批次缺失、序号重复或越界，暂停该轮，核实后只补缺口。原查询不可替换。逐项核对返回的操作、页码、页大小及明细所属单头，动态扩展字段同样受本次可见列限制。
3. 例如 50 张单有 47 张已齐、1 张无权、1 张同号、1 张还剩两页，下轮只发最后一张的两页。仅 E_BATCH_ITEM_FAILED 原页最多补一次。无权立即停止，重号先选定。页码、总数、单头、DETAIL_ID 或权限异常的单据不计合计。按“逐行”的原序号回填，重复单号只计一次，零行单独保留。只有在“续查”为空且所需范围全部核实时才能报完整合计。
4. 已拿到某张单的第一页，续页却说未命中时，该单标为待核，停止重试。可以答“这张单的明细没查全”，不能报为无此单或零行。

BATCH 顶层仅 `code=PARTIAL` 时，按序号逐项核对，保留独立成功项。顶层或嵌套权限信息另有覆盖不全、不可查类型、可见与已查类型数不符等信号时，受影响的整批暂停，不能据此报已取齐。
