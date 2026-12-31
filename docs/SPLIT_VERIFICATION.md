# 算法 / Agent 目录分工验收

日期：2026-11-01。本地 `codex/personal-companion` 工作区，基于 `13a6ef1` 及未提交功能。
最终采用**同一 Git 仓库、同一 Python 安装环境、统一测试/CI、不同代码目录**。
没有创建 GitHub 仓库、提交或推送；没有新增常驻算法服务。

## 改动与协作边界

- 应用、提示词、skills、PWA、通知和应用测试迁至 `apps/SGTransit-Agent/`。
- 数据查询、工具 schema、参数校验、候选排序和路由证据实现归后端；通过 `sg_transit.api` v1 调用。
- 聊天不直接访问 CSV 或 `.planner`；行程原型保留单独的 `sg_transit.companion_api` v1 旧类型桥接。
- 根安装配置映射应用目录，根 `python -m agent.web` 仍可导入并启动。
- 根 pytest 同时覆盖算法与应用。目录归属、迁移表、接口和给另一个聊天的文字见[完整交接](PROJECT_SPLIT.md)。
- 公交决策强化学习归算法侧；本次未训练、未添加决策策略或概率模型。

本轮只迁移适配层并补接口，未更改搜索、预处理算法或估时公式。所有既有未提交工作继续保留。
独立仓库方案的临时初始化信息已移到被忽略的本地 `tmp` 备份，不是活动子仓库；应用代码由父仓库统一管理。

## 检查口径

```powershell
python -m pip install -e . --no-deps --no-build-isolation --no-index
python -m pytest -q -p no:cacheprovider --basetemp tmp/pytest_layout_full_20261101
python -m tools.release_check
python -m tools.check_doc_links
git diff --check
```

检查包括：禁止后端导入 Agent、禁止 Agent 导入内部算法/数据模块、禁止聊天访问 planner 内部，
原只读工具参数/来源/分页/过期语义，以及脚本模型调用真实后端的聊天集成。
新增架构检查是维护约束，不是对本机恶意代码的隔离机制。

测试禁用真实密钥，阻止外部网络；本机 HTTP/TLS 测试使用回环连接，推送和模型调用使用合成实现。
没有 LTA、付费模型请求或通知发送。运行中的旧服务没有自动停止或重启。
目录移动不等于运行内存降低，本轮没有宣称新的内存收益；避免多开重复加载路网的服务才是后续运行管理重点。

历史 471 项测试属于重组前的完整工作区。本次最终完整回归为 **475 passed in 99.01s**，
原测试随归属迁移，并新增 4 项边界检查；没有因切割而丢弃聊天或 companion 测试。
159 个本地文档链接无问题，297 个 Git 可入库文件的工作区密钥扫描无问题，`git diff --check` 通过。
密钥扫描不包括完整 Git 历史，也不等于绝对无泄露保证。

已确认根目录的 `agent.web --help` 和 `transit_companion.web --help` 正常，
从应用目录查询 Git 顶层得到 `F:/SGTransit`，应用源码未被 Git 忽略。
未重新进行浏览器交互或付费模型评估；本轮改变的是文件归属和接口，不是网页交互设计。

This project is an independent research project and is not affiliated with,
endorsed by, or sponsored by the Land Transport Authority of Singapore,
Google, or Citymapper.
