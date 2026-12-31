"""Offline, key-free city station demo and reproducible regional showcase."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import time

from experiments.city_planner import city_bundle
from experiments.local_planner import LocalPlanner, UserError


DEPARTURE = '2026-10-31T10:00:00+08:00'
CASES = (
    ('hillford', '42189', '16159', DEPARTURE),
    ('opposite_direction', '42181', '16189', DEPARTURE),
    ('it_signature', '16189', '42171', DEPARTURE),
    ('blk18_cde', '42161', '16159', DEPARTURE),
    ('east_central', '75009', '52009', DEPARTURE),
    ('north_west', '46009', '22009', DEPARTURE),
    ('northeast_east', '65009', '84009', DEPARTURE),
    ('weekday', '42189', '16159', '2026-10-30T18:00:00+08:00'),
    ('late_night', '16189', '42171', '2026-10-31T02:00:00+08:00'),
    ('same_stop', '16189', '16189', DEPARTURE),
)
DISCLAIMER = ('This project is an independent research project and is not affiliated with, '
               'endorsed by, or sponsored by the Land Transport Authority of Singapore, '
               'Google, or Citymapper.')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_candidates(network, routes, rows, departure, parameters, index):
    """Check full outputs, not only the displayed representatives."""
    require(len(routes) == len(rows), 'Route/row count mismatch')
    require(len({r['id'] for r in rows}) == len(rows), 'Duplicate route ID')
    eligible = {r['id'] for r in rows if r['recommendable']}
    require(set(index.route_ids) == eligible, 'Combination lost/added a candidate')
    for route, row in zip(routes, rows):
        arcs = tuple(network.route_arcs(route))
        expected = network.reference(route, departure, parameters)
        for key, value in expected.items():
            require(row[key] == value, f'Candidate evidence changed: {key}')
        n = len(route.legs)
        for key, value in dict(wait_minutes=n*network.headway/2,
                               delay_minutes=n*network.delay_max/2,
                               buffer_minutes=max(0, n-1)*parameters.transfer_walk_minutes).items():
            require(math.isclose(row[key], value, abs_tol=1e-7), f'Boarding accounting: {key}')
        total = sum(row[k] for k in ('ride_minutes', 'wait_minutes', 'buffer_minutes', 'delay_minutes'))
        require(math.isclose(total, row['estimated_total_minutes'], abs_tol=1e-7), 'Time sum mismatch')
        if row['recommendable']:
            require(row['transfers'] <= parameters.max_transfers, 'Transfer bound exceeded')
            require(total <= parameters.max_trip_minutes+1e-7, 'Time bound exceeded')
            require(index.paths[row['id']] == arcs, 'Combination changed stop-event path')


def prefix_options(index, rows, reference_id):
    """Alternatives support the entire travelled event prefix, never just a stop."""
    lookup = {r['id']: r for r in rows}
    reference = index.paths[reference_id]
    junctions = []
    for position in range(1, len(reference)):
        prefix = reference[:position]
        incoming = reference[position-1][0]
        groups = defaultdict(list)
        for rid, path in index.paths.items():
            if len(path) > position and path[:position] == prefix:
                groups[path[position][0]].append(rid)
        if len(groups) < 2:
            continue
        options = []
        for service, ids in sorted(groups.items()):
            best = min(ids, key=lambda rid: (lookup[rid]['estimated_total_minutes'], rid))
            options.append(dict(service_id=service,
                service_no=index.network.services[service].number,
                action='continue' if service == incoming else 'transfer',
                route_ids=sorted(ids), representative_id=best,
                estimated_total_minutes=lookup[best]['estimated_total_minutes'],
                added_boarding_wait_minutes=0 if service == incoming else index.network.headway/2))
        stop = reference[position-1][2]
        junctions.append(dict(stop=stop, stop_name=index.network.stops[stop].name,
            event_position=position, incoming_service=incoming,
            incoming_service_no=index.network.services[incoming].number, options=options))
    return junctions


def make_record(planner, origin, destination, departure):
    started = time.perf_counter()
    result = planner.stations.plan(dict(network='city', origins=[dict(stop=origin)],
        destinations=[dict(stop=destination)], departure_time=departure))
    seconds = time.perf_counter()-started
    state = planner.state(result['plan_id'])
    net, _, _, _, parameters, routes, _ = state['data']
    rows = [planner.public_row(row, net) for row in state['rows']]
    combo = planner.combinations(dict(plan_id=result['plan_id'], origin=origin, destination=destination))
    index = state['combination_index']
    ready = datetime.fromisoformat(result['query']['departure_time'])
    validate_candidates(net, routes, rows, ready, parameters, index)
    representatives = [f['row']['id'] for f in result['families']]
    reference_id = representatives[0] if representatives else None
    # Plan IDs and wall-clock generation timestamps are deliberately not exported.
    return dict(origin=origin, destination=destination, origin_name=net.stops[origin].name,
        destination_name=net.stops[destination].name, departure=ready.isoformat(),
        search_seconds=seconds, search=result['search'], parameters=result['parameters'],
        provenance=result['topology'], rows=rows, representative_ids=representatives,
        candidate_count=result['candidate_count'], eligible_count=result['eligible_count'],
        operating_unknown_count=result['operating_unknown_count'], exclusions=result['exclusions'],
        combination_count=combo['compatible_count'], reference_id=reference_id,
        junctions=prefix_options(index, rows, reference_id) if reference_id else [],
        validation='all_candidates_and_combination_paths_checked')


def escape(value):
    return str(value).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('|', '&#124;').replace('\n', ' ')


def describe(record):
    rows = {row['id']: row for row in record['rows']}
    lines = [f"## {escape(record['origin_name'])} ({record['origin']}) → {escape(record['destination_name'])} ({record['destination']})",
        '', f"参考出发：{record['departure']}。返回 {record['candidate_count']} 条候选，其中默认参考 {record['eligible_count']} 条；"
        f"历史运营窗口未知 {record['operating_unknown_count']} 条。", '',
        '| 搜索状态 | 扩展数 | 丢弃状态数 | 原因 |', '|---|---:|---:|---|']
    for pair in record['search']['pairs']:
        lines.append(f"| {pair['status']} | {pair['expansions']} | {pair.get('pruned_labels', 0)} | {', '.join(pair['reasons']) or '无'} |")
    lines += ['', '达到预算会保留已有候选；状态截断可能漏掉更好的路线。无候选仅说明本次历史路网、运营窗口和搜索约束下未找到参考。', '']
    if not record['representative_ids']:
        return '\n'.join(lines+['本次没有默认参考路线。', ''])
    shown = record['representative_ids'][:3]
    lines += ['下面展示至多 3 个不同服务序列；完整候选及其原始站序保存在本地 JSON。', '',
        '| 路线 ID | 公交序列 | 模型总分钟 | 乘车 | 等待 | 缓冲 | 上车延误 | 换乘 |',
        '|---|---|---:|---:|---:|---:|---:|---:|']
    for rid in shown:
        row = rows[rid]
        services = ' → '.join(leg['service_no'] for leg in row['legs']) or '无需乘车'
        values = ' | '.join(f"{row[k]:.1f}" for k in ('estimated_total_minutes', 'ride_minutes', 'wait_minutes', 'buffer_minutes', 'delay_minutes'))
        lines.append(f"| {rid} | {services} | {values} | {row['transfers']} |")
    for rid in shown:
        row = rows[rid]
        lines += ['', f'### {rid}', '']
        for leg in row['legs']:
            lines.append(f"- 乘 **{leg['service_no']}**：{escape(leg['board_name'])}（{leg['board_stop']}）→ "
                         f"{escape(leg['alight_name'])}（{leg['alight_stop']}）；历史方向 {leg['direction']}，"
                         f"原始站序 {leg['board_sequence']}–{leg['alight_sequence']}。")
        if not row['legs']:
            lines.append('起终点是同一公交站，站到站时间为 0。')
        lines.append(f"\n运营依据：`{row['operating_status']}`。接驳未确认，不包含建筑到车站的步行。")
    if record['junctions']:
        lines += ['', f"### 沿 {record['reference_id']} 的兼容备选", '',
            '假设已经按该路线走完相同的有向停站事件前缀。每项引用一条已有完整候选，'
            '不同站的选项不能任意拼接。总时间仍从原始出发时刻计算，不是实时剩余时间。', '',
            '| 当前站 / 已乘服务 | 选择 | 代表候选 | 支持候选数 | 完整模型分钟 | 本次新增平均等待 |',
            '|---|---|---|---:|---:|---:|']
        shown_junctions = record['junctions'][:6]
        for junction in shown_junctions:
            for option in junction['options']:
                action = '继续乘坐' if option['action'] == 'continue' else '下车换乘'
                lines.append(f"| {escape(junction['stop_name'])}（{junction['stop']}）/ {junction['incoming_service_no']} 路 | {action} {option['service_no']} | "
                    f"{option['representative_id']} | {len(option['route_ids'])} | {option['estimated_total_minutes']:.1f} | "
                    f"{option['added_boarding_wait_minutes']:.1f} |")
        lines += ['', f"共有 {len(record['junctions'])} 个有兼容分支的停站位置；本页展示前 {len(shown_junctions)} 个，全部关联在 JSON 中。",
            '继续坐同车不新增等待或换乘；换车另有缓冲和上车延误。没有实时 ETA，不能据此判断哪辆车先到或赶车成功率。']
    else:
        lines += ['', '所选参考路径上没有找到与已走前段兼容的多服务分支；这不表示全岛没有其他走法。']
    return '\n'.join(lines)+'\n'


def render(records):
    lines = ['# 全岛公交站离线展示与验收', '',
        '本地开发版；历史拓扑 + 假设车程，不是当前班次、实地验证或全局最优路线。无需模型或 LTA 密钥。', '',
        '固定案例是预先选择的覆盖检查，不是随机抽样，成功率不能外推到全岛。默认参考出发日期为 2026-10-31，其他日期逐案标注。', '',
        '| 案例 | 参考出发 | 候选 / 默认参考 | 最短返回模型分钟 | 查询秒数 |',
        '|---|---|---:|---:|---:|']
    for record in records:
        eligible = [r for r in record['rows'] if r['recommendable']]
        best = f"{min(r['estimated_total_minutes'] for r in eligible):.1f}" if eligible else '—'
        lines.append(f"| {escape(record['origin_name'])} → {escape(record['destination_name'])} | {record['departure']} | "
            f"{record['candidate_count']} / {record['eligible_count']} | {best} | {record['search_seconds']:.3f} |")
    source = records[0]['provenance']
    lines += ['', '## 数据与估时边界', '',
        f"历史目录 {source['catalog_stop_count']} 站、{source['pattern_count']} 个方向、{source['stop_event_count']} 个停站事件；"
        f"记录 {source['coverage_gap_count']} 条来源缺口。数据访问日期 {source['accessed_at']}。",
        f"\n路网哈希：`{source['network_sha256']}`。完整来源与处理参数随 JSON 保存。",
        '\n20 km/h、每原始路段至少 0.5 分钟、headway 15 分钟（平均等 7.5 分钟）、每次上车平均延误 1.5 分钟、换乘缓冲 3 分钟。',
        '\n最多 5 次换乘、120 分钟、每对 200 候选和约 200,000 扩展，每站每轮最多 4 个状态。没有地址解析、步行路网或地铁；未知窗口继续标注。',
        '\n验证覆盖全部返回候选的方向、站序、完整分项和组合来源；查询耗时只作本机单次参考，不含报告生成，不是性能基准。', '']
    lines.extend(describe(record) for record in records)
    return '\n'.join(lines)+'\n\n'+DISCLAIMER+'\n'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origin', help='Origin bus stop ID, e.g. 42189')
    parser.add_argument('--destination', help='Destination bus stop ID, e.g. 16159')
    parser.add_argument('--departure', default=DEPARTURE, help='ISO Singapore reference time; not live ETA')
    parser.add_argument('--suite', action='store_true', help='Run ten frozen regional/boundary cases')
    parser.add_argument('--output', type=Path, help='Output directory (report.md and ignored local JSON)')
    args = parser.parse_args(argv)
    if args.suite and (args.origin or args.destination or args.departure != DEPARTURE):
        parser.error('--suite uses frozen cases; do not combine with endpoints or a departure override')
    if not args.suite and not (args.origin and args.destination):
        parser.error('Supply --origin and --destination, or --suite')
    planner = LocalPlanner()
    try:
        # Prebuild once, outside query timing; no API provider is instantiated.
        city_bundle()
        cases = CASES if args.suite else [('custom', args.origin, args.destination, args.departure)]
        records = []
        for name, origin, destination, departure in cases:
            record = make_record(planner, origin, destination, departure)
            record['case'] = name
            records.append(record)
            print(f"{name}: {origin} -> {destination}, candidates={record['eligible_count']}, validated", flush=True)
    except (UserError, ValueError) as exc:
        parser.exit(2, f'Cannot produce reference: {exc}\n')
    out = args.output or Path('results/city_showcase' if args.suite else 'results/city_demo')
    out.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[1]
    paths = ['experiments/city_demo.py', 'experiments/city_planner.py',
             'src/sg_transit/city_routing.py', 'src/sg_transit/city_continuations.py',
             'src/sg_transit/route_combinations.py',
             'experiments/station_planner.py', 'experiments/local_planner.py']
    hashes = {p: hashlib.sha256((root/p).read_bytes()).hexdigest() for p in paths}
    (out/'queries.json').write_text(json.dumps(dict(records=records, source_hashes=hashes,
        lta_requests=0, model_requests=0), ensure_ascii=False, indent=2), encoding='utf-8')
    (out/'report.md').write_text(render(records), encoding='utf-8')
    print(f"Report: {out/'report.md'}", flush=True)


if __name__ == '__main__':
    main()
