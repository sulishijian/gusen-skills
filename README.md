# 谷神技能库

按业务系统维护可独立安装的 Codex 技能和 WorkBuddy 专家包。安装单个技能时保留整个技能目录，包含引用资料和脚本。

## 选用技能

| 业务需求 | 技能 | 使用范围 |
|---|---|---|
| 按单号找单、查报表、按日期统计单据 | [仓储报表与单据查询](skills/wms/wms-report-query/SKILL.md) | 当前项目和账号可查的报表、单头、物资行 |
| 查自己的岗位、库点或最近经办的单据 | [仓储人物画像](skills/wms/wms-person-profile/SKILL.md) | 仅本人，经办记录覆盖近 30 个自然日 |
| 识别仓储原单、核对明细、纠正误读 | [仓储单据 OCR](skills/wms/wms-document-ocr/SKILL.md) | 从图片、PDF 或已有文本生成识别草稿，保留行号、单位与原件位置 |
| 根据手工明细、核对表或已核对草稿录单 | [仓储做单](skills/wms/wms-ocr-order-entry/SKILL.md) | 无需原图。按业务需要匹配档案、选批、预检，获授权后按系统能力保存与回查 |
| 直接调用指定解析服务、取 Markdown 或续查任务 | [OXR 免费版](skills/wms/wms-oxr/SKILL.md) · [SoMark 正式版](skills/wms/wms-somark/SKILL.md) | 文件会发往 SoMark。免费版仅限非敏感文件，正式版使用账户额度。任务号沿用原入口 |
| 核实到货差异、破损和库位 | [仓储入库核对清单](skills/wms/wms-inbound-checklist/SKILL.md) | 现场验收与上架交接 |
| 核对派车、装车和交接情况 | [运输发车前核对清单](skills/tms/tms-dispatch-checklist/SKILL.md) | 按车次和运单列出待办 |

[WorkBuddy 谷小仓](experts/guthon-warehouse-assistant/README.md) 整包安装，内含 7 个公共 Skill 和 11 个专家专用 Skill。可以查库存、批量查单、逐行核提单、统计业务、识别原件和准备录单。仅核对时不写入。保存须另有当前单据的授权、权限和预检结果。

谷小仓 2.11.0 的[异常巡检](experts/guthon-warehouse-assistant/skills/wms-exception-inspection/SKILL.md)、[客户对账](experts/guthon-warehouse-assistant/skills/wms-reconciliation/SKILL.md)和[业务链追踪](experts/guthon-warehouse-assistant/skills/wms-business-review/references/全业务链追踪.md)按当前员工权限取证。使用 Excel 对账需 openpyxl，生成差异表另核导出权限。CSV 核对可直接返回结果。

遇到“有货开不了单”时从[业务诊断](experts/guthon-warehouse-assistant/skills/wms-business-diagnosis/SKILL.md)开始。多项要求和岗位待办见[任务安排](experts/guthon-warehouse-assistant/skills/wms-work-planning/SKILL.md)。[反馈与经验复核](experts/guthon-warehouse-assistant/skills/wms-service-feedback/SKILL.md)只处理明确授权的匿名类别和计数，不自动采集或更新规则。

### 在 WorkBuddy 安装或更新谷小仓

复制本次发布的专家目录链接，发给 WorkBuddy 并说明“请将这个目录完整安装为我的谷小仓专家。已有同名专家时先备份并原位更新，保留项目连接和独立安装的 Skill。完成后检查专家入口和 18 个内置 Skill，不操作业务单据。”

专家根目录为 [experts/guthon-warehouse-assistant](experts/guthon-warehouse-assistant/)。下载时保留隐藏的 `.codebuddy-plugin/plugin.json`、`agents/`、`avatars/` 和 `skills/`。按提交链接安装会固定版本。换版本时用新链接再更新一次。

使用前选择员工所属项目的仓储连接。查数按可见范围处理。做单先读取当前表单，有专用流程时按对应规则核实，实际保存须另行确认。

### 员工换岗与交接

公共仓储技能和专家内的同名副本使用相同权限规则。查看、明细、导出与办理分别核实。交接时切换本人账号并新建会话，旧会话已经显示的内容不会自动收回。服务端仍需按实际身份鉴权。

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
