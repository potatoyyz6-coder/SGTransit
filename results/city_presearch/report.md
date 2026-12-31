# 全岛 presearch 离线对照实验

执行日期：2026-10-31。仅独立实验模块；未替换基础路由、Agent 或正在运行的服务。

## 比较内容

- A `current`：已有全岛事件网络和分轮搜索；它本身已经复用站间连接、方向和累计车程。
- B `cached_bounds`：原搜索原样复用，额外缓存最多 16 个终点的乐观乘车时间下界。
- C `indexed_fragments`：B 加停站上车位置索引、相邻事件元数据和整数位集合，减少逐次构造经过站点集合。
- C 是“结构预处理＋紧凑搜索状态”的组合实验，不是已经穷举了所有换乘路径或后续路线；不能单独归因于碎片概念。
- 三组不缓存完整路线结果、ETA、运营窗口判定或带约束的完整后续路径；每次仍执行搜索。
- 同样的事件顺序、浮点运算、4 状态保留上限、200 候选、200,000 扩展和最多 5 次换乘；120 分钟模型上限。

## 测量口径

- 固定参考 2026-10-31T10:00:00+08:00；3 次重复，种子 31 随机交错方法顺序。
- 两组各 6 次查询：不同起点同终点、不同起终点。每次重复均新建索引，先测第一批，再原样查询第二批。
- 第一批同终点查询的第 2–6 次已可命中下界缓存；不同终点第一批均为冷缓存。第二批只复用下界/结构，绝不读取整条答案。
- 表中批次时间为同一次重复中六次纯搜索耗时之和，再取重复的中位数；不含 CSV 读取、来源核验、详情渲染、Agent、模型调用。
- 建网时间另测，包含各组相同的输入快照复制及其索引构建。不是冷启动整个应用的时间。
- 正确性检查在计时外进行；内存用独立 tracemalloc 测量，不混入速度样本。不是进程 RSS 或原生总内存。

## 搜索耗时

| 工作负载 | 阶段 | 方法 | 六次搜索中位秒数 | 配对加速倍数 | 下界命中/未命中 |
|---|---|---|---:|---:|---:|
| shared_destination | first | current | 13.0011 | 1.000× | 0/18 |
| shared_destination | first | cached_bounds | 13.2259 | 0.990× | 15/3 |
| shared_destination | first | indexed_fragments | 12.4952 | 1.048× | 15/3 |
| shared_destination | repeat | current | 13.1629 | 1.000× | 0/18 |
| shared_destination | repeat | cached_bounds | 13.2692 | 0.992× | 18/0 |
| shared_destination | repeat | indexed_fragments | 12.3618 | 1.059× | 18/0 |
| different_destinations | first | current | 11.0647 | 1.000× | 0/18 |
| different_destinations | first | cached_bounds | 11.2702 | 1.016× | 0/18 |
| different_destinations | first | indexed_fragments | 10.8652 | 1.044× | 0/18 |
| different_destinations | repeat | current | 9.9741 | 1.000× | 0/18 |
| different_destinations | repeat | cached_bounds | 9.8779 | 1.010× | 18/0 |
| different_destinations | repeat | indexed_fragments | 9.5856 | 1.049× | 18/0 |

加速倍数 >1 表示更快，<1 表示更慢。小差异仅作描述；小样本不是显著性证明。

## 构建与内存

| 方法 | 建网中位秒数 | 冷索引 MiB | 加一个终点后 MiB | 单次查询新增峰值 MiB |
|---|---:|---:|---:|---:|
| current | 0.2312 | 20.14 | 20.14 | 21.70 |
| cached_bounds | 0.2329 | 20.14 | 20.36 | 21.48 |
| indexed_fragments | 0.2938 | 26.67 | 26.89 | 9.73 |

冷索引包含网络快照。查询新增峰值从已保留索引/一个终点下界之上计算，包含返回候选。
缓存有容量上限；新终点、索引更新或进程重启需重算。拓扑/估时变化须重建索引，不能沿用旧下界。

## 候选与结论边界

- 定时查询 216 次，完整候选/时间分项/展开事件/搜索计数不一致：**0**。
- 以原搜索计算每个问题的基准；相等只证明优化保留了原有有界输出，不证明原搜索穷尽所有路线。
- 达到预算的结果仍标为截断，不能当作不可达或全局最优。相同计算结果意味着没有更快的公交行程被证明。
- 正式接入前需决定收益是否值得维护另一套搜索实现；本轮不自动替换生产算法。
- 本轮 LTA 请求 0，模型请求 0，没有实地观测、外部导航比较或新数据源。

## 复现

```powershell
python -m experiments.city_presearch_benchmark --repeats 3 --seed 31
python -m pytest tests/test_city_presearch.py -q -p no:cacheprovider
```

完整样本、输入哈希、源搜索哈希、构建时间及内存保存在同目录 `experiment.json`（Git 忽略）；本报告可独立阅读。
实验搜索有基线源码指纹校验；若生产搜索改变，应先审查语义一致性，不要直接改指纹跳过验证。

This project is an independent research project and is not affiliated with,
endorsed by, or sponsored by the Land Transport Authority of Singapore,
Google, or Citymapper.
