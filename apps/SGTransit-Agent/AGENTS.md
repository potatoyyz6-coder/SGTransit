# Agent 应用维护边界

先读根仓库 `docs/PROJECT_SPLIT.md`。本目录与算法共享一个 Git 仓库、Python 环境和 CI；
分目录是为了减少两个聊天修改冲突，不要求独立部署或发布。

- 本聊天主要改 `apps/SGTransit-Agent/`：自然语言、模型接入、提示词/skills、网页、
  会话、个人行程/PWA、通知和用户授权宿主。
- 算法聊天维护路网 CSV、搜索/预处理、估时/ETA 误差、模拟、强化学习环境/奖励/训练/评估、
  策略权重及工具实现。Agent 不复制算法、不改公式、不训练另一套决策模型。
- 聊天只导入 `sg_transit.api`，旧 companion 使用 `sg_transit.companion_api`。
  不直接导入 `experiments`、`data` 或内部路由模块，不访问聊天 gateway 的 `.planner`。
- `agent/tools.py`、`catalog.py` 是薄适配，契约在后端维护。新需求先提出输入、输出、
  不确定性字段和兼容要求，可以协调后端一起改；不要同时覆盖根配置/README/CI 等共用文件。
- 不把密钥、原始认证头、私人地址、GPS、乘客轨迹或推送订阅写入 Git、模型上下文或网页。
- 模型调用须用户同意；模型不能授权 LTA 采集、行程动作或通知。保留 Host/Origin/CSRF、
  本机绑定、会话与请求预算、手动上/下车和明确 opt-in。
- 未知不等于停运或成功；分别标注历史、模型、ETA 和实际观察。不采集 Google 路线或截图。
- 新公共导航、商业部署、个人数据或外部数据源需单独法律/隐私审查。
- 从根目录统一测试；提交只选相关改动，保护另一个聊天的未提交工作。
  文件切割不自动授权付费 API、推送、部署、训练或 GitHub 发布。

This project is an independent research project and is not affiliated with,
endorsed by, or sponsored by the Land Transport Authority of Singapore,
Google, or Citymapper.
