from dataclasses import replace
from datetime import timedelta
import random

import pytest

from experiments.city_presearch import CachedBounds, IndexedFragments, METHODS, verify_baseline
from experiments.city_presearch_benchmark import digest_result
from sg_transit.city_routing import EventNetwork
from sg_transit.routing import RoutingParameters
from test_city_routing import network, NOW


def compare(stops,rows,pairs,parameters,departure=NOW):
    original=EventNetwork(stops,rows)
    engines=[cls(stops,rows) for cls in METHODS.values()]
    for a,b in pairs:
        routes,stats=original.search(a,b,departure,parameters)
        expected=digest_result(original,routes,stats,departure,parameters)
        for engine in engines:
            other,counts=engine.search(a,b,departure,parameters)
            assert other==routes and counts==stats
            assert digest_result(engine,other,counts,departure,parameters)==expected


@pytest.mark.parametrize('changes', [{},{'max_candidates':2},{'max_expansions':3},
                                   {'max_transfers':0},{'max_trip_minutes':12},{'max_transfer_gap':1}])
def test_loops_directions_gaps_and_budgets_match(changes):
    _,stops,rows=network([('1','1','ABCBD'),('2','1','BFE'),('2','2','ED'),('3','1','EAC'),('4','1','CFD')])
    rows=[r for r in rows if not (r['ServiceNo']=='4' and r['StopSequence']=='2')]
    for r in rows:
        if r['ServiceNo']=='3':
            r['WD_FirstBus']=r['WD_LastBus']=''
    p=replace(RoutingParameters(),**changes)
    compare(stops,rows,[('A','E'),('C','E'),('F','D'),('A','A'),('D','F')],p)


def test_seeded_small_graphs_all_endpoint_pairs_match():
    rng=random.Random(31)
    for _ in range(3):
        patterns=[(str(i),'1',''.join(rng.choices('ABCDEF',k=5))) for i in range(6)]
        _,stops,rows=network(patterns)
        codes=[s['BusStopCode'] for s in stops]
        compare(stops,rows,[(a,b) for a in codes for b in codes],
                RoutingParameters(max_transfers=2,max_candidates=20,max_expansions=2000))


def test_lower_cache_is_bounded_snapshot_owned_and_not_route_answers():
    _,stops,rows=network([('1','1','ABC'),('2','1','CBD')])
    engine=CachedBounds(stops,rows,cache_size=1)
    lower=engine.lower_bounds('D')
    rows[0]['Distance']='9000'
    assert lower==EventNetwork(stops,[dict(r,Distance=str((int(r['StopSequence'])-1)/3)) for r in rows]).lower_bounds('D')
    with pytest.raises(TypeError):
        lower['D']=99
    engine.lower_bounds('D')
    assert engine.lower_hits==1 and engine.lower_misses==1
    engine.lower_bounds('C')
    engine.lower_bounds('D')
    assert engine.lower_misses==3 and len(engine._bounds)==1
    assert all(isinstance(v,float) for v in engine._bounds['D'].values())
    with pytest.raises(ValueError):
        CachedBounds(stops,rows,cache_size=0)


def test_departure_windows_are_recomputed_after_lower_cache_hit():
    _,stops,rows=network([('1','1','ABC')])
    for row in rows:
        row['WD_FirstBus']='1000'
        row['WD_LastBus']='1100'
    engine=IndexedFragments(stops,rows)
    p=RoutingParameters()
    assert engine.search('A','C',NOW,p)[0]
    assert not engine.search('A','C',NOW+timedelta(hours=4),p)[0]
    assert engine.lower_hits==1


def test_fingerprint_checks_time_and_counters_not_only_route_count():
    net,_,_=network([('1','1','ABC')])
    p=RoutingParameters()
    routes,stats=net.search('A','C',NOW,p)
    original=digest_result(net,routes,stats,NOW,p)
    assert digest_result(net,routes,{**stats,'expansions':999},NOW,p)!=original
    net.headway=18
    assert digest_result(net,routes,stats,NOW,p)!=original
    assert verify_baseline()


def test_baseline_drift_requires_explicit_review(monkeypatch):
    import experiments.city_presearch as module
    monkeypatch.setattr(module,'BASELINE_SEARCH_SHA256','changed')
    with pytest.raises(RuntimeError,match='changed'):
        verify_baseline()


def test_full_source_hillford_parity_without_network():
    from data.real.build_subset import RAW,load_rows
    stops=load_rows(RAW/'BusStops.csv')
    rows=load_rows(RAW/'BusRoutes.csv')
    compare(stops,rows,[('42189','16159')],RoutingParameters(max_candidates=200,max_expansions=200000))
