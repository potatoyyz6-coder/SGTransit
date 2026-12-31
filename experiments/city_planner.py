"""Local all-source station planning adapter; no HTTP, ETA or geocoding."""
from collections import Counter
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from functools import lru_cache
import hashlib
import json
import secrets

from data.real.build_subset import RAW, load_rows
from experiments.blk18_cde_case import ROOT, Settings
from sg_transit.city_continuations import add_continuations
from sg_transit.city_routing import EventNetwork
from sg_transit.snapshot_reference import SGT


@lru_cache(maxsize=1)
def city_bundle():
    manifest = ROOT/'data/real/sources.json'
    source = json.loads(manifest.read_text(encoding='utf-8'))
    hashes = {name:hashlib.sha256((RAW/name).read_bytes()).hexdigest() for name in ('BusStops.csv','BusRoutes.csv')}
    if hashes != source['raw_sha256']:
        raise ValueError('Frozen source hash mismatch')
    network = EventNetwork(load_rows(RAW/'BusStops.csv'),load_rows(RAW/'BusRoutes.csv'))
    assumptions = dict(speed_kmh=20,min_segment_minutes=.5,headway_minutes=15,delay_max_minutes=3)
    digest = hashlib.sha256(json.dumps(dict(raw=hashes,assumptions=assumptions,format='ordered_events_v1'),sort_keys=True).encode()).hexdigest()
    info = dict(data_kind='historical_topology_with_assumed_timing',source_url=source['source_url'],
        source_commit=source['commit'],accessed_at=source['accessed_at'],upstream_accessed_at=source.get('upstream_accessed_at'),
        raw_sha256=hashes,sources_manifest_sha256=hashlib.sha256(manifest.read_bytes()).hexdigest(),network_sha256=digest,
        scope='All valid directed patterns in the frozen local CSV, not a guarantee of current island-wide coverage',
        pattern_count=len(network.services),catalog_stop_count=len(network.stops),covered_stop_count=len(network.covered),
        repeated_stop_patterns=sum(len(set(p.stops)) < len(p.stops) for p in network.services.values()),
        stop_event_count=sum(len(p.stops) for p in network.services.values()),coverage_gaps=network.gaps[:12],
        coverage_gap_count=len(network.gaps),omitted_coverage_gaps=max(0,len(network.gaps)-12),
        coverage_gaps_sha256=hashlib.sha256(json.dumps(network.gaps,sort_keys=True).encode()).hexdigest(),
        assumed_timing=assumptions,api_calls=0,processing='Preserve original direction, sequence and repeated visits; bounded boarding-round search')
    return network,{}, {},info


