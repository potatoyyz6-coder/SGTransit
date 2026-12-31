"""Reproduce an offline all-source station check; no model or LTA requests."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import time
import tracemalloc

from sg_transit.api import TransitTools
from experiments.city_planner import city_bundle
from sg_transit.routing import RoutingParameters
from sg_transit.snapshot_reference import SGT

CASES = [('42189','16159'),('42181','16189'),('16189','42171'),('42161','16159'),
         ('75009','52009'),('46009','22009'),('65009','84009')]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',default='tmp/city_check_20261030')
    args=parser.parse_args()
    out=Path(args.output)
    out.mkdir(parents=True,exist_ok=True)
    start=time.perf_counter()
    net,_,_,source=city_bundle()
    build_seconds=time.perf_counter()-start
    gateway=TransitTools()
    records=[]
    for origin,destination in CASES:
        query=dict(network='city',origins=[{'stop':origin}],destinations=[{'stop':destination}],
                   departure_time='2026-10-31T10:00:00+08:00')
        start=time.perf_counter()
        result=gateway.call(dict(tool='transit_plan',arguments=query))
        seconds=time.perf_counter()-start
        if not result['ok']:
            raise RuntimeError(result['error']['code'])
        data=result['data']
        state=gateway.planner.state(data['plan_id'])
        for route,row in zip(state['data'][5],state['rows']):
            net.route_arcs(route)
            if row['recommendable']:
                assert row['transfers']<=5 and row['estimated_total_minutes']<=120+1e-8
                assert abs(sum(row[k] for k in ('ride_minutes','wait_minutes','buffer_minutes','delay_minutes'))-row['estimated_total_minutes'])<1e-7
        start=time.perf_counter()
        again=gateway.call(dict(tool='transit_plan',arguments=query))
        warm_seconds=time.perf_counter()-start
        assert again['ok'] and again['data']['routes']==data['routes']
        if data['routes']:
            combo=gateway.call(dict(tool='transit_route_combinations',arguments=dict(plan_id=data['plan_id'],origin=origin,destination=destination)))
            assert combo['ok'] and combo['data']['compatible_count']==data['eligible_count']
        record=dict(origin=origin,destination=destination,origin_name=net.stops[origin].name,
                    destination_name=net.stops[destination].name,seconds=round(seconds,4),cached_seconds=round(warm_seconds,4),
                    response_bytes=len(json.dumps(result,ensure_ascii=False).encode()),eligible_count=data['eligible_count'],
                    routes=data['routes'],search=data['search'])
        records.append(record)
        print(json.dumps({k:record[k] for k in ('origin','destination','seconds','eligible_count')},ensure_ascii=True),flush=True)
    # Separate instrumented run: timings above are not distorted by tracing.
    tracemalloc.start()
    net.search('42189','16159',datetime(2026,10,31,10,tzinfo=SGT),RoutingParameters(max_candidates=200,max_expansions=200000))
    _,peak=tracemalloc.get_traced_memory()
    tracemalloc.stop()
    summary=dict(reference_departure='2026-10-31T10:00:00+08:00',build_seconds=round(build_seconds,4),
        cases=len(records),cases_with_candidates=sum(r['eligible_count']>0 for r in records),
        max_query_seconds=max(r['seconds'] for r in records),max_response_bytes=max(r['response_bytes'] for r in records),
        search_python_peak_bytes=peak,source=source,lta_requests=0,model_requests=0,
        limitation='Historical/model candidates; bounded search, missing-sequence links blocked, no real journey validation')
    (out/'queries.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8')
    (out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    (out/'coverage_gaps.json').write_text(json.dumps(net.gaps,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in summary.items() if k!='source'},ensure_ascii=True),flush=True)


if __name__=='__main__':
    main()
