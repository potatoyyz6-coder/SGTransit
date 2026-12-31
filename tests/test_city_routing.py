from dataclasses import replace
from datetime import datetime

import pytest

from sg_transit.city_routing import EventNetwork, EventLeg, EventRoute, operating
from sg_transit.route_combinations import CombinationIndex
from sg_transit.routing import RoutingParameters
from sg_transit.snapshot_reference import SGT


NOW = datetime(2026,10,30,10,tzinfo=SGT)


def network(patterns):
    codes = sorted({s for _,_,stops in patterns for s in stops})
    stops = [dict(BusStopCode=s,Description=s,Longitude='103.8',Latitude='1.3') for s in codes]
    rows = []
    for number,direction,path in patterns:
        for i,s in enumerate(path):
            rows.append(dict(ServiceNo=number,Direction=direction,StopSequence=str(i+1),BusStopCode=s,Distance=str(i/3),
                WD_FirstBus='0000',WD_LastBus='2359',SAT_FirstBus='0000',SAT_LastBus='2359',SUN_FirstBus='0000',SUN_LastBus='2359'))
    return EventNetwork(stops,rows),stops,rows


def test_direct_transfer_zero_and_unreachable():
    net,_,_ = network([('1','1','ABC'),('2','1','CDE')])
    p = RoutingParameters()
    routes,stats = net.search('A','E',NOW,p)
    assert routes and all(len(r.legs)==2 for r in routes)
    row = net.reference(routes[0],NOW,p)
    assert row['transfers']==1 and row['wait_minutes']==15 and row['buffer_minutes']==3
    assert row['estimated_total_minutes']==pytest.approx(25)
    assert not stats['complete']
    routes,stats = net.search('A','A',NOW,p)
    assert routes==[EventRoute('A','A')] and stats['complete']
    assert net.reference(routes[0],NOW,p)['estimated_total_minutes']==0
    assert net.search('E','A',NOW,p)[1]['status']=='unreachable_in_loaded_directed_topology'


def test_loop_uses_events_and_same_vehicle_does_not_add_wait():
    net,_,_ = network([('96','1','ABCBDE')])
    p = RoutingParameters()
    # Ride through both B visits on one bus, no fictitious second boarding.
    route = EventRoute('A','E',(EventLeg('96-D1',0,5),))
    row = net.reference(route,NOW,p)
    assert row['wait_minutes']==7.5 and row['transfers']==0 and row['delay_minutes']==1.5
    assert [x['visit_number'] for x in row['points'] if x['stop']=='B']==[1,2]
    assert [x['sequence'] for x in row['points']]==list(range(1,7))
    assert net.search('C','E',NOW,p)[0]
    assert all(r.legs[0].board_index==2 for r in net.search('C','E',NOW,p)[0])
    with pytest.raises(ValueError):
        net.route_arcs(EventRoute('C','B',(EventLeg('96-D1',2,1),)))


def test_missing_sequence_blocks_only_missing_connection():
    _,stops,rows = network([('1','1','ABCDE')])
    rows = [r for r in rows if r['StopSequence']!='3']
    net = EventNetwork(stops,rows)
    p=RoutingParameters()
    assert net.search('A','B',NOW,p)[0] and net.search('D','E',NOW,p)[0]
    assert not net.search('A','E',NOW,p)[0]
    assert net.gaps[0]['reason']=='missing_sequence_connection_blocked'
    with pytest.raises(ValueError,match='Missing'):
        net.route_arcs(EventRoute('A','E',(EventLeg('1-D1',0,3),)))
    row=net.reference(net.search('D','E',NOW,p)[0][0],NOW,p)
    assert [x['sequence'] for x in row['points']]==[4,5]


def test_service_history_direction_and_transfer_bounds():
    net,_,_ = network([('1','1','AB'),('1','2','BC'),('2','1','BC')])
    p=RoutingParameters()
    routes,_ = net.search('A','C',NOW,p)
    assert routes and all([l.service_id for l in r.legs]==['1-D1','2-D1'] for r in routes)
    assert not net.search('A','C',NOW,replace(p,max_transfers=0))[0]
    assert not net.search('A','C',NOW,replace(p,max_trip_minutes=5))[0]
    assert not net.search('A','C',NOW,replace(p,max_transfer_gap=5))[0]
    with pytest.raises(ValueError,match='reboarding'):
        net.route_arcs(EventRoute('A','C',(EventLeg('1-D1',0,1),EventLeg('1-D2',0,1))))
    chain = [(str(i),'1',chr(65+i)+chr(66+i)) for i in range(7)]
    net,_,_=network(chain)
    assert not net.search('A','H',NOW,p)[0]  # seven buses exceeds five transfers
    net,_,_=network([('1','1','ABC'),('2','1','CAD')])
    with pytest.raises(ValueError,match='detour'):
        net.route_arcs(EventRoute('A','D',(EventLeg('1-D1',0,2),EventLeg('2-D1',0,2))))


