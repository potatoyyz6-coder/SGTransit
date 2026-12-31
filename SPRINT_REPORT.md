# SPRINT_REPORT (2026-12-31, branch `kiro-sprint-20261231`)

Base: `wip/local-20261231` (not modified). `main` not modified. No files deleted, no history rewritten.

## 1. 审计结论

现状：
- `src/sg_transit/`：路径与可靠性算法（事件网络、有界搜索、同车延续、ETA 回放/匹配）。
- `apps/SGTransit-Agent/`：聊天与个人行程应用（包 `agent`、`transit_companion`），自带测试。
- `docs/`、`experiments/`、`tests/`、`tools/`、`data/real`（冻结的全岛源数据：5205 站、26799 行、795 服务方向、235 个断点）。
- 本地独有、被 gitignore：`data/recorded/`（LTA BusArrival 记录）、`results/` 中的原始结果。

问题清单（已处理 = ✔）：
- README 无概览；数字（测试数）散落且过期 ✔
- 无 lint 配置、CI 无 lint 步骤；有未用导入和重复字典键 ✔
- 名称不统一（SGTransit / sg-transit-reliability / sg_transit / SG-Transit-Reliability）✔（仅文档层）
- CHANGELOG 停在 v0.1.0 ✔
- 无真实记录对照；无面试资料 ✔
- 边界测试缺（环线、反向、不可达、极端发车间隔）✔

## 2. 改了什么（commit 列表）

| commit | 内容 |
| --- | --- |
| 57aa5d5 | ETA 校准检查：`src/sg_transit/eta_calibration.py`、`experiments/eta_calibration.py`、测试 |
| 184285c | ruff 配置、CI lint 步骤；删未用导入、重复键 |
| 8e52900 | `tests/test_edge_cases.py` 15 项边界用例 |
| 9b73d11 | README TL;DR、`docs/README.md` 索引与命名决定、`docs/INTERVIEW_NOTES.md`、CHANGELOG、过期数字标注 |
| 本次最后一个 commit | `tests/test_real_loops.py`（真实数据环线 3 项）、测试数更新到 537、本报告 |

命名决定：只统一文档层。包名、发行名、目录名不改，因为会连带改 import、安装元数据、CI、已发布 v0.1.0 引用，收益只是外观。

## 3. 测试结果

- `python -m ruff check .`：All checks passed。
- 全量 `python -m pytest -q`：**537 passed**（175.97 s，本机 Python 3.14）。冲刺前基线 514。
- 未验证：Python 3.10 / 3.12（只有 CI 跑，本机未跑）；CI 本身在 GitHub 上的结果未验证。
- `apps/SGTransit-Agent` 的测试是否被根目录 pytest 全部包含：未单独核实。

## 4. 真实验证结果

完整报告：`results/eta_calibration_20261231/report.md`（脚本 `python -m experiments.eta_calibration`；原始数据不入库）。

范围：2026-10-04 14:30（11 站）、2026-10-07 10:00（8 站），仅受监控（GPS）车辆。

**记录里没有真实到站时刻。** 用同一辆车最后一条 ≤120 秒的预测当作"实际到站"的代理。所以这是"LTA 预测的自洽性"，不是对真实到站的验证。

合并两天，预测减代理（负数 = 预测偏早）：

| 提前量 (分) | 偏差 (s) | MAE (s) | 60 s 内 | 180 s 内 |
| --- | ---: | ---: | ---: | ---: |
| 0-2 | -31 | 36 | 80% | 100% |
| 2-5 | -25 | 42 | 76% | 99% |
| 5-10 | -36 | 59 | 62% | 97% |
| 10-20 | -40 | 82 | 47% | 92% |
| ≥20 | -42 | 99 | 40% | 85% |

- 模型乘车时间（20 km/h 距离估计）对比观测：样本只有每条 1 对，差 +0.1 到 +2.1 分，-2.0 分（985 路）。样本太少，不能下结论。
- 观测发车间隔中位数 13.3–24.1 分，对比模型假设 15 分：样本每站仅 3 个间隔，不能下结论。
- 局限：两天、一条走廊、无周末、无高峰分段；不校准"赶上/错过"概率（没有上下车结果）。

## 5. 未解决问题

- 没有真实到站真值。要做真验证需要新采集（如到站打卡或 GPS 轨迹）。
- 20 km/h 与 15 分钟间隔假设缺足够样本，需要更多采集天数。
- `results/` 中已被 git 跟踪的旧文件（如 `alternative_services.*`）与"results 被 gitignore"的说法并存；我没改，也没删。
- LICENSE 与部分旧文档仍用旧名 `SG-Transit-Reliability`。

## 6. 需要你拍板

1. 是否真的改发行名/包名为 `sgtransit`（我建议不改）。
2. 是否把 `results/eta_calibration_20261231/report.md` 公开推送（它含车站编号与时间，不含原始记录；已随分支提交）。
3. 是否为真验证新增采集（含周末、高峰）。
4. 是否把 `kiro-sprint-20261231` 合并进 `main`（我没做）。
