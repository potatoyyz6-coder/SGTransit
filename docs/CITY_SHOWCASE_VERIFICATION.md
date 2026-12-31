# 全岛离线展示验收

验证日期：2026-10-31；本地 `codex/personal-companion` 工作区，基于 `13a6ef1` 及未提交的全岛路由/Agent 工作。
本记录不是 GitHub Release 或远端 CI 证据。本轮未提交、推送或发布。

## 交付范围

- [无密钥 CLI](../experiments/city_demo.py)：自定义起终点站号和参考时刻，或固定案例集。
- [五分钟展示](CITY_SHOWCASE.md)：实际公交序列、换乘位置、模型时间分项，以及有原路线支持的继续坐/换车示意。
- [自动报告](../results/city_showcase/report.md)：10 个输入共 962 条返回候选的概览和解释。
- [专项测试](../tests/test_city_demo.py)：完整候选证据、错误拼接反例、输入错误、零行程和夜间空结果。

生产搜索、Agent、实时采集和运行中的服务没有因本轮改动而替换。没有新增第三方依赖。

## 复现及结果

```powershell
python -m experiments.city_demo --suite
python -m pytest tests/test_city_demo.py -q -p no:cacheprovider --basetemp tmp/pytest_city_demo
python -m pytest -q -p no:cacheprovider --basetemp tmp/pytest_city_showcase_full_20261031
python -m tools.check_doc_links
python -m tools.release_check
git diff --check
```

案例脚本实际执行两次，第二次用于生成最终报告。返回候选数均为：65、40、118、73、200、200、200、65、0、1。
八个普通白天/傍晚输入有候选；凌晨 02:00 输入无候选；同站输入为 0 分钟。
三个输入触及 200 候选预算，全部保留截断状态。此次返回候选没有未知运营窗口，不能据此声称没有未知数据；
已有基础测试单独覆盖未知窗口保留与关闭窗口拒绝。

所有返回候选都核验：原始方向和站序、缺号连接不可跨越、原路线合法性、时间分项和总和、
每次上车计一次等待与延误、换乘上限、全部默认候选与组合索引一一对应。
同车继续的新增等待为 0；换乘按模型增加平均等待，其他缓冲与延误仍在完整路线中计入。

沿途备选要求完整有向事件前缀一致，不能只按当前站号合并。专项反例让两条路线从不同前段到达相同站，
确认另一前段的后续服务不会被错误列为可执行分支。还通过篡改时间、换乘数、路径和候选关联验证检查能够拒绝错误。

最终完整回归 **471 passed in 109.15s**，包括 12 项新增展示专项测试。
本地文档链接检查 172 个目标无问题；Git 可入库工作文件扫描 276 个文件无问题，
`git diff --check` 通过。密钥扫描范围是当前可入库工作区，不是完整 Git 历史。
其中一个 CLI 测试禁止所有 socket 连接及 DNS，包括回环连接，并验证两次真实本地查询的候选与解释一致。
完整套件禁止外部网络、禁用真实密钥，允许原有本机 HTTP/TLS 测试。没有付费模型评估。

完整候选 JSON 及 6 个相关源码文件哈希保存于本地 `results/city_showcase/queries.json`，被 Git 忽略。
来源 CSV、来源清单、路网哈希和参数随各查询保存；查询时间测量会波动，不要求原始 JSON 的计时字段逐字一致。
固定输入下原路线 ID、站序、时间分项和解释可复现；改动输入或搜索实现后不得沿用旧 ID 的含义。

## 人工检查与边界

已检查生成 Markdown 的总表、Information Technology/Blk 109/Pei Hwa 分支、三条预算截断及夜间/同站输出。
展示正文使用公交号码；内部方向码保留在 JSON 的身份字段，逐段列表另列历史方向和原始站序。
Mermaid 示意图逐项核对本次原候选 ID；本轮没有改动浏览器界面，没有把历史浏览器测试算作本轮新验收。

主路由仍按历史 CSV、统一 headway 和距离估时；不证明实际可赶车、实时更快、完整覆盖或全局最优。
没有新增 API 请求、乘客位置或私人地址。文档中使用的均为公开公交站标识。

This project is an independent research project and is not affiliated with,
endorsed by, or sponsored by the Land Transport Authority of Singapore,
Google, or Citymapper.
