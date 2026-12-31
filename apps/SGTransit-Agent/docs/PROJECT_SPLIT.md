# Agent 聊天交接入口

请先阅读根仓库的[算法与 Agent 分工交接](../../../docs/PROJECT_SPLIT.md)，那是唯一维护的完整分工说明。

本目录属于同一个 Git 仓库、Python 环境和 CI，不需要独立发布。
Agent 工作主要修改 `apps/SGTransit-Agent/`；算法、数据、ETA 误差和未来公交决策强化学习由算法聊天维护。
双方通过 `sg_transit.api` v1 与旧 companion 桥接协作，可一起演进。
