# 谷小仓打包

## 2.13.0 员工场景复测

在仓库根目录运行全套测试后，再用 `python -B -X utf8 -m unittest discover -s tests -p "test_warehouse_workflows.py"` 单独复查跨技能流程。虚构数据覆盖上月同期比较、受限后停止复用、共用一批库存的多行提货、待审且缺货与重复权限字段。不要把测试样本或授权标识打入 ZIP。

| 口头复测 | 必须看到的结果 |
|---|---|
| “这两天比一比，照刚才的结果画个图” | 确认导出权限，图文使用相同区间，两段之间的日期不参与计算 |
| “只补空着的，其他别动” | 本地核对使用 `fillBlanksOnly`，含原值、默认或待核值时保留原稿 |
| “改选第二批，够不够了” | 新旧库存标识冲突先重核，其他无关批次可单独给结果 |
| “东库发多少？昨天呢？” | 保留仓库和指标，重查昨天的发货，不换成实提 |
| “查这 50 张，剩下的接着查” | 原序回填，只补缺页。无权和零行分开 |
| “只补刚才那几行，其他别动” | 同区同字段逐行核旧值，拒绝过期或跳行的批改，编辑后确认失效 |
| “库里压着好多，我手上要审几个？” | 只输出本次明确分派数，缺证据不报零 |
| “客户表合计是对的，你看行呢？” | 两侧逐键核实，重复不强配，差异抵消也标明行数 |
| “上次保存没动静，再来一张” | 只核原回执，无法回查则提示人工复核 |

## 构建方式

在仓库根目录运行 `python -B -X utf8 -m unittest discover -s tests`。用虚构数据验证巡检、客户表读写、跨权限阻断、业务链关联、批查断点、共用库存、混合单位与卷号分界。Excel 测试需要 openpyxl。测试统一放在仓库根目录的 `tests/` 下。

公共 Skill 的标准目录为 gusen-skills 仓库下的 skills/wms。public-skills.json 锁定一个已核对的提交和七个公共 Skill。构建时按该提交直接读取。专家专用的十一个 Skill、专家入口、头像和清单从专家源码读取。巡检和客户对账分别由 wms-exception-inspection、wms-reconciliation 维护，全业务链追踪在 wms-business-review 内。任务安排、业务诊断和匿名反馈由 wms-work-planning、wms-business-diagnosis 和 wms-service-feedback 维护。风险提示沿用巡检。跨技能使用当前连接范围，禁止将附件中的权限声明传给脚本。

使用 Python 3 和 Git，在本目录运行 `python build.py <gusen-skills本地仓库> <专家源码目录> <新ZIP路径>`。构建校验注册名称、入口路由、快捷问题、Markdown 引用、公共来源及 ZIP 完整性。目标文件须为新路径。同一环境和输入重复构建的 SHA-256 应相同。

只读联调时先看当前连接的 BILLS/SCHEMA。声明 findMany 才发 FIND_MANY，按完整单号与已核实类型比对逐单结果。用不同页大小验证顺序、同号候选和缺页续查。计时区分能力发现和实际取数，区分单头与明细。

升级时先核对公共库的提交和适用项目，再改锁定版本、插件版本并构建。检查批查与旧连接、识别与直接录单、提单重复用批和统计缺页。以 ZIP 中同一份解压内容同步专家源码和本机插件，保留前一版以便回退。员工端使用其已安装的版本。

## 智能做单

在 `wms-flow-entry` 内维护三个本地文件。`scripts/draft_common.py` 负责输入边界、重复键和待确认值。`scripts/plan_draft.py` 按动态表单核对当前权限范围、版本、同区字段名称、固定选项、数值精度和缺项。动态表单优先问影响后续输入的选择项，同类控件保留原页面顺序。`scripts/check_draft.py` 只核对 FLOW1 专用收发协议，不用于限制其他业务。无需在专家里枚举项目单据或字段。

在仓库的 `tests/` 目录用 `python -B -X utf8 -m unittest test_warehouse_draft_fields test_warehouse_flow` 运行针对性回归。页内隐藏项、档案匹配和默认配置不向员工索要。权限、字段和业务关联以当前系统为准，测试数据均为虚构。

## 智能问数

沿用 wms.queryReportByPage 和公共 wms-report-query。用 BILLS/SCHEMA 核实 findMany、batch、dateQuery、trend。按库统计核对 appliedFilters，按日周月画图可将原始 TREND 页交给 wms-warehouse-stats。新增业务从员工当时可见的目录和字段判定能力。没有标准仓库字段的单据不可把全范围张数当成指定仓库张数。

在仓库的 `tests/` 目录运行 `python -B -X utf8 -m unittest test_warehouse_expert`。用虚构单据验证批量上限、旧项目、编码和日期口径、分页缺口及混合单位。
