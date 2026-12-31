# 个人助手与 Agent 工具验证记录

记录日期：2026-10-27。工作分支 `codex/personal-companion`，属于未提交的本地开发内容。
不代表已发布版本、真实车辆识别、实地乘车实验或 iPhone 锁屏推送验收。

本页保留早期 423 项回归的历史记录。后续自然语言宿主的验证见
[Agent 对话验收](../agent/ACCEPTANCE.md)；两个阶段的测试数量不能相加。

路径说明（2026-12-31）：`tests/test_agent_tools.py` 已在项目划分时改名为仓库根目录的 `tests/test_gateway.py`（见 [项目划分](../../../docs/PROJECT_SPLIT.md)）；其余 `tests/…` 相对 `apps/SGTransit-Agent/`。

## 本轮优先交付

用户要求先起草模型无关的 agent 文件、工具描述、调用方法和数据读取 skills。
交付入口见 [agent/README.md](../agent/README.md)。语言模型尚未接入行程动作。

只读工具专项：`tests/test_agent_tools.py` **11 passed**，验证来源哈希、方向站序、
保留前导零、附近站的直线距离标记、原始路线 ID/时间一致性、组合追溯、
进程隔离与过期、非法参数、不可用动作、JSONL 长度限制和异常输入后的恢复。
三个 SKILL.md 均通过 skill-creator 的 quick_validate 检查。

## 先前个人原型的局部检查

行程状态专项已执行 **16 passed**：手动位置、模型提醒、去重、明确采集授权、
查询冷却、失败回退、候选前缀、取消正在进行的采集、过期与迟到响应处理。
HTTP 专项已执行 **10 passed**（当时未含资源检查和后来补充的真实 TLS 用例）：
认证、Host/Origin/CSRF、节流、生命周期、私有网络绑定，以及模拟慢握手不阻塞其他请求。

## 本轮完整回归

2026-10-27 在上述分支工作区执行：

```powershell
python -m pytest -q -p no:cacheprovider --basetemp tmp/pytest_agent_full_20261027
```

结果：**423 passed in 72.56s**。已安装可选 companion 依赖，包含真实 TLS 本机测试和
pywebpush 加密/发送适配测试；后者替换了网络传输层，不发送真实通知。
这个数量包含前述局部测试，不应再相加。测试统一移除真实密钥并禁止外部网络。

`tools.check_doc_links` 检查通过，`tools.release_check` 当前 Git 可入库文件扫描通过；
扫描范围是工作区可入库文件，不是完整 Git 历史。
JSONL 命令行读取 151-D2 成功；96-D1 返回 15 个停站事件并保留重复访问标记。

尚未完成桌面/手机浏览器整体验收或真实推送送达检查。
可选 Web Push 依赖已安装用于本地开发，但本次没有配置个人推送密钥、绑定设备、
发送真实通知、调用 LTA、开启个人旅程或进行公共部署。
