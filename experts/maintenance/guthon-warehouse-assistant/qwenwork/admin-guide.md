# 在钉钉的千问办公标准版启用谷小仓

**后台只上传 `{{KIT}}`。** 带 `-admin` 的包只交给企业接入人员，请勿上传到套件库或转发给员工。企业目录为空时可先上线表格和业务咨询。查实时库存、问数和做单分别依赖每个项目自己的谷神仓储服务和员工权限。

## 1　先发套件，可立即试表格

1. 在千问办公企业标准版后台进入 **Agent 能力配置 → 技能·扩展 → 套件管理 → 企业套件 → 创建套件**。
2. 按下表填写，选择原始 ZIP，保留压缩包里的隐藏目录，不要再套一层文件夹。选择你们使用的钉钉可见端。先限定试用部门或用户组，再开企业可见。
3. 多项目共用时，不把所有项目绑成必需依赖。目录尚空时先不选依赖。若只面向单个项目且希望选用时弹授权提示，完成第 2 节后编辑套件，仅选该项目的连接器依赖。
4. 请试用员工在企业套件中添加谷小仓，打开个人会话，发送“只看下面这张表，昨天有几张单？”并粘贴含日期和本单号的虚构台账。若终端不支持脚本，先用几行可完整阅读的静态文本。

| 后台字段 | 填写内容 |
| --- | --- |
| 套件名称 / 资源标识 | `guthon-warehouse-assistant` |
| 展示名 | 谷小仓 |
| 简介 | 查库存、核单、统计进出量，按本人权限协助做单和审批。无连接也能核对台账。 |

