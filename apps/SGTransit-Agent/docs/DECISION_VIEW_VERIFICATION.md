# 默认决策视图与可点击站点候选

日期：2026-11-02。状态：应用实现及离线验收；未进行真实 DeepSeek 对话验收、实时采集或实地乘车验证。

路径说明（2026-12-31）：下文 `tests/…` 相对 `apps/SGTransit-Agent/`，不是仓库根目录的 `tests/`。

## 实现与边界

- `journey` 回答只引用已有 plan_id；宿主读首条详情与组合，旧 `routes` 协议继续兼容。
- `decision_views.py` 只组织后端事实：按工具返回的 branch/selection 读取前缀与少量独立子分支，不复制搜索、改公式或推断车辆位置。
- 一个主前缀最多沿3层选择展开，在关键地点预读最多3个完整路线见证。每次组合展示最多8次读取，并受本轮18次工具/180秒预算限制。
- 未预读选择、路线页/分支页/图页遗漏数、后端剪枝和预算明确展示。换乘站变体按本页同服务序列折叠，不宣称本页代表所有变体。
- 每个完整走法关联原始 route_id 和自身选择前缀；共用走廊不代表可以任意交叉组合服务。继续乘坐与换乘直接采用后端 action。
- 按实际起终点分开看；首条保留原有时间参考。组合没有统一总时间，没有实时 ETA 或保证赶上。
- `/api/action` 只接受宿主生成的会话内不透明标识，不能由浏览器传入任意边或分支序列。仍校验 Host、Origin、CSRF 与单请求锁；reset/过期后的标识失效。
- 分支、详情、分页按钮复用已有计划，不调用模型、不重新搜索。收起和重开同一页面面板复用已加载内容。
- 站点选择最多3张卡片，名称来自查站证据，附近候选来自400米直线 nearby 查询；对面站保留独立站号。不是建筑定位或已验证步行接驳。
- 站点按钮必须属于最新待选组，继续模型对话需要用户同意；文字编号/站号仍可使用。候选不合适时直接在聊天框补充。

## 验证方法

```powershell
python -m pytest apps/SGTransit-Agent/tests tests/test_project_boundary.py -q -p no:cacheprovider
python -m tools.check_doc_links
git diff --check
```

重点测试在 `tests/test_decision_views.py`、`tests/test_stop_confirmation.py` 与 `tests/test_chat_web.py`：
普通 home/city Information Technology → Signature Pk Condo，无须追问即可读到 Blk 109 及工具支持的选择；
换乘61与同车61继续分开表达；各见证属于各自前缀；伪造路径/过期按钮拒绝；分页不重新规划；
单站、多端点、无合格路线和工具失败保留明确状态；固定home计划的66条原始路线逐字段比较不变。

本轮结果：应用测试加项目边界测试 **124 passed in 24.43s**；文档链接检查161处、JavaScript语法与改动空白检查通过。
新浏览器流程通过：3张卡片、1次聊天提交、3次按钮操作，展开/详情的模型请求和tokens均为0；1440/390/320无横向溢出，无页面脚本错误。
原浏览器合成拦截回归也通过，含发送同意、追问、失败、清空和HTML注入检查。以上均非真实DeepSeek验收。

浏览器：先运行 `python apps/SGTransit-Agent/tests/serve_decision_fixture.py`，再用 Playwright CLI
执行 `tests/decision_ui_browser.js`。该专用8778服务是脚本模型加真实离线工具，不使用模型密钥。
检查1440、390、320宽度，卡片点击、展开/收起/重开、详情、同意门、清空与页面错误。
截图保存于忽略目录 `output/playwright/`，不是 Google Maps 或其他第三方路线截图。

新评估用例独立放在 `agent/decision_eval_cases.json`；历史20例与既往报告不变。
`python -m agent.evaluate --live --suite decisions` 会产生付费请求，需要另行明确授权；本轮未运行。

本轮只修改应用目录；后端契约、路由算法、数据、ETA模型和RL均未修改。首轮基础决策展示未新增后端字段；后续候选池问题见下节。

## 同段合并与换乘语义修正（2026-11-02）

后续试用发现：同一物理choice节点的多个服务被应用拆开，自动展开还可能选中transfer后形成过多换车的前缀。
现按同一个后端节点合并乘车段，例如66/871共享一段说明；各自保留独立branch、完整路线见证及按钮。
仅站名起终点相同、但节点不同的走法不合并。继续保留“先到后面站再接续”的选择，不按最少换乘一刀切过滤。
自动展开不再选择transfer；当前已读分支没有同车延续时明确未知，不推断必须下车。
含较多换乘的原始例子可折叠查看；原始候选和时间未改写。

另有后端候选池问题：固定Hillford→Ctrl Lib查询的174分支只返回两条5次换乘走法。
历史174连续覆盖前几次换车的部分站段，但当前没有完整同车延续候选可供应用替代。
这部分仍需算法侧核查，具体输入、事件证据、缺失状态和期望字段见[算法侧请求](CORRIDOR_BACKEND_REQUEST.md)。

该轮修正回归：**128 passed in 40.60s**；新Hillford浏览器验收通过，5个服务合为3个物理段分组，66/871独立后续，174不自动追加换乘。
1440/390/320宽度无横向溢出，无页面脚本错误；脚本模型、0次真实模型请求。文档链接162处通过。

## 全程用时可见性修正（2026-11-02）

每个已有完整路线见证的服务，在编号旁直接显示到终点的全程模型总时长、换乘数及四项分解。
原始连接示例折叠时，这行时间仍可见；未预读的服务明确显示“全程用时待展开”，不借用其他服务的时间。
本次仅改静态页面显示，不改参数、公式、路线或工具调用预算。浏览器验证折叠状态下的可见性及1440/390/320宽度通过。

## 紧凑树视图（2026-11-02）

默认先显示“车号链＋醒目的全程总用时”，最多3个主预览。换乘决策按现有branch/selection逐层展开，
子树不再重复整段介绍、边界声明和统计。候选未穷尽的状态保留在默认可见入口，原始行程、时间分项、分页及审计记录可展开。
不同服务仍保留各自的完整路线见证；没有给树编造统一总时间。

原始完整参考能证明重复前缀时，作为同后续服务链变体折叠，后台候选不变。
事件方向/停站序号不足就不折叠；其他已读不同接续和未读内容继续保留。这不是全网后向搜索或服务覆盖证明。
例子中直接871可默认预览，157的其他原始接续仍在“其他接续”中；不声称这些接续对157独有。
进一步的全候选覆盖摘要见[接口建议](CORRIDOR_BACKEND_REQUEST.md)。

浏览器脚本现分为两个独立服务：

```powershell
python apps/SGTransit-Agent/tests/serve_decision_fixture.py --scenario hillford --destination 16159 --departure 2026-11-03T21:00:00+08:00
python apps/SGTransit-Agent/tests/serve_decision_fixture.py --port 8779
```

前者供 `corridor_ui_browser.js`，后者供 `decision_ui_browser.js`。均为脚本模型加真实本地只读工具，不调用真实模型。

本轮应用及项目边界回归 **132 passed in 35.40s**。两个浏览器流程均通过，1440/390/320宽度无横向溢出，
无页面脚本错误；桌面默认回答高度小于850px。核验了直接871默认可见、157其他接续可展开、
时间紧邻车号、原始依据/分项可展开，以及按钮读取不调用模型、重复展开复用缓存。
文档本地链接164处、JavaScript语法和改动空白检查通过。未运行付费模型验收。

This project is an independent research project and is not affiliated with,
endorsed by, or sponsored by the Land Transport Authority of Singapore,
Google, or Citymapper.
