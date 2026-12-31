"""Offline paired comparison of all-island search and reusable partial indexes."""
import argparse
from dataclasses import asdict
from datetime import datetime
import gc
import hashlib
import json
from pathlib import Path
import platform
import random
import statistics
import time
import tracemalloc

from data.real.build_subset import RAW, load_rows
from experiments.blk18_cde_case import ROOT
from experiments.city_presearch import METHODS, verify_baseline
from sg_transit.city_routing import EventNetwork, signature
from sg_transit.routing import RoutingParameters
from sg_transit.snapshot_reference import SGT

WORKLOADS = {
    'shared_destination': [('42189','16159'),('42161','16159'),('16189','16159'),
                           ('28109','16159'),('17159','16159'),('17009','16159')],
    'different_destinations': [('42181','16189'),('16189','42171'),('75009','52009'),
                               ('46009','22009'),('65009','84009'),('16159','42189')],
}
DEPARTURE = datetime(2026,10,31,10,tzinfo=SGT)
PARAMETERS = RoutingParameters(max_candidates=200,max_expansions=200000)


def digest_result(network, routes, stats, departure=DEPARTURE, parameters=PARAMETERS):
    """Full ordered candidates, every timing/point field and all search counters."""
    records=[]
    for route in routes:
        records.append(dict(origin=route.origin,destination=route.destination,
            events=signature(route.legs),reference=network.reference(route,departure,parameters)))
    payload=dict(routes=records,stats=stats)
    return hashlib.sha256(json.dumps(payload,sort_keys=True,allow_nan=False).encode()).hexdigest()


def summarize(samples, builds):
    rows=[]
    for workload in WORKLOADS:
        for phase in ('first','repeat'):
            totals={}
            for method in METHODS:
                selected=[r for r in samples if r['workload']==workload and r['phase']==phase and r['method']==method]
                rounds=sorted({r['repeat'] for r in selected})
                totals[method]=[sum(r['seconds'] for r in selected if r['repeat']==i) for i in rounds]
            for method in METHODS:
                selected=[r for r in samples if r['workload']==workload and r['phase']==phase and r['method']==method]
                b=[r['seconds'] for r in builds if r['method']==method and r['workload']==workload]
                rows.append(dict(workload=workload,phase=phase,method=method,
                    median_batch_seconds=statistics.median(totals[method]),
                    min_batch_seconds=min(totals[method]),max_batch_seconds=max(totals[method]),
                    median_build_seconds=statistics.median(b),
                    paired_speedup_median=statistics.median(a/v for a,v in zip(totals['current'],totals[method])),
                    lower_misses=sum(r['lower_misses'] for r in selected),lower_hits=sum(r['lower_hits'] for r in selected),
                    lower_compute_seconds=sum(r['lower_seconds'] for r in selected),
                    queries=len(selected),route_cost_counter_mismatches=sum(not r['matches'] for r in selected)))
    return rows


