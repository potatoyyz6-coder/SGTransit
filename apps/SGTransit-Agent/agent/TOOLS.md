# 工具契约与调用指南

实现状态以 [catalog.py](catalog.py) 和 [tools.py](tools.py) 为准。
当前只注册 7 个离线只读工具，不直接向模型暴露 HTTP 客户端、SQL、shell 或文件系统。

## 输入与输出

输入统一为：

```json
{"tool":"transit_find_stops","arguments":{"network":"home","text":"Information Technology"}}
```

成功响应包含 `ok: true`、`tool`、`data` 和 `evidence`。
`evidence` 标注历史来源、访问日期、来源提交、文件哈希、清单哈希、是否一致和 `api_calls: 0`。
`verified: true` 只表示本地文件与来源清单一致，**不是验证今天仍运营**。

失败响应为 `{"ok":false,"error":{"code":"...","message":"..."}}`，不包含认证信息或底层异常堆栈。
标准输入每行最多 16 KiB，标准输出每条最多 128 KiB，不返回截断的 JSON。
工具调用需要宿主串行执行。模型只看到业务结果，不能读取运行环境。

## 已实现工具

| 工具 | 参数 | 返回重点 |
|---|---|---|
| `transit_data_info` | 无 | 存储形式、来源、声明路网和搜索上限 |
| `transit_find_stops` | `network`, `text` | 最多 25 站，完整匹配数量、当前覆盖状态、available_networks 与可上/下车方向 |
| `transit_nearby_stops` | `network`, `center`, 可选 `radius_m` | 默认 400m、最多 2000m 的直线距离候选；工具最多展示 25 站，明确遗漏数 |
| `transit_service_pattern` | `service_no`, 字符串 `direction`, 可选 `offset`, `limit` | 有序停站事件、访问序号、累计距离、历史运营窗口；默认 50 条、最多 100 条/页 |
| `transit_plan` | `network`, `origins`, `destinations`, `departure_time`, 可选 `buffer`, `preference` | plan_id、最多 8 个代表方案、候选总数、端点对状态、截断原因、来源与模型参数 |
| `transit_route_detail` | `plan_id`, `route_id` | 原始完整路线、全部中间站、乘车/等待/缓冲/上车延误分项 |
| `transit_route_combinations` | `plan_id`, `origin`, `destination`, 可选 `selection` 和三个分页参数 | 兼容候选数量、共同前后段、当前分叉、每页原始路线引用 |

`network` 当前为 `city`、`home`、`school`、`service97`。自然语言查询默认选择 `city`；
其余保留局部案例行为，不是个人住址映射。
`city` 使用全岛历史停站事件与有界分轮搜索，缺号连接阻断、重复访问保留。
返回 `board_sequence`/`alight_sequence`，展开详情还包含 `visit_number`；不能只按站号第一次出现的位置解释路线。
覆盖、剪枝与 120 分钟上限见 [全岛说明](../docs/PROJECT_SPLIT.md)。
站号始终是五位字符串，例如 `01012`；不要转整数。
方向是来源数据的 `1`/`2`，不是去程/回程的通用定义。

`preference` 默认为 `fastest`，也可为 `few_transfers` 或 `less_wait`。
在本次搜索得到的全部默认参考候选中分别按模型总时间、换乘数、模型等待时间排序，
同实际端点和服务序列取一个代表，最多 8 个；同一服务序列的变体仍保留在原始计划里。
这不改变搜索算法，不保证城市全局最优，少等待也不是预测当前站上更快来车。
`available_networks` 只表明哪些声明网络含该站；一个网络不覆盖不能推断整个城市无路。

`origins` 和 `destinations` 各 1–3 个明确站点：

```json
{
  "tool":"transit_plan",
  "arguments":{
    "network":"home",
    "origins":[{"stop":"16189","access_minutes":null}],
    "destinations":[{"stop":"42171","egress_minutes":null}],
    "departure_time":"2026-10-27T10:00:00+08:00",
    "buffer":3
  }
}
```

此日期是可复现模型例子，不是“现在”，更不是查询未来真实班次。
未带时区的时间按 Asia/Singapore 的 UTC+08:00 解释，建议宿主始终传显式偏移。
`access_minutes`/`egress_minutes` 未提供或为 null 时表示未知，不能报告门到门总时间。
值为 0 必须表示用户明确从该站开始/在该站结束，而不是缺失值填零。

## 在 Python 中串联

```python
from agent.tools import TransitTools

tools = TransitTools()
result = tools.call({"tool": "transit_plan", "arguments": {
    "network": "home",
    "origins": [{"stop": "16189"}],
    "destinations": [{"stop": "42171"}],
    "departure_time": "2026-10-27T10:00:00+08:00"
}})
if result["ok"] and result["data"]["routes"]:
    plan = result["data"]
    route = plan["routes"][0]
    detail = tools.call({"tool": "transit_route_detail", "arguments": {
        "plan_id": plan["plan_id"], "route_id": route["id"]
    }})
    print(detail)
else:
    print(result)  # 先解释覆盖、搜索或运营状态，不编造路线
```

