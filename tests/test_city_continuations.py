from dataclasses import replace

import pytest

from sg_transit.api import TransitTools
from sg_transit.city_continuations import add_continuations
from sg_transit.city_routing import EventLeg, EventNetwork, EventRoute
from sg_transit.routing import RoutingParameters
from test_city_routing import NOW, network


@pytest.mark.parametrize('origin,destination,departure,expected', [
    ('42159', '42149', '2026-11-03T10:00:00+08:00', [('61-D1', '42159', '42149')]),
    ('42189', '16181', '2026-11-02T10:00:00+08:00', [
        ('174-D1', '42189', '42159'), ('871-D1', '42159', '42079'),
        ('75-D1', '42079', '12109'), ('151-D1', '12109', '16181')]),
    ('16189', '42171', '2026-11-03T21:00:00+08:00', [
        ('151-D2', '16189', '12061'), ('184-D1', '12061', '42071'),
        ('985-D2', '42071', '42171')]),
])
def test_public_plan_contains_downstream_boarding_witness(origin, destination, departure, expected):
    tools = TransitTools()
    plan = tools.call(dict(tool='transit_plan', arguments=dict(network='city', origins=[dict(stop=origin)],
                      destinations=[dict(stop=destination)], departure_time=departure)))['data']
    pair = plan['search']['pairs'][0]
    assert 0 < pair['beam_candidates'] < pair['returned_candidates'] <= 200
    assert pair['expansions'] <= 200000
    args = dict(plan_id=plan['plan_id'], origin=origin, destination=destination)
    page = 0
    checked = 0
    paths = {}
    while checked < plan['eligible_count']:
        view = tools.call(dict(tool='transit_route_combinations', arguments=dict(args, route_page=page)))['data']
        assert view['compatible_count'] == plan['eligible_count']
        for row in view['routes']:
            path = tuple((l['service_id'], l['board_stop'], l['alight_stop']) for l in row['legs'])
            paths[path] = row['id']
        assert view['routes']
        checked += len(view['routes'])
        page += 1
    witnesses = [tuple(expected)]
    if origin == '42159':
        via_plaza = [((first, origin, '42089'), (last, '42089', destination))
                     for first in ('41-D1', '61-D1', '77-D1', '157-D2', '174-D1', '970-D1')
                     for last in ('52-D1', '61-D1', '184-D1') if first != last]
        witnesses.extend(via_plaza)
        for path in via_plaza:
            points = tools.route_detail(plan['plan_id'], paths[path])['points']
            assert [p['stop'] for p in points[:3]] == [origin, '42259', '42089']
        witnesses.extend(((first, origin, '42079'), ('75-D1', '42079', destination))
                         for first in ('66-D1', '871-D1'))
    if origin == '16189':
        first = ('151-D2', '16189', '12061')
        witnesses.append((first, ('61-D2', '12061', '42171')))
        witnesses.extend((first, (feeder, '12061', '42071'), (final, '42071', '42171'))
                         for feeder in ('52-D2', '75-D2', '184-D1')
                         for final in ('61-D2', '157-D1', '174-D2', '970-D2', '985-D2'))
    for witness in witnesses:
        detail = tools.route_detail(plan['plan_id'], paths[witness])
        assert detail['transfers'] == len(witness) - 1
        assert detail['wait_minutes'] == 7.5 * len(witness)
        assert all(l['operating_status'] == 'within_historical_window' for l in detail['legs'])


def test_retimed_suffix_requires_open_boarding_event_and_contiguous_source():
    _, stops, rows = network([('1', '1', 'ABC'), ('2', '1', 'BCD')])
    seed = EventRoute('A', 'D', (EventLeg('1-D1', 0, 1), EventLeg('2-D1', 0, 2)))
    params = RoutingParameters()
    stats = dict(expansions=0, reasons=[])
    def recover(parameters=params):
        return add_continuations(EventNetwork(stops, rows), [seed], NOW, parameters, stats)[0]
    assert len(recover()) == 2
    assert recover(replace(params, max_candidates=1)) == [seed]
    closed = next(r for r in rows if r['BusStopCode'] == 'C' and r['ServiceNo'] == '2')
    closed['WD_FirstBus'] = closed['WD_LastBus'] = '-'
    assert recover() == [seed]

    closed['WD_FirstBus'] = closed['WD_LastBus'] = ''
    assert len(recover()) == 2  # unknown window stays eligible
    next(r for r in rows if r['BusStopCode'] == 'C' and r['ServiceNo'] == '1')['StopSequence'] = '4'
    assert recover() == [seed]


def test_station_search_finds_unseeded_feeder_and_final_only_within_bounds():
    _, stops, rows = network([('1', '1', 'AB'), ('2', '1', 'BD'),
                              ('3', '1', 'BC'), ('4', '1', 'CD')])
    seed = EventRoute('A', 'D', (EventLeg('1-D1', 0, 1), EventLeg('2-D1', 0, 1)))
    target = EventRoute('A', 'D', (seed.legs[0], EventLeg('3-D1', 0, 1), EventLeg('4-D1', 0, 1)))

    def recover(**bounds):
        return add_continuations(EventNetwork(stops, rows), [seed], NOW,
                                 RoutingParameters(**bounds), dict(expansions=0, reasons=[]))

    assert target in recover()[0]
    assert target not in recover(max_transfers=1)[0]
    limited, stats = recover(max_expansions=1)
    assert limited == [seed] and stats['expansions'] == 1 and stats['continuation_budget_limited']
    closed = next(row for row in rows if row['ServiceNo'] == '3' and row['BusStopCode'] == 'B')
    closed['WD_FirstBus'] = closed['WD_LastBus'] = '-'
    assert target not in recover()[0]