标准版要求资源名匹配清单，依赖在后台选择。[标准版套件管理](https://docs.qwenwork.cn/enterprise/standard/agent/kits) 本包采用千问办公公布的根目录 `.qwen-plugin/plugin.json`，并带 `README.md` 和 `skills/`。[套件 ZIP 格式](https://docs.qwenwork.cn/desktop/expert-kits)

## 2　每个项目只登记一次仓储服务

1. 请项目运维给管理员提供已确认的 **完整 HTTPS MCP 地址**、服务归属、认证方式及可用范围。先验证千问办公实际运行环境能访问服务、证书有效、认证能映射当前员工。不要使用个人电脑地址、示例地址或共享管理员密钥。不要向聊天窗口发送接入信息。
2. 打开 **Agent 能力配置 → 技能·扩展 → 连接器 → 企业连接器 → 添加连接器**。每个项目创建一个独立的 Server Key，展示名用“谷神仓储 · 项目简称”。填运维提供的完整服务地址、说明和实际版本。Server Key 和地址创建后不能编辑，迁移服务需新建并复核绑定。[标准版连接器](https://docs.qwenwork.cn/enterprise/standard/agent/connectors)
3. 选择项目与当前版本都支持的本人 OAuth，或能够验证当前员工且按人签发的动态票据。用平台页面完成配置。仅有免认证、共享 API Key 或无法证明员工身份时，保持在线功能关闭。不要在 ZIP、技能文本、聊天或测试文件中写密钥。
4. **同时配置套件和连接器的使用策略**。从试点部门、用户组或成员开始。无自定义策略时标准版的默认范围可能覆盖所有人，禁用优先。先验证非试点成员不可用，再放开范围。核对配置、启用、企业可见及成员本人授权。平台可见不代表 WMS 授权。[使用范围](https://docs.qwenwork.cn/enterprise/standard/agent/connectors)
5. 依项目在 WMS 服务端限制本人、机构、岗位、库点、货主、单据、行和字段。查看、统计、导出、外发、新增、提交、审核各自授权。仅看汇总的岗位不能开放明细。群聊或共用机器人无法逐人隔离时，只允许一般咨询。不要用提示词代替后端鉴权。

## 3　怎样自动检查、缺少时自动添加

**先用内置路径。** 首次确需在线业务且本轮没有可用连接时，谷小仓会按宿主实际能力检查本人连接。宿主提供受控管理动作、项目信息唯一、具备权限且允许自动添加时，只添加本项目已发布的企业连接器。没有管理权限时由员工在企业连接器中添加或按依赖提示操作。本人在平台完成外部授权，必要时新开会话。平台内置的 `qwenwork-guidance` 可协助管理连接器，实际可调用的动作以租户和终端为准。[内置能力](https://docs.qwenwork.cn/features/skills) [授权说明](https://docs.qwenwork.cn/features/connectors)

**需要可控的自动安装时，再由企业后台接入管理员包。** 企业连接器登记、成员安装和成员授权是三个独立步骤。上传套件本身不会部署后台，也不会为员工产生访问令牌。标准版资源接口可以为当前用户安装已有连接器。请先向千问办公接入人员核实本租户能获得绑定当前成员的 OpenAPI 授权和可信调用入口。没有这些条件时保留内置路径，不能让模型提取令牌。[标准版接口总览](https://docs.qwenwork.cn/developer-standard/open-api)

### 后台接线

1. 在企业自己的受控 Python 3.10+ 后台解压管理员包，不需要第三方库。进入解压目录执行 `python -B -X utf8 -m unittest discover -v` 做离线自测。测试使用虚构数据和模拟 HTTP，不接业务系统。
2. 由后台在当前员工发起在线仓储需求且没有可用连接时调用下面的函数。若企业已有受控的宿主管理动作，可将该函数接在它后面，**只向会话返回状态**。不要将管理接口伪装成仓储业务工具。若不能接入会话，可在企业自己的仓储入口选定项目时调用。不要向模型开放通用安装 API、脚本执行或网络访问权。
3. 会话必须由后台校验令牌关联的组织、员工、有效期、应用和授权范围。读取需 `skillhub.catalog.read` 和 `skillhub.install.read`，允许安装才需 `skillhub.install.write`。不使用管理员通用令牌、钉钉登录票据或 WMS 凭据代替。平台公布的安装接口使用当前用户身份。[查询企业资源](https://docs.qwenwork.cn/developer-standard/open-api/resources/get-resource) [查询安装记录](https://docs.qwenwork.cn/developer-standard/open-api/resources/list_installs_v1_resources_installs_get) [安装资源](https://docs.qwenwork.cn/developer-standard/open-api/resources/create_install_v1_resources_installs_post)
4. 服务端从最新成员关系与项目授权生成 `bindings`，结构见 `bindings.example.json`。每条对应组织、员工、项目、企业连接器资源 UUID 和认证类型。UUID 用企业目录中经过运维核实的 `resource_id`，也可由有权人员从已安装的组织连接器记录核对。不要用显示名、Server Key 或安装记录的 `id`。授权变化立即更新映射，禁止按姓名猜测。多个可用项目时需先选择并由服务端确认，不能从表格、聊天直接传入 ID。只有员工未指定项目时才允许传 None。员工已点名但后台无法匹配时必须停止，不得把无法匹配转换为 None。
5. 将下面示例放进受控后端。变量由企业会话和策略层提供。使用后台私有、可持久化的本地目录及固定数据库绝对路径，服务重启后沿用。将同一组织员工的请求路由到同一份防重存储。多机部署需统一到单写服务，不能各自建库。Windows 目录应仅授权给后台服务账户。防重从首次观察到安装或保留安装记录开始，无法识别接入前的历史卸载。库文件遗失、回滚或损坏时应停用自动添加并人工核实。关闭请求头、令牌、业务上下文和局部变量的日志采集。

```python
from connector_install import EmployeeSession
from trusted_backend import handle_connection

def on_warehouse_access(verified, policy, state_file):
    session = EmployeeSession(
        organization_id=verified.organization_id,
        employee_id=verified.employee_id,
        access_token=verified.qwenwork_access_token,
        scopes=frozenset(verified.qwenwork_scopes),
    )
    return handle_connection(
        session,
        bindings=policy.current_employee_bindings,
        project_id=policy.selected_project_id,
        auto_add=policy.auto_install_allowed is True and policy.check_only is False,
        state_path=state_file,
    )
```

只查状态时 `auto_add=False`。只有企业明确批准给该员工、本项目自动添加，并已满足平台确认要求时才传 True。已安装、手动停用、重名、无权、项目不明、记录未查全均不重复添加。安装时只提交一次，再回查安装记录。已观察到卸载或结果不明时保留防重记录，由管理员核实后在平台手动处理，不要删库重试。官方安装接口也可更新已有记录，避免同时通过多种入口更改同一安装。

| 返回状态 | 处理 |
| --- | --- |
| installed / already_installed | 只证明已安装启用。继续核对 WMS 本人授权、当前项目、工具归属和权限 |
| choose_project / ambiguous | 先选项目或核对重复绑定 |
| not_configured / not_installed | 核对成员策略和项目绑定，必要时由本人在平台添加 |
| disabled / no_permission | 停止，尊重停用或无权状态 |
| check_failed / install_unknown | 只读核查，禁止自动重发或改用其他入口安装 |

## 4　上线前用两个测试账号验收

| 试用方式 | 预期结果 |
| --- | --- |
| 不连仓储，粘贴同单两行的表问张数 | 一张，标明表内结果，不请求连接 |
| 有权的员工第一次问“昨天进了几吨” | 唯一匹配才安装，必要时提示本人授权，核准后只查实收 |
| 同一人第二次问、已停用、安装断网 | 已连接直接用，停用不重启，结果不明不重发 |
| 两个项目都可用，未选项目 | 只问用哪个项目，不查两边 |
| 仅能看汇总的员工要看明细或导出 | 拒绝对应操作，不能换附件绕查 |
| 发“先帮我看能不能开，不要保存” | 只核资料和预检，不能直接保存或审核 |
| 非试点员工或被撤权的员工 | 不显示受限数据，不自动补权限 |

本包不包含真实项目、账号或业务记录。每个项目的网络、身份映射和权限隔离都需在企业端验收后再扩大范围。