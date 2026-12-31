---
name: transit-plan-trip
description: Plan and explain bus-only trips within SGTransit's declared networks, including nearby stop candidates and provenance-preserving alternatives, using offline routing tools.
---

# 生成并解释候选路线

使用已注册的只读公交工具，不自己计算公交班次，不启动行程或后台采集。
工具格式见 [TOOLS.md](../../TOOLS.md)，具体流程见 [WORKFLOWS.md](../../WORKFLOWS.md)。

1. 确认网络、实际起终点站和 SGT 出发时间；缺少信息时一次只问一个问题。
   “家/学校”只能采用用户或宿主明确确认的站点映射。
2. 用站点工具确认名称、ID 和覆盖。需要附近站才调用 nearby；把直线距离与接驳时间分开。
3. 向 `transit_plan` 传 1–3 个已确认端点，不把 access/egress 空值填成 0。
4. 先读 search 和 exclusions，再比较返回的模型时间、换乘和等待；说明预算/运营未知。
5. 默认返回 HOST_PROMPT 中的 journey 协议。宿主主动读取首条 detail 与 combinations，展示共同段、决策地点和兼容服务选择。
6. 组合选择只使用工具返回的 branch/selection；每条完整走法引用该前缀下的原始路线 ID。B→D、C→E 不能拼成 B→E。
7. 按后端 action 区分同车继续与下车换乘，前者不新增等待。多端点分别展示，其他分支/分页由网页按钮读取，不重复规划或调用模型。
8. 保留每条原始路线的时间分项；组合不提供统一总时间。明确本页未展示数量、展示预算和后端搜索限制。

时间是模型参考，不能称为实时到达。部分站点无覆盖不等于城市里不存在其他路线。
候选显示上限不代表搜索只有这些结果，可用 route_page 翻页追溯。
同车继续的条件由具体路径状态决定，不能只依据某站停靠哪些车。

用户要“现在开始跟着走”时，检查可信动作工具是否存在；当前只读入口不支持，
应指向个人原型界面，不自行调用 Python 内部可变方法绕过宿主授权。
