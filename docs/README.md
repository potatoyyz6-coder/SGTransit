# 文档索引

状态核对日期：2026-12-31（本机完整回归 537 项通过；其中 514 项为冲刺前基线，另新增 5 项校准测试、15 项边界测试和 3 项真实数据环线测试）。
“当前”表示内容仍与代码一致；“时点记录”是某一天的验收结果，里面的测试数和路径不随代码更新。

## 命名

| 对象 | 名称 | 说明 |
| --- | --- | --- |
| GitHub 仓库、产品名 | `SGTransit` | README 标题、对外说明使用 |
| 发行名（pyproject） | `sg-transit-reliability` | `pip install -e .` 使用；改名会影响已装环境和 CI，暂不改 |
| Python 包 | `sg_transit` | 所有 `import` 和 `python -m sg_transit`；改名风险大，暂不改 |
| 应用目录 | `apps/SGTransit-Agent` | 聊天与个人行程应用，包名 `agent`、`transit_companion` |
| 旧称 | `SG-Transit-Reliability` | 同一项目的早期名称，仍出现在 LICENSE、历史文档和包 docstring |

决定：只统一文档层。包名、发行名、目录名不改，因为这会同时改动 import、安装元数据、CI、
链接和已发布的 `v0.1.0` 引用，收益只是外观。LICENSE 的版权署名保持原样。

## 先读这几篇（当前）

| 文档 | 内容 |
| --- | --- |
| [README](../README.md) | 一句话定位、关键数字、怎么跑、证据等级 |
| [INTERVIEW_NOTES](INTERVIEW_NOTES.md) | 架构、关键算法、证据分级、局限、可能被追问的问题 |
| [ETA 校准报告](../results/eta_calibration_20261231/report.md) | 用本地记录对照模型假设 |
| [EXPERIMENT_GUIDE](EXPERIMENT_GUIDE.md) | 全部实验命令、方法和历史结果（日期各自独立） |
| [CITY_STATION_PLANNING](CITY_STATION_PLANNING.md) | 全岛事件网络、有界搜索、同车延续补查 |
| [CITY_SHOWCASE](CITY_SHOWCASE.md) | 无密钥命令行与五分钟展示 |
| [ROUTE_COMBINATIONS](ROUTE_COMBINATIONS.md) | 共同路段与备选服务组合视图 |
| [STATION_PLANNING](STATION_PLANNING.md) | 自选站点与附近候选 |
| [PROJECT_SPLIT](PROJECT_SPLIT.md) | 算法与 Agent 的目录分工和接口边界 |
| [AGENT_HANDOFF](AGENT_HANDOFF.md) | Agent 应用交接（状态截至 2026-11-03） |
| [RELEASING](RELEASING.md) | v0.1.0 的发布流程 |

## 时点记录与归档（不要当作当前状态）

| 文档 | 时点 | 说明 |
| --- | --- | --- |
| [COMBINATIONS_VERIFICATION](COMBINATIONS_VERIFICATION.md) | 2026-10-26 | 组合视图验收，330 项测试 |
| [CITY_SHOWCASE_VERIFICATION](CITY_SHOWCASE_VERIFICATION.md) | 2026-10-31 | 展示验收，471 项测试 |
| [SPLIT_VERIFICATION](SPLIT_VERIFICATION.md) | 2026-11-01 | 目录划分验收，475 项测试 |
| [RELEASE_VERIFICATION](RELEASE_VERIFICATION.md) | 2026-10-12 | v0.1.0 发布验证，256 项测试 |
| [PUBLICATION_AUDIT_20261023](PUBLICATION_AUDIT_20261023.md) | 2026-10-23 | 公开前审计，256 项测试 |
| [RELEASE_NOTES_COMBINATIONS](RELEASE_NOTES_COMBINATIONS.md) | 2026-10-26 | 待发布说明，330 项测试 |
| [PROJECT_SUMMARY_20261103](PROJECT_SUMMARY_20261103.md) | 2026-11-03 | 当时的完整总结，含各阶段测试数表 |
| [RESUME_PROJECT](RESUME_PROJECT.md) | v0.1.0 | 简历文案；“256 项测试”是 v0.1.0 数字 |
| [NEXT_STEPS](NEXT_STEPS.md) | 2026-10-23 起 | 旧计划，顶部带逐次状态更新 |
| [ROUTE_MAP](../ROUTE_MAP.md) | 2026-10-25 归档 | 早期任务板 |
| [COMPANION_VERIFICATION](COMPANION_VERIFICATION.md)、[PERSONAL_COMPANION](PERSONAL_COMPANION.md) | 2026-11-01 | 指向应用目录的迁移说明，不含正文 |

测试数历史：256（10-23）→ 330（10-26）→ 447（10-30）→ 471（10-31）→ 475（11-01）→ 514（12-31 冲刺前）→ 534（12-31 冲刺后）。
各数字来自不同工作区状态，不能相加或互相比较。
