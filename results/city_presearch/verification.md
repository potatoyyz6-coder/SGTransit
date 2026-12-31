# 全岛 presearch 验收记录

验证日期：2026-10-31。本地工作区版本，基于提交 `13a6ef1` 及尚未提交的全岛路由与实验代码；不代表已发布版本。

## 结果

每种实现执行 72 次计时搜索，三组共 216 次。详细工作负载、模型假设、预算和复现命令见[完整报告](report.md)。

| 实现 | 72 次搜索合计 |
|---|---:|
| 当前搜索 | 140.986 秒 |
| 当前搜索＋终点下界缓存 | 141.393 秒 |
| 下界缓存＋结构索引＋紧凑状态 | 135.397 秒 |

第三组在这次测量中减少约 4.0% 搜索时间；单独缓存下界没有显示收益。当前算法计算下界仅占搜索时间约 0.70%，因此这一部分可节省的时间很有限。只有三次重复，这些差异是描述性结果，不是统计显著性或所有查询均加速的证据。

216 次计时查询的完整候选、时间分项、展开停站事件和搜索计数全部与基线一致。公交行程的模型时间没有改善；本轮优化的是计算实现。两组仍受相同搜索预算和状态保留上限约束，一致性不等于全局最优证明。

第三组单次查询新增 Python 分配峰值由 21.70 MiB 降至 9.73 MiB，但冷索引常驻分配由 20.14 MiB 升至 26.67 MiB。这不是进程总内存减半。第三组同时改变结构预处理和状态表示，不能把全部收益归因于预存碎片。

## 验证

- [实验单元测试](../../tests/test_city_presearch.py)：12 项通过，12.23 秒。
- 完整 Python 套件：459 项通过，91.29 秒。命令：`python -m pytest -q -p no:cacheprovider --basetemp tmp/pytest_presearch_full_20261031`。
- [对照实现](../../experiments/city_presearch.py)校验基线搜索源码指纹；[实验入口](../../experiments/city_presearch_benchmark.py)保存本地输入哈希及逐次样本。
- 本轮未调用 LTA 或模型 API，未更换生产路由、Agent 或正在运行的服务。

## 接入判断

暂不凭约 4% 的局部收益维护第二套生产搜索。保留本实验作为可复现证据；后续若处理内存瓶颈，可单独评估紧凑状态表示，再决定是否合入原有搜索。这里没有评估预先枚举所有后续路线，也没有缓存完整查询答案。

This project is an independent research project and is not affiliated with,
endorsed by, or sponsored by the Land Transport Authority of Singapore,
Google, or Citymapper.
