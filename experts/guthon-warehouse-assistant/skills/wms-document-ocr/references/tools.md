# 识别入口

已有文本不重传。仓储解析优先 `wms.documentOcr`。仅在该工具缺失时选旧版 `wms.imageOrderEntry` 已明确支持的识别操作。内层操作序列化一次放进 `request`，仅 `submit` 另传顶层 `file`。沿用当前项目已核实的业务 `billType`。非客户提单需明确支持对应操作，不套默认 `OFORECAST`。

```json
{"request":"{\"operation\":\"parseRows\",\"billType\":\"示例类型编码\",\"markdown\":\"|品名|数量（吨）|\\n|---|---|\\n|钢卷|15.8|\"}"}
```

- `parseRows` 每次最多 50 行明细、50 万字符。分段保留表头和原行号。核对 `rows_parsed` 的 `rows` 与原表、`weightOptions`、`weightReview`、`quantityReview`、`batchReview`。解析失败仍可按原文核对。
- 需要 AI 提取、获准使用且项目支持时，`extractTextIn` 传 `source` 最多 3500 字符。`extractLines` 传 `lines` 每批最多 10 行，`rowId` 为批内唯一 1–99 数字字符串，`description` 最多 240 字符，结果按原行合回。
- `submit` 会外发至 SoMark。确认服务、权限及附件范围，限 JPG、PNG、WebP 原始字节最多 5 MiB，内层带 `fileName`，顶层 `file` 用无前缀 Base64。提交一次后 `query` 带原 `ticket`，成功核对 `markdown` 和 `documentRows`，需表头才用 `extract` 加同一票据。
- PDF 或其他支持的图片可按已获许可的 `wms.somark` 正式额度或 `wms.oxr` 免费版处理。免费版仅非敏感、最多 20 页，均限 10 MiB。仅传顶层 `fileName`、`file`，续查仅传 `taskId`。核对 `result.outputs.markdown`、分页 JSON 的起始页与 `documentRows`。

识图票据和 OXR 任务按 30 分钟窗口及时核对，旧版票据跨升级可能失效。仅在原项目、会员、账号、操作机构、部门、岗位权限和入口均未改变且获准访问该任务时续查，标识不混用。遵循返回间隔，独立服务间隔 3–5 秒，约一分钟未完成报进度。超时、受理不明、失败或过期时说明进度，只保留仍获准的内容。拒绝时停止访问，不复述旧结果。均不自动重传或换服务。
