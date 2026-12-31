# 两个聊天的分工交接：算法与 Agent

生效日期：2026-11-01。**一个仓库、一个安装环境，按目录和接口分工，允许一起演进。**
用户明确：重点是两个聊天改文件时不冲突，不要求独立运行、独立安装包或独立 GitHub 仓库。
本文件替代此前同目录交接以及本轮短暂考虑的独立仓库方案。

## 1. 谁改哪些文件

| 聊天 | 主要修改范围（相对 `F:\SGTransit`） | 职责 |
|---|---|---|
| 算法聊天：本聊天 | `src/sg_transit/`、`data/`、算法 `experiments/`、根 `tests/`、算法文档 | 路网、事件/方向、搜索与预处理、估时、ETA 误差、模拟、强化学习策略与训练评估、工具契约 |
| Agent 聊天：另一个聊天 | `apps/SGTransit-Agent/` | 自然语言、模型接入、提示词/skills、聊天网页、会话、个人行程/PWA、通知与用户授权宿主 |
| 共同文件 | 根 `pyproject.toml`、`README.md`、`CHANGELOG.md`、CI、根 `AGENTS.md`、本文件 | 有需要再协调修改，先检查差异，避免两边同时覆盖 |

Agent 对话可把工作目录设为 `F:\SGTransit\apps\SGTransit-Agent`，但它仍属于父 Git 仓库。
只有 `F:\SGTransit\.git` 是项目 Git；应用目录没有单独仓库，不是子模块，也不被父仓库忽略。
不要从任一聊天运行不加筛选的清理、重置或提交所有改动。两个聊天都应尊重对方的未提交文件。

## 2. 旧文件去了哪里

| 旧位置 | 当前位置 |
|---|---|
| `agent/` 对话、provider、网页、提示词、skills、模型评估 | `apps/SGTransit-Agent/agent/` |
| 原 `agent/tools.py` 的读取/校验/搜索/排序实现 | `src/sg_transit/gateway.py` |
| 原 `agent/catalog.py` 工具 schema | `src/sg_transit/tool_contract.py` |
| 应用侧 `agent/tools.py` 和 `catalog.py` | 仅导入后端接口，不再复制算法 |
| `experiments/companion.py` | `apps/SGTransit-Agent/transit_companion/engine.py` |
| `experiments/companion_app.py`、`companion_push.py` | `apps/SGTransit-Agent/transit_companion/web.py`、`push.py` |
| `experiments/companion_web/` | `apps/SGTransit-Agent/transit_companion/web_assets/` |
| `tools/companion_keys.py` | `apps/SGTransit-Agent/transit_companion/keys.py` |
| 对话/模型评估/companion 测试、聊天浏览器脚本 | `apps/SGTransit-Agent/tests/` |
| 原 `tests/test_agent_tools.py` | `tests/test_gateway.py`，归后端接口测试 |
| 原全岛测试中的聊天集成 | `apps/SGTransit-Agent/tests/test_city_integration.py` |
| 原个人助手说明和验收 | `apps/SGTransit-Agent/docs/`；根 docs 留迁移说明 |

算法演示 `experiments.local_app`、`experiments.city_demo` 留在算法侧，用于验证原始路线。
原始/清洗数据、模拟结果和将来的策略权重都留在算法侧；Agent 不另建一套 CSV 或搜索逻辑。
私人采样、环境变量和密钥未复制到应用目录。

## 3. 调用接口与共同演进

```text
Agent 理解需求 / 对话 / 用户授权
    → sg_transit.api v1
    → 算法验证数据、搜索、排序、返回路线与证据
    → Agent 解释和展示
```

聊天的公开入口是 `sg_transit.api`，`API_VERSION = 1`。七个只读工具的字段、工具名、
`plan_id` / `route_id`、分页和证据语义保持不变。示例：

```python
from sg_transit.api import API_VERSION, TransitTools
assert API_VERSION == 1
tools = TransitTools()
result = tools.call({"tool": "transit_plan", "arguments": {
    "network": "city", "origins": [{"stop": "16189"}],
    "destinations": [{"stop": "42171"}],
    "departure_time": "2026-10-31T10:00:00+08:00"
}})
```