def report(summary):
    lines=['# 全岛 presearch 离线对照实验','',
        '执行日期：2026-10-31。仅独立实验模块；未替换基础路由、Agent 或正在运行的服务。','',
        '## 比较内容','',
        '- A `current`：已有全岛事件网络和分轮搜索；它本身已经复用站间连接、方向和累计车程。',
        '- B `cached_bounds`：原搜索原样复用，额外缓存最多 16 个终点的乐观乘车时间下界。',
        '- C `indexed_fragments`：B 加停站上车位置索引、相邻事件元数据和整数位集合，减少逐次构造经过站点集合。',
        '- C 是“结构预处理＋紧凑搜索状态”的组合实验，不是已经穷举了所有换乘路径或后续路线；不能单独归因于碎片概念。',
        '- 三组不缓存完整路线结果、ETA、运营窗口判定或带约束的完整后续路径；每次仍执行搜索。',
        '- 同样的事件顺序、浮点运算、4 状态保留上限、200 候选、200,000 扩展和最多 5 次换乘；120 分钟模型上限。','',
        '## 测量口径','',
        f"- 固定参考 {summary['departure']}；{summary['repeats']} 次重复，种子 {summary['seed']} 随机交错方法顺序。",
        '- 两组各 6 次查询：不同起点同终点、不同起终点。每次重复均新建索引，先测第一批，再原样查询第二批。',
        '- 第一批同终点查询的第 2–6 次已可命中下界缓存；不同终点第一批均为冷缓存。第二批只复用下界/结构，绝不读取整条答案。',
        '- 表中批次时间为同一次重复中六次纯搜索耗时之和，再取重复的中位数；不含 CSV 读取、来源核验、详情渲染、Agent、模型调用。',
        '- 建网时间另测，包含各组相同的输入快照复制及其索引构建。不是冷启动整个应用的时间。',
        '- 正确性检查在计时外进行；内存用独立 tracemalloc 测量，不混入速度样本。不是进程 RSS 或原生总内存。','',
        '## 搜索耗时','',
        '| 工作负载 | 阶段 | 方法 | 六次搜索中位秒数 | 配对加速倍数 | 下界命中/未命中 |',
        '|---|---|---|---:|---:|---:|']
    for r in summary['results']:
        lines.append(f"| {r['workload']} | {r['phase']} | {r['method']} | {r['median_batch_seconds']:.4f} | {r['paired_speedup_median']:.3f}× | {r['lower_hits']}/{r['lower_misses']} |")
    lines += ['', '加速倍数 >1 表示更快，<1 表示更慢。小差异仅作描述；小样本不是显著性证明。','',
        '## 构建与内存','', '| 方法 | 建网中位秒数 | 冷索引 MiB | 加一个终点后 MiB | 单次查询新增峰值 MiB |',
        '|---|---:|---:|---:|---:|']
    for method in METHODS:
        build=statistics.median(r['median_build_seconds'] for r in summary['results'] if r['method']==method)
        m=summary['memory'][method]
        lines.append(f"| {method} | {build:.4f} | {m['cold_retained_bytes']/2**20:.2f} | {m['with_one_destination_bytes']/2**20:.2f} | {m['incremental_query_peak_bytes']/2**20:.2f} |")
    lines += ['', '冷索引包含网络快照。查询新增峰值从已保留索引/一个终点下界之上计算，包含返回候选。',
        '缓存有容量上限；新终点、索引更新或进程重启需重算。拓扑/估时变化须重建索引，不能沿用旧下界。','',
        '## 候选与结论边界','',
        f"- 定时查询 {len(summary['samples'])} 次，完整候选/时间分项/展开事件/搜索计数不一致：**{summary['mismatches']}**。",
        '- 以原搜索计算每个问题的基准；相等只证明优化保留了原有有界输出，不证明原搜索穷尽所有路线。',
        '- 达到预算的结果仍标为截断，不能当作不可达或全局最优。相同计算结果意味着没有更快的公交行程被证明。',
        '- 正式接入前需决定收益是否值得维护另一套搜索实现；本轮不自动替换生产算法。',
        '- 本轮 LTA 请求 0，模型请求 0，没有实地观测、外部导航比较或新数据源。','',
        '## 复现','', '```powershell',
        'python -m experiments.city_presearch_benchmark --repeats 3 --seed 31',
        'python -m pytest tests/test_city_presearch.py -q -p no:cacheprovider', '```','',
        '完整样本、输入哈希、源搜索哈希、构建时间及内存保存在同目录 `experiment.json`（Git 忽略）；本报告可独立阅读。',
        '实验搜索有基线源码指纹校验；若生产搜索改变，应先审查语义一致性，不要直接改指纹跳过验证。','',
        'This project is an independent research project and is not affiliated with,',
        'endorsed by, or sponsored by the Land Transport Authority of Singapore,',
        'Google, or Citymapper.','']
    return '\n'.join(lines)


