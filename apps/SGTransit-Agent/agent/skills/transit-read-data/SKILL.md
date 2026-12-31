---
name: transit-read-data
description: Read SGTransit historical stop and service data through its local read-only tools; use for stop IDs, direction, ordered visits, coverage and provenance checks.
---

# 查询公交结构化数据

此 skill 面向 SGTransit 运行时助手和开发者，读取固定本地数据，不授权联网或访问任意文件。
先确认宿主注册了 [工具契约](../../TOOLS.md) 中的对应工具；没有工具时只说明缺少适配，不能声称已查到。

- 先用 `transit_data_info` 读取来源与可规划网络。哈希不一致时停止，不自动刷新清单。
- 找站用 `transit_find_stops`，保留五位站号；站名不唯一时展示 ID 和方向给用户确认。
- 全称、缩写或错拼可先查原词，再最多尝试两种改写；例如 Central Library → Ctrl Lib。
  改写只产生查询词，实际候选必须由工具返回。用 HOST_PROMPT 的 stop_candidates 协议展示候选，等待用户确认；不把部分匹配或唯一近似结果自动当作端点。
- 查线路用 `transit_service_pattern`，服务号和方向分别传字符串；按 next_offset 翻页。
- 按 `(服务, 方向, 站序)` 保留事件，同站多次出现时保留 visit_number，不去重。
- 判断能否从 A 到 B 需在同一方向模式上核对事件顺序，不能倒转搜索结果当回程。
- CSV 覆盖、当前求解器覆盖和今天实际运营是三件事，分别报告。

需要理解距离、首末班字段、关联键或迁移数据库时，读取 [DATA_ACCESS.md](../../DATA_ACCESS.md)。
当前没有 SQL 工具，不生成 SQL 后交给 shell 执行。不读 `.env`、密钥或私有采集。

读取示例：

```json
{"tool":"transit_service_pattern","arguments":{"service_no":"151","direction":"2","limit":100}}
```

输出说明注明来源日期和数据种类；“文件哈希一致”不能写成“路线今日验证有效”。