def plan_city(stations, body):
    from experiments.station_planner import endpoint_families
    bundle = city_bundle()
    network,_,_,provenance = bundle
    if body.get('mode','model') != 'model' or body.get('consent') is True:
        stations.fail('City station search is offline only.','offline_only')
    origins = stations.endpoints(body.get('origins'),'access_minutes',network)
    destinations = stations.endpoints(body.get('destinations'),'egress_minutes',network)
    buffer = body.get('buffer',3)
    if type(buffer) is not int or buffer not in range(1,6):
        stations.fail('Transfer buffer must be an integer from 1 to 5.')
    try:
        value = body.get('departure_time')
        if value is not None and (not isinstance(value,str) or not 16 <= len(value) <= 40):
            raise ValueError()
        departure = datetime.fromisoformat(value) if value is not None else stations.owner.now()
        departure = departure.replace(tzinfo=SGT) if departure.tzinfo is None else departure.astimezone(SGT)
        if not 2000 <= departure.year <= 2100:
            raise ValueError()
    except (TypeError,ValueError,OverflowError):
        stations.fail('Use a valid Singapore departure date and time.','invalid_departure')
    parameters = replace(Settings(transfer_buffer=buffer).routing(),max_candidates=200,max_expansions=200000)
    rows,routes,pairs = [],[],[]
    used_budget = 0
    for origin in origins:
        ready = departure+timedelta(minutes=origin['access_minutes'] or 0)
        for destination in destinations:
            if used_budget >= stations.MAX_EXPANSIONS:
                found,stats = [],dict(status='budget_not_searched',complete=False,expansions=0,candidates=0,reasons=['shared_query_budget'])
            else:
                bounded = replace(parameters,max_expansions=stations.MAX_EXPANSIONS-used_budget)
                # Date/ready time participates: historical windows affect boarding.
                key = ('city',provenance['network_sha256'],origin['stop'],destination['stop'],ready.isoformat(),bounded)
                cached = stations.cache.get(key)
                if cached is None:
                    found,stats = network.search(origin['stop'],destination['stop'],ready,bounded)
                    found,stats = add_continuations(network,found,ready,bounded,stats)
                    stations.cache[key] = (found,dict(stats))
                    while len(stations.cache) > 24:
                        stations.cache.popitem(last=False)
                    stats = {**stats,'cache_hit':False}
                else:
                    found,stats = cached
                    stations.cache.move_to_end(key)
                    stats = {**stats,'cache_hit':True}
            used_budget += stats['expansions']
            pair_rows = []
            for route in found:
                public = network.reference(route,ready,parameters)
                access,egress = origin['access_minutes'],destination['egress_minutes']
                total = None if access is None or egress is None else access+public['estimated_total_minutes']+egress
                public.update(id=f'R{len(rows)+1:05d}',access_minutes=access,egress_minutes=egress,
                    reference_total_minutes=total,ready_at=ready.isoformat(),
                    reference_arrival_at=None if total is None else (departure+timedelta(minutes=total)).isoformat(),
                    timing_basis='historical_all_source_event_model_no_live_eta')
                row = {**public,'route':dict(origin=route.origin,destination=route.destination),'_city_public':public}
                rows.append(row)
                routes.append(route)
                pair_rows.append(row)
            pairs.append(dict(origin=origin['stop'],destination=destination['stop'],**stats,
                eligible_count=sum(r['recommendable'] for r in pair_rows),returned_candidates=len(found),
                operating_unknown_count=sum(r['operating_status']=='unknown' for r in pair_rows)))
    query = dict(network='city',origins=origins,destinations=destinations,departure_time=departure.isoformat(),
                 parameters=asdict(parameters),network_sha256=provenance['network_sha256'])
    qhash = hashlib.sha256(json.dumps(query,sort_keys=True).encode()).hexdigest()
    stats = dict(method='bounded_boarding_round_labels',complete=all(p['complete'] for p in pairs),
                 expansions=used_budget,candidates=len(rows),pairs=pairs)
    identifier = secrets.token_urlsafe(12)
    info = dict(requests=0,source='model',warning='Historical data and assumed timing; no live arrivals')
    stations.owner.plans[identifier] = dict(query_type='city_stations',case='city',mode='model',buffer=buffer,
        data=(*bundle,parameters,routes,stats),rows=rows,created=stations.owner.clock(),query=query,query_sha256=qhash,info=info)
    while len(stations.owner.plans) > 3:
        stations.owner.plans.popitem(last=False)
    lookup = {r['id']:r for r in rows}
    families = endpoint_families(rows)
    return dict(plan_id=identifier,case='city',query_type='city_stations',mode='model',query=query,query_sha256=qhash,
        decision_at=departure.isoformat(),computed_at=stations.owner.now().isoformat(),info=info,
        candidate_count=len(rows),eligible_count=sum(r['recommendable'] for r in rows),
        operating_unknown_count=sum(r['operating_status']=='unknown' for r in rows),search=stats,
        exclusions=dict(Counter(x for r in rows for x in r['exclusion_reasons'])),
        families=[dict(row=lookup[f['representative_id']]['_city_public'],
            variants=[dict(id=rid,total=lookup[rid]['estimated_total_minutes'],
                           transfers=[l['alight_name'] for l in lookup[rid]['legs'][:-1]]) for rid in f['variant_ids']]) for f in families],
        parameters=asdict(parameters),topology=provenance)
