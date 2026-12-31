# SGTransit Agent 应用目录

自然语言需求 → 调用算法后端 → 按证据解释路线与备选。
与算法共享一个仓库、安装和 CI；按目录分工，便于两个聊天同时开发。
首先阅读[分工交接](../../docs/PROJECT_SPLIT.md)和本目录 [AGENTS.md](AGENTS.md)。

在 **仓库根目录**统一安装并启动：

```powershell
cd F:\SGTransit
python -m pip install -e ".[dev]"
python -m agent.tools --catalog
python -m agent.web
```

打开[本机聊天页](http://127.0.0.1:8768/)。`DEEPSEEK_API_KEY` 仅从环境变量读取；
对话及公开公交工具结果会发给模型供应商，需要同意并按使用者账户计费。
工具本身离线；聊天没有 LTA 采集、通知或行程动作权限。

- [对话、工具与 skills](agent/README.md)
- [个人行程/PWA 原型](docs/PERSONAL_COMPANION.md)：根目录运行 `python -m transit_companion.web`
- [本轮分工验收](../../docs/SPLIT_VERIFICATION.md)

应用测试：根目录 `python -m pytest apps/SGTransit-Agent/tests -q -p no:cacheprovider`。
完整测试：`python -m pytest -q -p no:cacheprovider`。可选推送依赖仍用根目录 `.[companion]` 安装。

算法、CSV 和未来公交决策强化学习归后端维护，本目录不复制一套；新能力通过接口协调。
由作者负责需求、场景和实验方向，与 OpenAI Codex 协作实现。
无地址解析、GPS、乘客轨迹或校准后的赶车概率，非公共导航服务。见 [NOTICE.md](NOTICE.md)。

This project is an independent research project and is not affiliated with,
endorsed by, or sponsored by the Land Transport Authority of Singapore,
Google, or Citymapper.
