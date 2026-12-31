# 公交助手：自然语言找站、规划与备选

起草日期：2026-10-27；全岛站点后端更新：2026-10-30。目标是让语言模型能可靠地使用现有公交研究代码，
不让模型自己猜路线、到站时间或执行权限。

2026-11-01：应用文件迁至 `apps/SGTransit-Agent/`，仍使用根仓库的一次安装和统一测试。
工具契约与实现归算法侧；此处 catalog/tools 仅作接口适配。见[两个聊天的分工](../docs/PROJECT_SPLIT.md)。

## 先试用

在已安装项目依赖的仓库根目录运行 `python -m agent.web`，打开
[本机问路页面](http://127.0.0.1:8768/)。无需额外模型 SDK。命令行入口为 `python -m agent.chat`。
DeepSeek 密钥通过 `DEEPSEEK_API_KEY` 提供，支持当前进程变量和 Windows 用户环境变量；
不放入代码、聊天、浏览器或 Git。配置后重启后端。可用 `DEEPSEEK_MODEL` 覆盖默认的 `deepseek-flash`。

例如先说“明天十点从16189到42171，少换乘”，再问“同一时间还有哪些备选？”
或“保持起终点和时间，改为少等车”。缺少站点或日期时间时会追问。
不记得准确站名时，也可说“从 Central Library 出发”：Agent 先查原词，再尝试少量缩写或关键词，
从真实查站结果中展示如“Ctrl Lib（16181）”的可点击卡片，最多三个；同时通过工具补充候选中心400米内的直线附近站。
点击选择后继续规划，保留已知时间、另一端和偏好；也可输入编号或站号。都不合适时直接在聊天框补充。
宿主不会把唯一近似结果或 nearby 的自动预选当成用户选择。对面站仍保留原始站名和站号，不因距离近而合并。
这次实现的是模型查询改写、证据候选展示和内存中的确认流程；不是通用拼写容错索引、建筑定位或最近站搜索。
未引入 LangChain、向量数据库或第二套站点数据。通用别名/模糊检索仍由后端接口维护。

默认路线回答已改为决策地点视图：模型用 `journey` 引用计划，宿主读取原始首条详情，
主动按真实分支标识读取组合前缀和少量后续走法。展示“此前缀的共同段→换乘点→可选服务→各自完整路线依据”，
首条仍保留作时间参考；不把组合当成统一总时间或实时先到先上策略。
后续分支、同服务序列的换乘站变体、原始详情和分页可直接点击，不再请求模型或重新规划。
每次组合展示最多8次读取，并受每轮总工具/耗时预算约束；未展开数量和搜索限制明确显示。
页面默认使用紧凑决策树：顶部显示一条原始路线的车号链和全程用时，先列最多3个主预览，其他服务收在“其他接续与变体”。
点击决策点时只展开子树，不重复复制整段说明。完整站名、四项时间分解、分页和工具记录仍可查看。
当前最多预读5个服务并共用8次组合读取预算；时间属于各自的原始完整走法，不是整个树的统一时间。
已读原始路线能证明“多乘前缀后接回可在原起点上车的同一后续服务链”时，重复预览收进变体。
其他不同接续和未核验部分继续保留；这种展示折叠不删除后台候选，也不证明某服务没有其他用途。
见[决策视图与站点卡片验收](../docs/DECISION_VIEW_VERIFICATION.md)。
home/school 是案例标识，不是你真实的家或学校；不接收私人地址。

网页发送前需要勾选同意：**对话、项目提示词和公开公交工具结果会发送到 DeepSeek，按你的账户计费**。
模型只负责理解需求和选择工具；路线数字及解释由宿主从原始结果生成。
只读工具本身不访问网络，模型调用需要联网。没有 LTA 采集、行程操作或通知权限。
新增 `city`，支持本地历史数据中的全岛公交站搜索，保留两个局部案例和 97 路参考网络。
例如“明天十点从 The Hillford 到 Coll of Design & Engrg”，这里输入的是公交站名。
没有地址解析、地铁、自动步行接驳或现行路网完整性保证。见 [全岛站点说明与验证](../docs/PROJECT_SPLIT.md)。

每轮最多 8 次模型请求、18 次工具调用；180 秒为继续调度的预算，单次网络请求另有 40 秒超时，
并非严格的整轮墙钟超时。无自动重试。上下文请求另限 220,000 字节。
对话最多 12 轮、3 小时，保存在单个后端进程内，不写入磁盘；网页刷新不会清空，点击“清空对话”或关闭后端会清除。
一个本机服务共用一个对话，不用于多用户托管。此内存策略不代表第三方供应商的数据保留政策。

| 文件 | 用途 |
|---|---|
| [AGENTS.md](AGENTS.md) | agent 与维护者的边界；不覆盖根目录约束 |
| [SYSTEM_PROMPT.md](SYSTEM_PROMPT.md) | 宿主加载的模型无关运行时提示词 |
| [HOST_PROMPT.md](HOST_PROMPT.md) | 已实现的结构化回答与证据引用协议 |
| [chat.py](chat.py) / [deepseek.py](deepseek.py) | 有预算的工具循环、证据渲染、DeepSeek 适配 |
| [web.py](web.py) | 本机对话页，Host / Origin / CSRF / 发送同意校验 |
| [TOOLS.md](TOOLS.md) | 已有工具描述、调用方式、错误处理及待实现动作边界 |
| [catalog.py](catalog.py) | 7 个已实现只读工具的机器可读 JSON Schema 契约 |
| [tools.py](tools.py) | 可运行的 Python/JSONL 工具入口 |
| [DATA_ACCESS.md](DATA_ACCESS.md) | 本地 CSV 字段、关联键、来源核验和未来 SQL 迁移原则 |
| [WORKFLOWS.md](WORKFLOWS.md) | 规划、数据查询与行程监控的调用顺序 |
| [EVALUATION.md](EVALUATION.md) | 防误解、防越权、证据表达的验收场景 |
| [transit-read-data](skills/transit-read-data/SKILL.md) | 查站点、线路方向、站序和来源 |
| [transit-plan-trip](skills/transit-plan-trip/SKILL.md) | 解析需求并解释可追溯的候选和备选 |
| [transit-monitor-trip](skills/transit-monitor-trip/SKILL.md) | 解释行程状态和提醒；宿主权限门尚未接入模型 |

## 当前可用程度

- **已实现：** 7 个本地只读工具；可从 Python 或标准输入 JSONL 调用，无需模型 API。
- **已实现：** DeepSeek 对话宿主与本机网页；当前验收见 [对话验收记录](ACCEPTANCE.md)。
- **已实现，离线脚本验收：** 近似站名候选展示、编号/站号/单候选肯定确认、未确认规划拦截；尚未重新进行真实模型验收。
- **已有基础代码：** 两案例路由、任意已覆盖站点规划、附近站发现、组合图。
- **已实现：** 全岛历史站序事件搜索、环线重复停站与缺号连接阻断；有界候选，不宣称全局最优。
- **原型待集成验收：** `transit_companion/` 的个人行程状态与 PWA；不是已验收的手机导航。
- **仅规范：** 可信动作授权门、把行程动作注册为模型工具。
- **尚不存在：** SQL 数据库、家庭地址解析、GPS 跟踪、任意起终点全岛导航、校准后的赶车概率。

这里只是仓库内的 skill 包，**不会因文件存在就自动被某个模型加载**。
当前 Chat 宿主读取 agent 边界、两份提示词和 read-data / plan-trip skills，注册 catalog 里的函数，再把函数结果返回模型。
monitor-trip skill 未加载，也没有注册动作工具。更换模型时可保留工具契约，另写供应商适配。
不需要把它们安装成你的全局 Codex 技能。

## 最小调用

在仓库根目录、已安装本项目依赖的 Python 环境运行：

```powershell
python -m agent.tools --catalog
'{"tool":"transit_data_info","arguments":{}}' | python -m agent.tools
'{"tool":"transit_service_pattern","arguments":{"service_no":"151","direction":"2","limit":20}}' | python -m agent.tools
```

跨多次调用复用查询 ID，使用同一个 `TransitTools` 实例或长期运行的 JSONL 子进程。
这个协议不是 MCP，也不是某家模型的 SDK；未来可以做薄适配，不要重复写算法。
最小规划调用见 [TOOLS.md](TOOLS.md)。

一次响应最多 128 KiB；输入每行最多 16 KiB。候选和附近站有展示上限，完整规划仍保留在进程内，
可通过组合视图分页追溯。计划最多保留 3 个、有效期 3 小时；跨进程不保存 ID。

早期工具验证见 [个人助手与 Agent 工具验证](../docs/COMPANION_VERIFICATION.md)，
最新对话集成、完整回归和实际模型评估见 [对话验收记录](ACCEPTANCE.md)。
这些结果不代表真实乘车、校准后的赶车概率或 iPhone 实机推送已验收。

This project is an independent research project and is not affiliated with,
endorsed by, or sponsored by the Land Transport Authority of Singapore,
Google, or Citymapper.