同一可信宿主会话复用一个实例、串行调用。`stop_name`、`route_detail`、`ensure_plan`、
`plan_count` 是宿主核对证据/过期的辅助接口，不注册为额外模型工具。
Agent 不访问 `.planner`，不直接导入 `experiments`、`data` 或内部路由模块。
查数据走 `transit_data_info`、`transit_find_stops`、`transit_service_pattern` 等工具。

个人行程原型使用 `sg_transit.companion_api`（`COMPANION_API_VERSION = 1`），
保留旧两个案例的 Python 类型、计划结构与辅助函数。它是过渡桥接，尚非全岛途中决策或无状态远程接口。
这部分宿主管会话、手动状态和授权；新路径计算、误差模型及策略逻辑仍归算法侧。

两个方向可以同步发展：Agent 需要新能力时写清场景、输入、所需结果及未知状态；
算法聊天在接口里增加能力，Agent 再调用并测试。破坏性变更应更新 API_VERSION 并同时更新调用方。
边界测试禁止后端反向导入 Agent，也限制 Agent 的导入入口；这是协作约束，不是恶意代码沙箱。
本轮 `0.2.0.dev0` 只是整个项目的本地开发包版本，未发布 GitHub Release 或 PyPI。

## 4. 统一安装、运行、测试

都可以在仓库根目录执行：

```powershell
cd F:\SGTransit
python -m pip install -e ".[dev]"

# 算法演示 / 后端工具
python -m experiments.city_demo --origin 16189 --destination 42171
python -m sg_transit.gateway --catalog

# Agent / 原个人行程原型
python -m agent.web
python -m transit_companion.web

# 全部测试，或按修改范围测试
python -m pytest -q -p no:cacheprovider
python -m pytest tests -q -p no:cacheprovider
python -m pytest apps/SGTransit-Agent/tests -q -p no:cacheprovider
python -m tools.release_check
python -m tools.check_doc_links
```

统一安装已映射应用包的新位置，不需要设置 PYTHONPATH 或给 Agent 再装一个环境。
首次安装依赖可能联网；离线路由不需要任何 API 密钥。
聊天默认本机 8768、companion 8767、算法界面 8765。
旧 `python -m experiments.companion_app` 改为 `python -m transit_companion.web`；
旧 `python -m tools.companion_keys` 改为 `python -m transit_companion.keys`。

DeepSeek key 仍由 Agent 通过环境变量读取；LTA key 只由受控采集组件在用户获授权操作时使用。
未自动启动采样、付费模型请求、推送或强化学习训练。
旧服务进程可能仍加载旧代码；试用新布局前应确认关闭旧服务，再从新命令启动，避免端口冲突。
本轮不自动终止另一个聊天可能正在使用的服务。

## 5. 强化学习目标：已确认，尚未实现

用户希望训练**公交决策模型**，根据到站预测及误差，学习何时继续坐、何时换乘、何时等另一辆车。
这不是训练或微调 DeepSeek。环境、状态/动作、奖励函数、数据/误差模型、训练、评估、
基线比较、策略权重和回退规则全部由算法聊天负责。
Agent 以后通过接口请求决策并展示依据，不自行定义奖励、改路由或训练第二套策略。
当前没有已训练的公交策略，也没有校准赶车概率；文件切割不代表这些能力已经实现。

## 6. 直接发送给另一个聊天

> 请先读 F:\SGTransit\docs\PROJECT_SPLIT.md 和 apps\SGTransit-Agent\AGENTS.md。
> 我们仍使用同一个 Git 仓库、Python 环境和 CI，只按目录分工，两个方向可以一起进化。
> 你主要修改 F:\SGTransit\apps\SGTransit-Agent，负责对话、模型接入、提示词/skills、网页、个人行程/PWA 与通知宿主。
> 算法、数据、搜索、ETA 误差、强化学习训练/策略及工具契约由另一个聊天维护。
> 调用 sg_transit.api v1；个人行程旧原型使用 sg_transit.companion_api v1。不要直接读 CSV、访问 planner 内部或复制搜索。
> 需要新后端能力时提出接口需求，可以协调一起改，但不要同时覆盖共用文件。
> 根目录 python -m pip install -e ".[dev]" 后，仍用 python -m agent.web；个人行程改用 python -m transit_companion.web。
> 先运行应用测试，再按接口变更运行完整测试。现有历史模型输出不是实时导航或已校准的赶车概率。

This project is an independent research project and is not affiliated with,
endorsed by, or sponsored by the Land Transport Authority of Singapore,
Google, or Citymapper.