def run(output, repeats=3, seed=31):
    baseline_hash=verify_baseline()
    source=json.loads((ROOT/'data/real/sources.json').read_text(encoding='utf-8'))
    hashes={name:hashlib.sha256((RAW/name).read_bytes()).hexdigest() for name in ('BusStops.csv','BusRoutes.csv')}
    if hashes!=source['raw_sha256']:
        raise ValueError('Frozen source mismatch')
    stops,rows=load_rows(RAW/'BusStops.csv'),load_rows(RAW/'BusRoutes.csv')
    output=Path(output)
    output.mkdir(parents=True,exist_ok=True)
    rng=random.Random(seed)
    baseline=EventNetwork(stops,rows)
    expected={}
    for pairs in WORKLOADS.values():
        for a,b in pairs:
            routes,stats=baseline.search(a,b,DEPARTURE,PARAMETERS)
            expected[(a,b)]=digest_result(baseline,routes,stats)
    print('Reference outputs validated; full-route cache disabled.',flush=True)
    samples,builds=[],[]
    for workload,pairs in WORKLOADS.items():
        for repetition in range(repeats):
            engines={}
            order=list(METHODS)
            rng.shuffle(order)
            for method in order:
                started=time.perf_counter()
                engines[method]=METHODS[method](stops,rows)
                builds.append(dict(workload=workload,repeat=repetition,method=method,seconds=time.perf_counter()-started))
            for phase in ('first','repeat'):
                for a,b in pairs:
                    order=list(METHODS)
                    rng.shuffle(order)
                    for method in order:
                        engine=engines[method]
                        hits,misses,lower_time=engine.lower_hits,engine.lower_misses,engine.lower_seconds
                        started=time.perf_counter()
                        routes,stats=engine.search(a,b,DEPARTURE,PARAMETERS)
                        seconds=time.perf_counter()-started
                        digest=digest_result(engine,routes,stats)
                        samples.append(dict(workload=workload,repeat=repetition,phase=phase,origin=a,destination=b,
                            method=method,seconds=seconds,lower_hits=engine.lower_hits-hits,lower_misses=engine.lower_misses-misses,
                            lower_seconds=engine.lower_seconds-lower_time,route_count=len(routes),candidate_sha256=digest,
                            matches=digest==expected[(a,b)],stats=stats))
                        if digest!=expected[(a,b)]:
                            (output/'mismatch.json').write_text(json.dumps(samples[-1],indent=2),encoding='utf-8')
                            raise AssertionError('Candidate/cost/counter mismatch; no speed conclusion allowed')
                print(f'{workload} repetition {repetition+1}/{repeats} {phase}: all candidates/costs/counters match.',flush=True)
                (output/'samples.json').write_text(json.dumps(samples,indent=2),encoding='utf-8')
            del engines,engine,routes
            gc.collect()
    memory={}
    for method,cls in METHODS.items():
        gc.collect()
        tracemalloc.start()
        engine=cls(stops,rows)
        gc.collect()
        cold=tracemalloc.get_traced_memory()[0]
        engine.lower_bounds('16159')
        gc.collect()
        retained=tracemalloc.get_traced_memory()[0]
        tracemalloc.reset_peak()
        routes,stats=engine.search('42189','16159',DEPARTURE,PARAMETERS)
        _,peak=tracemalloc.get_traced_memory()
        tracemalloc.stop()
        memory[method]=dict(cold_retained_bytes=cold,with_one_destination_bytes=retained,
                            incremental_query_peak_bytes=max(0,peak-retained))
        assert digest_result(engine,routes,stats)==expected[('42189','16159')]
        del engine,routes
        print(method+' memory measured separately.',flush=True)
    summary=dict(date='2026-10-31',departure=DEPARTURE.isoformat(),repeats=repeats,seed=seed,
        python=platform.python_version(),platform=platform.platform(),source=source,raw_sha256=hashes,
        baseline_search_sha256=baseline_hash,parameters=asdict(PARAMETERS),workloads=WORKLOADS,
        samples=samples,builds=builds,memory=memory,results=summarize(samples,builds),
        mismatches=sum(not s['matches'] for s in samples),lta_calls=0,model_calls=0)
    (output/'experiment.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    (output/'report.md').write_text(report(summary),encoding='utf-8')
    print(json.dumps(summary['results'],indent=2),flush=True)
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',default='results/city_presearch')
    parser.add_argument('--repeats',type=int,default=3)
    parser.add_argument('--seed',type=int,default=31)
    args=parser.parse_args()
    if not 1<=args.repeats<=20:
        parser.error('Use 1 to 20 repeats')
    run(args.output,args.repeats,args.seed)


if __name__=='__main__':
    main()
