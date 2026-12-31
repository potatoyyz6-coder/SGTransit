# 全岛公交站规划：五分钟了解与复现

2026-10-31，本地未发布开发版。目的：让读者运行自己的公交站查询，看懂实际换乘位置、共同前段与沿途备选。
本轮保持原搜索算法，增加无需模型密钥的命令行入口、候选一致性检查和离线案例报告。

## 自己查一次

在仓库根目录、已安装项目依赖的 Python 环境运行：

```powershell
python -m experiments.city_demo --origin 42189 --destination 16159 --departure 2026-10-31T10:00:00+08:00
```

这是 The Hillford **公交站** → Coll of Design & Engrg 公交站。
替换两个站号和 ISO 出发时间即可查询本地历史目录中的其他端点；未写时区的时间按新加坡时间处理。
默认参考时间固定在 2026-10-31 10:00，不会偷偷查询现在的公交车。

结果在 `results/city_demo/report.md`；完整候选、原始有向站序、分支关联、来源哈希和参数在同目录 `queries.json`。
原始 JSON 被 Git 忽略。用 `--output results/my_city_demo` 可指定独立输出目录，避免覆盖上次展示。
不认识的站号会报错；对向站必须使用另一个编号，例如 Opp The Hillford 是 **42181**。

想按站名找编号，可在已有本机规划界面的“自选站点”选择全岛历史网络，或直接调用离线目录：

```python
from experiments.local_planner import LocalPlanner
planner = LocalPlanner()
print(planner.stations.stops({"network": "city", "text": "The Hillford"}))
```

这些入口不调用语言模型、LTA、地址解析或步行 API，不需要任何密钥。
自然语言聊天是另一个可选入口，其模型调用依然需要单独配置、同意和付费。

## 能从结果看懂什么

固定参考 Information Technology（16189）→ Signature Pk Condo（42171），
本次返回 **118 条候选**。其中 `R00111` 的完整路径是：

1. 151：Information Technology → Ngee Ann Poly（12101）。
2. 61：Ngee Ann Poly → Signature Pk Condo。

模型总时间 **40.8 分钟 = 乘车 19.8 + 等待 15.0 + 缓冲 3.0 + 上车延误 3.0**。
这是冻结拓扑与统一参数下的计算，不是实测到达时间。ID 仅在该案例、来源和参数下有意义。

途中到达 Pei Hwa Presby Pr Sch（42071）时，下面是**已经坐在 61 上**这一前提下的分支摘要：

```mermaid
flowchart TD
    A[已按 R00111 的前段乘坐 151 后换 61] --> B[Pei Hwa 42071 · 当前在 61 上]
    B --> C[继续乘坐 61 · 本次新增等待 0]
    B --> D[下车换 174 · 本次模型平均等 7.5 分钟]
    B --> E[下车换 157 或 970 · 各有原始候选支持]
    C --> F[R00111 · 完整模型总时间 40.8 分钟]
    D --> G[R00102 · 完整模型总时间 52.8 分钟]
    E --> H[R00095 或 R00103 · 各 52.8 分钟]
```

换乘分支另计缓冲和上车延误，图中的总时间都从最初出发算起。
在当前统一等待模型下，额外换车更慢，因此这张图也展示了**不该仅因备选多就鼓励下车**。
有实时 ETA 时哪一条更值得选，需要另一层带证据的判断，本轮没有作这个结论。

同一次报告还能看到 Blk 109（12061）上继续坐 151、换 61、154 或 184 的候选。
这些集合是本次有界搜索找到的备选，并非该站所有可用线路。
52 等服务是否出现在某个站的输出，不能只凭“路过这个站”判断；还须保留兼容前段、后续连接和搜索预算的证据。

实现先比较**完整有向停站事件前缀**，再列出下一条连接。
一个候选虽然到达同一站，但如果之前走了另一条路，就不能冒充当前状态下的备选。
所有选项保留原路线 ID；同车继续不新增等待或换乘，换车才新增一次上车。

## 一键检查多个区域

```powershell
python -m experiments.city_demo --suite
python -m pytest tests/test_city_demo.py -q -p no:cacheprovider
```

固定 10 个输入：7 个区域/方向站点对、1 个工作日傍晚、1 个深夜、1 个起终点相同。
预先选择这些案例来检查覆盖与边界，不把它们称作随机抽样或全岛成功率。

本轮输出 **962 条候选**，逐条核对方向、原始站序、时间分项、换乘上限和组合图关联。
8 个普通白天/傍晚输入都返回候选；深夜输入返回 0 条并保留原因，同站输入返回 0 分钟。
3 个跨区输入触及 200 候选预算，因此不能声称已经找到全部走法或全局最快解。

[自动生成的完整案例报告](../results/city_showcase/report.md)包含每案模型时间、转乘站、沿途选项及搜索状态。
[本轮验收记录](CITY_SHOWCASE_VERIFICATION.md)记录测试口径与检查结果。

## 项目展示的准确说法

可以表述为：“基于历史公交站序构建有界分轮搜索，支持跨区域站到站候选规划；
沿原路线前缀解释继续乘车与备选换乘，并通过离线案例和自动测试验证方向、时间分项及来源一致性。”
项目由作者负责需求、案例与实验方向，和 OpenAI Codex 协作完成建模、实现及验证。

不表述为已校准实时导航、任意地址规划、已验证赶车概率或超过外部导航。
本地冻结 CSV 的覆盖缺口、运营窗口、模型假设和有界搜索限制见[全岛规划说明](CITY_STATION_PLANNING.md)。
预处理对照实验单独见[报告](../results/city_presearch/report.md)：当前候选搜索已经复用拓扑，
额外索引和紧凑状态在那次测量中约省 4% 搜索时间，尚未因此替换主算法。

This project is an independent research project and is not affiliated with,
endorsed by, or sponsored by the Land Transport Authority of Singapore,
Google, or Citymapper.