模型适配器可将 `name`、`description`、`parameters` 映射为对应 SDK 的函数工具定义。
模型发出调用后，宿主调用 `TransitTools.call()`，将结果连同原调用 ID 返回模型。
不同供应商的 tool-call ID/消息封装由适配器负责；本协议不冒充这些 SDK 协议。

当前 `agent.chat` 在返回模型的结果正文中另加 `evidence_id`（如 `E1`），
用于最终数据/备选/错误回答引用，避免依赖供应商的长协议 ID。
宿主只显示能追溯的原始路线与工具事实；不接收模型编写的自由事实段落。
规划端点还需出现在用户输入或其明确查询的唯一查站结果中；这是保守校验，
不能证明模型永远正确理解方向、偏好、否定词或复杂多轮纠正。详情请见 [验收局限](ACCEPTANCE.md)。

JSONL 模式 `python -m agent.tools` 每行一个请求，每行一个响应，不输出欢迎语。
查详情和组合时必须复用同一进程中的 plan_id；每次管道命令启动的新进程不能继承旧 ID。
查询最多保留 3 个、3 小时，失效后重新规划而不是把旧 ID 硬套到新结果。

组合分支的 `selection` 只追加上一轮响应里给出的 `branch` 索引。
不选择分支也可用 `route_page` 遍历原始候选；`choice_page` 和 `graph_page` 分别翻分支和图页。
摘要隐藏的候选不等于被搜索删除，合并图本身不产生一个统一到达时间。

Agent 应用默认使用 `journey` 回答协议，由宿主主动读取原始详情和组合前缀，展示决策地点及少量有完整路线依据的分支。
展开按钮只绑定已返回的分支标识/前缀和分页参数；`/api/action` 是本机展示宿主接口，不是额外模型工具，不改变这七个后端工具契约。
点击组合/详情/分页不调用模型或重新规划；点击站点卡片则按原有同意与计费规则继续模型对话。

## 错误处理

| code / 结果状态 | 处理方式 |
|---|---|
| `invalid_arguments`, `invalid_request`, `invalid_json` | 根据 schema 修正；不要转为 shell/任意文件读取 |
| `unknown_stop`, `outside_network` | 查询站名/覆盖，说明当前范围；不假定全岛不可达 |
| `pattern_not_found`, `ambiguous_pattern` | 检查服务和方向，保留未知；不倒转站序补答案 |
| `source_mismatch`, `source_changed` | 停止数据计算，要求维护者审查来源；不自动重写哈希 |
| `plan_expired` | 重新规划，清除旧候选引用 |
| `budget_exceeded` 或 search 内的截断状态 | 说明搜索限制，不声称无解 |
| `response_too_large` | 缩小端点集合或使用分页 |
| `tool_unavailable` | 当前没有注册，不得声称已执行 |
| `data_unavailable` | 说明数据读取失败；不能回显环境变量来排错 |

工具 `ok=true` 只表示调用成功，仍可能没有默认候选。
必须继续读取 `eligible_count`、`search.pairs`、`exclusions` 和运营未知标记。

## 后续动作工具：仅设计，尚未注册

| 拟用工具 | 可复用代码 | 必须由宿主核验 |
|---|---|---|
| `transit_journey_status` | `Companion.status()` | 认证会话和对应实例；不泄露其他会话 |
| `transit_start_journey` | `Companion.start()` | 用户所选路线；当前原型仅两个案例，不能传自选站点规划 ID；采集授权另行绑定 |
| `transit_confirm_boarding` / `transit_confirm_alighting` | `Companion.action()` | 用户当前动作、当前 session_id、具体服务和下车站，不接受模型自动推断 |
| `transit_choose_alternative` | `Companion.action(action='choose')` | 当前可用 route_id、用户确认和等待状态 |
| `transit_pause_journey` / `transit_end_journey` | `Companion.action()` | 当前行程身份；允许用户随时撤销，不因模型重试而重启 |

权限设计：宿主生成短时、单次、绑定动作/会话/参数摘要的操作凭证，在用户点击确认后注入执行上下文。
凭证不能由模型作为普通 arguments 生成；宿主承担幂等、过期、撤销和审计边界。
这个门控机制尚未实现，因此以上工具没有出现在可执行 catalog 里。

不提供 `send_notification`、`fetch_url`、`query_sql`、`run_shell` 这类通用模型工具。
LTA 检查和通知发送由已授权的后台规则触发；推送订阅由浏览器与后端交互，不进入模型上下文。
已有个人原型接口的 Origin、CSRF、密码要求仍有效，适配器不得绕过它们。
