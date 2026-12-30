# 保存与回查

保存与回查只用原项目、账号、机构、部门、入口、业务类型和该操作的原回执。先核实岗位与当前权限。换岗、换人或拒绝后不使用旧令牌，不复述旧回执。只问状态时不重新选单、预检或保存。令牌不得展示给员工。

**只预检**时给出结果、关键差异和未保存状态即停。单笔无差异只回“预检通过，未保存。”，不复述业务明细。不能传 confirm，不能应用草稿、保存、提交或审批。行操作的 `line_previewed` 只表示明细预检。另行获准应用时也只能生成本人临时草稿，`line_applied` 不代表单据已保存、已配货出库或已完成移库。新稿仍需完整单据预检和独立授权。

“点保存还在转圈，再点一遍？”先说明别重复点。请求还在处理中就等待返回。超时后有原回执、当前有权且员工要查时才查原状态，不能通过再保存来确认。有“只说怎么办、别操作”时只给建议。同一操作本轮只读回查一次。回查不明、缺有效回执或核对权限不足就停，请有权人员复核，不重开。

1. 仅整单预检返回 `previewed` 且本次回执完整表示整单预检通过。逐项核对本次单头、明细、默认值、来源和差异。支持业务时间时核实预检回显的 `header.billTime` 与原件及员工指定时间。回显缺失、不符或精度丢失先停。按原回执固定时间，不能在保存时重算。向员工展示本单内容和库存、费用、来源回写等实际影响。必须等员工看完这次预检后单独确认保存。预检前的“选这个并保存”不授权写入。改资料、选批、目标或表单后，先重新核对、预检和确认。
2. 只在原入口支持保存和回查、权限有效且本次预检仍有效时，用原令牌调用对应操作一次。按原协议传参，内层对象序列化一次放进 `request`。不同入口的令牌、类型和参数不能混用。

| 原入口 | 保存与只读回查 |
|---|---|
| 动态表单 WMS_FORM1 | 保存只传 operation 为 saveOrder、原 billType、orderToken 和 confirm 为 YES。回查只传 operation 为 orderStatus、原 billType 和 orderToken。 |
| 收发 FLOW1 | 保存和回查用原 stage 及 orderToken，operation 分别为 saveOrder 和 orderStatus。只有保存带 confirm 为 YES。 |
| 选货提单或旧入口 | 用原 orderToken 和约定的业务类型。新服务 orderSchema 中 confirmRequired 为 true 时，saveOrder 必带 confirm 为 YES，orderStatus 不带确认。旧服务按已核实参数调用，同样必须先取得本次预检后的确认。 |
| previewStock / previewLink | operation 分别为 saveStock / saveLink，回查为 stockStatus / linkStatus。均带原 billType、version、原 variant（如有）和 orderToken。仅保存带 confirm 为 YES。 |
| previewLine | 仅在预检后针对本次行变化单独确认，才可用 applyLine。回查用 lineStatus。均带原 billType、version、原 variant（如有）和 actionToken。仅应用时带 confirm 为 YES。 |

- 收到 `confirmation_required` 时停止，不补发确认，不把拒绝理解为同意。回执已核实单号但核销、码单、行内容或锁状态待核时，明确列出差异和单号，提示别重开。
- 超时、断连或 `save_unknown` 只用表中对应的只读操作回查。`expired` 或回查仍是 `previewed` 不能证明未写入。尝试过保存且未能确认结果时说“保存结果待核实，请勿重复提交。”原回执无法核实则交授权人员复核。不换工具、重发或重建。仅确定未用过的过期预检可重新预检并再次确认。
- 保存只交原令牌与该入口约定参数。更正不能随保存夹带。`reason=not_submitted` 仅说明这一次登记没有发起原生保存，仍要核实是否存在其他请求或已有原单。确认无重复后才可重新预检并取得新确认。旧版预检若失效且从未尝试保存，再做一次完整预检。旧回执只能确认单号时明确说“单号已查到，明细待核，请勿重开”。
- 同一张单换行序、换入口或改表头显示名都不代表新业务。已保存后状态变化只报单号和当前状态，来源占用未解时先回查原回执。
- 动态、FLOW1 和选货提单仅 `saved`、`detailsVerified=true` 且有对应单号才报已保存。动态和收发入口核对 `bill.BILL_CODE`，选货提单按原回执核对 `bill` 和获准查看的 `details`。若旧版未提供明细核验结果或核验未通过，说明已核实的范围、`warning` 和待核事项，不推断整单成功。
- saveStock、saveLink 及其回查按本次专用回执核实。仅 `saved`、原令牌相符、顶层 `billCode` 非空，且 `billType`、`entryType`、`lineCount`、`totalQuantity`、`totalWeight` 与预检一致且无待核项才报保存成功。按 billState 说明可核实状态，不推断已提交或审核。
- `review_required` 若仅在预检时发现档案、库存、默认值变化，重新核对。若已有保存请求、重复提示、明细不符、仅见 `candidate` 或回执带 `bill`，保留已确认单号和差异，人工核对来源及明细。可按完整系统单号只读核查货主、纸单号、仓库和物资行。同来源记录不能证明本次已保存。
- 批量逐单区分已保存、待核实及确定未写入。仅对确认未写入的失败项重新核对、预检并取得新的保存确认。
