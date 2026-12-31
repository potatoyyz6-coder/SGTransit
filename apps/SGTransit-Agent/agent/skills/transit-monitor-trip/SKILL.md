---
name: transit-monitor-trip
description: Interpret manually confirmed SGTransit journey states and reminder evidence; use when discussing boarding, alighting, ETA checks, alternatives or notification failures. Does not itself start monitoring.
---

# 解释行程与提醒

当前 agent catalog 没有可执行行程动作。本 skill 是接入规范和解释流程，不是监控服务。
已有原型能力见 [个人助手说明](../../../docs/PERSONAL_COMPANION.md)，拟接入工具见
[TOOLS.md](../../TOOLS.md) 的“后续动作工具”。

- 若宿主没有真实的状态工具，不声称已经观察到会话；指导用户查看原型页面即可。
- 开始、确认上车/下车、改选路线必须由宿主核验用户动作；语言模型不生成 consent 或权限凭证。
- 等待状态只针对已确认的实际站点。乘车状态不能依据计时器自动改成已下车。
- 下车提醒来自手动上车时间加模型车程，不是对所乘车辆的识别。
- 无新鲜 ETA、方向无法匹配或采集失败时，保持未知，不解释为车辆已到/已离开。
- 不下车继续乘坐不应增加一次等待；是否能继续取决于已选路线和手动确认状态。
- 备选提示只是模型比较，仍需用户选择；不能把“预测更快”说成“实际一定快”。

后台计时、采集预算、通知去重由确定性后端负责；不要让模型循环查 API 或直接发送推送。
设备订阅与密钥只在浏览器/后端之间处理，不进入模型上下文。
用户取消时交给可信宿主及时执行，并以工具结果确认；无法执行时明确说明，不能虚报“已停止”。