def test_unknown_windows_retained_and_closed_windows_rejected():
    _,stops,rows=network([('1','1','ABC')])
    for r in rows:
        r['WD_FirstBus']=r['WD_LastBus']='-'
    net=EventNetwork(stops,rows)
    assert not net.search('A','C',NOW,RoutingParameters())[0]
    for r in rows:
        r['WD_FirstBus']=r['WD_LastBus']=''
    net=EventNetwork(stops,rows)
    routes,_=net.search('A','C',NOW,RoutingParameters())
    assert routes and net.reference(routes[0],NOW,RoutingParameters())['operating_status']=='unknown'
    row=dict(WD_FirstBus='2200',WD_LastBus='0100',SAT_FirstBus='0600',SAT_LastBus='2300')
    assert operating(row,datetime(2026,10,31,0,30,tzinfo=SGT))=='within_historical_window'


def test_budget_reproducibility_and_original_branch_provenance():
    net,_,_=network([('1','1','ABCBD'),('2','1','BFD')])
    p=RoutingParameters()
    a,stats=net.search('A','D',NOW,p)
    assert a==net.search('A','D',NOW,p)[0]
    assert net.search('A','D',NOW,replace(p,max_expansions=1))[1]['status']=='budget_exceeded'
    index=CombinationIndex(net,[(str(i),r) for i,r in enumerate(a)])
    view=index.view('A','D')
    assert view['compatible_count']==len(a)
    assert set(index.route_ids)=={str(i) for i in range(len(a))}
    for rid,r in zip(map(str,range(len(a))),a):
        assert index.paths[rid]==tuple(net.route_arcs(r))
    with pytest.raises(ValueError,match='incompatible'):
        index.view('A','D',selection=[999999])


def test_original_cases_and_hillford_gateway_integration():
    from sg_transit.api import TransitTools
    gateway=TransitTools()
    result=gateway.call({'tool':'transit_find_stops','arguments':{'network':'city','text':'The Hillford'}})
    assert result['ok'] and result['data']['stops'][0]['id']=='42189'
    assert result['data']['stops'][0]['covered']
    assert any(s['id']=='42181' for s in result['data']['stops'])
    result=gateway.call({'tool':'transit_plan','arguments':dict(network='city',origins=[{'stop':'42189'}],
        destinations=[{'stop':'16159'}],departure_time='2026-10-31T10:00:00+08:00')})
    assert result['ok']
    data=result['data']
    assert data['eligible_count'] and data['topology']['repeated_stop_patterns']>200
    row=data['routes'][0]
    assert row['origin']=='42189' and row['destination']=='16159' and row['transfers']<=5
    assert row['estimated_total_minutes']<=120 and row['reference_total_minutes'] is None
    detail=gateway.call({'tool':'transit_route_detail','arguments':dict(plan_id=data['plan_id'],route_id=row['id'])})
    assert detail['ok'] and detail['data']['points']
    for key in ('ride_minutes','wait_minutes','buffer_minutes','delay_minutes'):
        assert detail['data'][key]==row[key]
    view=gateway.call({'tool':'transit_route_combinations','arguments':dict(plan_id=data['plan_id'],origin='42189',destination='16159')})
    assert view['ok'] and view['data']['compatible_count']==data['eligible_count']
    assert all('board_sequence' in leg for leg in row['legs'])


def test_small_network_agrees_with_independent_route_enumerator():
    from sg_transit.models import Stop,TransitNetwork,TransitService
    from sg_transit.routing import enumerate_routes,expected_time
    patterns=[('1','1','ABCD'),('2','1','ACE'),('3','1','DE'),('4','1','BFE')]
    net,_,_=network(patterns)
    original=TransitNetwork([Stop(s,s) for s in net.stops],
        [TransitService(p.id,p.stops,tuple(b-a for a,b in zip(p.prefix_minutes,p.prefix_minutes[1:])),15,3)
         for p in net.services.values()])
    p=RoutingParameters(max_transfers=2,max_candidates=10000)
    for origin,destination in [('A','E'),('B','E'),('A','D'),('F','E')]:
        baseline=enumerate_routes(original,origin,destination,p)
        found,_=net.search(origin,destination,NOW,p,labels_per_stop=16)
        assert min(net.reference(r,NOW,p)['estimated_total_minutes'] for r in found)==pytest.approx(
            min(expected_time(r,original) for r in baseline))


