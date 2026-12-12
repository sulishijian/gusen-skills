# 谷神仓储业务助手

WorkBuddy Agent 专家包。员工在同一个入口查询库存、查仓储业务单据、按客户提单逐行核库存。

## 使用

将本目录作为完整插件包交给 WorkBuddy 的专家安装或注册流程。清单为 `.codebuddy-plugin/plugin.json`，安装后选择“谷神仓储业务助手”，在连接器中启用并登录员工所属项目的谷神仓储 MCP。账号权限决定可见数据。

- “这个货主在东库的镀锌钢卷还有多少可供重量？”
- “本周出了几张实提单？把清单列给我。”
- “核对这张客户提单的库存，第 2 行如果有多个批次，把候选列出来。”

GME 提单可从已有单据、文本或图片开始。提单识别用 `wms.documentOcr`，档案和库存匹配用 `wms.orderEntry`。旧项目缺少对应入口时兼容 `wms.imageOrderEntry`。在线识别附件须满足所选 SoMark 服务的外发条件。专家只交付逐行核对结果，不保存单据。

## 维护

`agents/` 管员工意图与上下文。三个业务 Skill 分别维护库存口径、单据查询和提单逐行匹配。`wms-report-query` 和辅助 Skill `wms-oxr` 随包分发；更新来源版本时同步包内副本。提单核对规则参考谷神技能库 `wms-ocr-order-entry/references/gme-pickup.md` 的选批流程，维护范围止于库存复核。
