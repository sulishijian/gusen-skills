# 谷神技能库

按业务系统维护可独立安装的 Codex 技能和 WorkBuddy 专家包。安装单个技能时保留整个技能目录，包含引用资料和脚本。

## 选用技能

| 业务需求 | 技能 | 使用范围 |
|---|---|---|
| 查上传的台账、核多个单号和件重 | [仓储台账查询](skills/wms/wms-table-query/SKILL.md) | 只处理本次获准资料，注明表内结果。无项目连接也可用 |
| 按实际业务口径查总量、比较趋势、出图 | [仓储统计](skills/wms/wms-warehouse-stats/SKILL.md) | 核对单位与覆盖范围，明细、汇总及导出分别核权 |
| 核对可办方式、选批、预检或修改收发草稿 | [仓储业务表单](skills/wms/wms-flow-entry/SKILL.md) | 一般资料咨询不连系统，具体业务依据当前授权表单核实 |
| 按单号找单、查报表、按日期统计单据 | [仓储报表与单据查询](skills/wms/wms-report-query/SKILL.md) | 当前项目和账号可查的报表、单头、物资行 |
| 查单据审批状态、核对当前步骤能否办理 | [仓储单据审批](skills/wms/wms-bill-action/SKILL.md) | 仅按当前节点与本人权限办理，提交、审核、驳回和弃审分别确认 |
| 查自己的岗位、库点或最近经办的单据 | [仓储人物画像](skills/wms/wms-person-profile/SKILL.md) | 仅本人，经办记录覆盖近 30 个自然日 |
| 识别仓储原单、核对明细、纠正误读 | [仓储单据 OCR](skills/wms/wms-document-ocr/SKILL.md) | 从图片、PDF 或已有文本生成识别草稿，保留行号、单位与原件位置 |
| 根据手工明细、核对表或已核对草稿录单 | [仓储做单](skills/wms/wms-ocr-order-entry/SKILL.md) | 无需原图。按货源区分待配、现货、引用来源和草稿行操作。只预检时不改行、不保存 |
| 直接调用指定解析服务、取 Markdown 或续查任务 | [OXR 免费版](skills/wms/wms-oxr/SKILL.md) · [SoMark 正式版](skills/wms/wms-somark/SKILL.md) | 文件会发往 SoMark。免费版仅限非敏感文件，正式版使用账户额度。任务号沿用原入口 |
| 核实到货差异、破损和库位 | [仓储入库核对清单](skills/wms/wms-inbound-checklist/SKILL.md) | 现场验收与上架交接 |
| 核对派车、装车和交接情况 | [运输发车前核对清单](skills/tms/tms-dispatch-checklist/SKILL.md) | 按车次和运单列出待办 |

## [谷小仓 · WorkBuddy 仓储专家](experts/guthon-warehouse-assistant/README.md)

**“这卷在哪儿？”“这张提单差几吨？”“昨天哪几张单没办完？”** 直接用平时说话的方式问。谷小仓按当前项目和本人权限查库存、批量查单、对账、追踪业务和统计趋势。发原单可以先识别，再按要求填草稿。保存前逐单核对和确认。

### 在 WorkBuddy 安装或更新谷小仓

把下面一行发给 WorkBuddy。首次安装和更新用同一句。

```text
从 https://github.com/sulishijian/gusen-skills/tree/main/experts/guthon-warehouse-assistant 整包安装谷小仓。已装先备份再原位更新，保留连接和独立技能，只报版本或错误。
```

指令读取 `main` 分支，更新时再发一次。打开谷小仓，选择自己项目的仓储连接，试着问“我能看哪些仓库？”包内已带齐技能，不用逐个安装。员工也能只用获准台账核单和统计。

| 我想办的事 | 从这里开始 |
|---|---|
| 查货、核提单、追单、对账、交班 | [员工常用问法](experts/guthon-warehouse-assistant/README.md#常用问法) |
| 一次查几十张单，比上月同期，画趋势图 | [智能问数](experts/guthon-warehouse-assistant/README.md#智能问数) |
| 识别图片、照旧单填草稿、查保存结果 | [智能做单](experts/guthon-warehouse-assistant/README.md#智能做单) |
| 只看得到汇总、没有导出权限、换岗交接 | [权限与常见问题](experts/guthon-warehouse-assistant/README.md#权限与常见问题) |

维护者可查看[专家目录](experts/guthon-warehouse-assistant/)、[打包与测试说明](experts/maintenance/guthon-warehouse-assistant/README.md)和[业务手册](experts/guthon-warehouse-assistant/skills/wms-business-review/references/业务手册.md)。安装时保留隐藏的 `.codebuddy-plugin/plugin.json`、`agents/`、`avatars/` 和 `skills/`。固定版本时使用指定提交的完整专家目录。

## [谷小运 · WorkBuddy 物流运输专家](experts/guthon-logistics-assistant/README.md)

“上周每天装了多少吨？”“这张订单还剩多少没委派？”谷小运按当前项目和账号权限查物流数据、追踪单据，也能分批开运单、多车派车、拼车和登记分批装卸。实装和实卸有差异时，分别核对数量和重量。每一步先预览，逐单确认后才保存。

把下面一行发给 WorkBuddy，安装或更新谷小运。

```text
从 https://github.com/sulishijian/gusen-skills/tree/main/experts/guthon-logistics-assistant 整包安装谷小运。已装先备份再原位更新，保留连接和独立技能，只报版本或错误。
```

打开谷小运，选择已授权的 GME 物流运输连接。整包包含 9 个技能，安装不会增加数据权限或操作权限。

## 从「仓储识图做单」升级

原安装目录 `wms-ocr-order-entry` 更新后显示为「仓储做单」。需要识图的用户另装 `wms-document-ocr`。两项可单独使用。

GME 的提单识别使用 `wms.documentOcr`，档案匹配、库存选批和做单使用 `wms.orderEntry`。旧项目缺少相应入口时，可沿用 `wms.imageOrderEntry` 已支持的操作。进行中的识别任务和保存回查沿用原项目、账号及工具。

- 只识图时，用 `$wms-document-ocr` 整理原单并核对数量、重量。跨会话仅沿用当前员工有权使用的草稿，旧任务号和回执不能作为授权。
- 直接做单时，用 `$wms-ocr-order-entry` 并附手工明细或已核对的数据。
- 两项都安装时，可直接说“按这张图做一张客户提单”。先核对识别草稿，再沿用员工更正后的单头和原行明细。确认识别内容本身不授权保存。

## 维护和验证

按[维护规则](AGENTS.md)在 `skills/<系统简称>/<技能名>/` 中修改公共技能。同名技能同步到专家包，测试逐文件比对。专家专用技能维护在专家目录。安装和部署与技能库提交分开执行。

在仓库根目录用 Python 3 和 PyYAML 运行离线检查。安装 openpyxl 和 Pillow 可覆盖 Excel 对账、图片转码和多帧保护测试。

```sh
python -m unittest discover -s tests -v
git diff --check
```

检查技能元数据、引用、请求样例、专家注册与副本一致性，以及附件参数脚本。测试使用构造数据，不连接仓储系统或上传文件。推送维护分支后通过 PR 提交，注明变更范围、业务依据和验证结果。
