"""Boundary cases for core routing: loops, reverse direction, unreachable, extreme headways."""
from datetime import datetime
import math

import numpy as np
import pytest

from sg_transit.city_routing import EventNetwork
from sg_transit.models import Leg, Route, Stop, TransitNetwork, TransitService
from sg_transit.routing import RoutingParameters, enumerate_routes
from sg_transit.simulation import evaluate
from sg_transit.snapshot_reference import SGT

NOW = datetime(2026, 10, 30, 10, tzinfo=SGT)


def event_network(patterns, **timing):
    codes = sorted({s for _, _, stops in patterns for s in stops})
    stops = [dict(BusStopCode=s, Description=s, Longitude='103.8', Latitude='1.3') for s in codes]
    rows = []
    for number, direction, path in patterns:
        for i, s in enumerate(path):
            rows.append(dict(ServiceNo=number, Direction=direction, StopSequence=str(i + 1), BusStopCode=s,
                             Distance=str(i / 3), WD_FirstBus='0000', WD_LastBus='2359', SAT_FirstBus='0000',
                             SAT_LastBus='2359', SUN_FirstBus='0000', SUN_LastBus='2359'))
    return EventNetwork(stops, rows, **timing)


def line_network(headway=10.0):
    stops = [Stop(c, c) for c in "ABCD"]
    return TransitNetwork(stops, [TransitService("1", tuple("ABC"), (5.0, 5.0), headway),
                                  TransitService("2", tuple("CD"), (4.0,), headway)])


# --- loops -------------------------------------------------------------------------

def test_loop_terminal_is_reachable_on_its_last_visit_only():
    net = event_network([('7', '1', 'ABCA')])
    routes, stats = net.search('B', 'A', NOW, RoutingParameters())
    assert stats['status'] != 'unreachable_in_loaded_directed_topology'
    assert [(r.legs[0].board_index, r.legs[0].alight_index) for r in routes] == [(1, 3)]


def test_loop_origin_equals_destination_is_a_zero_ride_not_a_lap():
    net = event_network([('7', '1', 'ABCA')])
    routes, stats = net.search('A', 'A', NOW, RoutingParameters())
    assert stats['status'] == 'same_stop' and routes[0].legs == ()
    assert net.reference(routes[0], NOW, RoutingParameters())['estimated_total_minutes'] == 0


def test_legacy_model_rejects_circular_service_instead_of_mis_routing():
    with pytest.raises(ValueError, match="circular"):
        TransitService("loop", tuple("ABA"), (1.0, 1.0), 10.0)


# --- reverse direction and unreachable ---------------------------------------------

def test_reverse_direction_uses_only_the_opposite_pattern():
    net = event_network([('9', '1', 'ABC'), ('9', '2', 'CBA')])
    forward, _ = net.search('A', 'C', NOW, RoutingParameters())
    back, _ = net.search('C', 'A', NOW, RoutingParameters())
    assert {l.service_id for r in forward for l in r.legs} == {'9-D1'}
    assert {l.service_id for r in back for l in r.legs} == {'9-D2'}


def test_one_way_service_gives_no_route_against_travel_direction():
    net = event_network([('9', '1', 'ABC')])
    routes, stats = net.search('C', 'A', NOW, RoutingParameters())
    assert routes == [] and stats['status'] == 'unreachable_in_loaded_directed_topology'


def test_legacy_search_against_direction_and_unknown_stop():
    net = line_network()
    assert enumerate_routes(net, "C", "A") == []
    assert enumerate_routes(net, "A", "A")[0].legs == []
    with pytest.raises(ValueError):
        enumerate_routes(net, "A", "Z")


def test_transfer_limit_zero_keeps_direct_and_drops_transfer_routes():
    net = line_network()
    assert [r.services for r in enumerate_routes(net, "A", "C", RoutingParameters(max_transfers=0))] == [("1",)]
    assert enumerate_routes(net, "A", "D", RoutingParameters(max_transfers=0)) == []
    assert [r.services for r in enumerate_routes(net, "A", "D", RoutingParameters(max_transfers=1))] == [("1", "2")]


# --- extreme departure intervals ---------------------------------------------------

@pytest.mark.parametrize("headway", [0, -5, float("nan"), float("inf")])
def test_invalid_headways_are_rejected(headway):
    with pytest.raises(ValueError):
        TransitService("x", tuple("AB"), (1.0,), headway)
    with pytest.raises(ValueError):
        event_network([('1', '1', 'AB')], headway=headway)


def test_huge_headway_is_a_budget_miss_not_unreachable():
    net = event_network([('1', '1', 'ABC')], headway=1000)
    routes, stats = net.search('A', 'C', NOW, RoutingParameters())
    assert routes == []
    assert stats['status'] == 'bounded_no_candidate'  # topology exists; timing bound rejects it
    assert net.lower_bounds('C')['A'] < 10


def test_tiny_headway_allows_transfer_with_negligible_wait():
    net = event_network([('1', '1', 'ABC'), ('2', '1', 'CDE')], headway=0.01)
    routes, _ = net.search('A', 'E', NOW, RoutingParameters())
    row = net.reference(routes[0], NOW, RoutingParameters())
    assert row['transfers'] == 1 and row['wait_minutes'] == pytest.approx(0.01)
    assert math.isfinite(row['estimated_total_minutes'])


def test_extremely_long_headway_keeps_route_and_simulation_stays_finite():
    net = line_network(headway=1000.0)
    routes = enumerate_routes(net, "A", "C", RoutingParameters())
    assert len(routes) == 1
    result = evaluate(routes[0], net, samples=200, seed=3)
    assert np.isfinite(result.durations).all()
    assert result.summary.mean_wait_minutes <= 1000.0
    assert result.summary.mean_minutes >= routes[0].ride_minutes


def test_simulation_is_deterministic_for_equal_seed_and_headway():
    net = line_network()
    route = Route("A", "D", [Leg("1", "A", "C", 10.0, 5.0), Leg("2", "C", "D", 4.0, 5.0, 3.0)])
    a = evaluate(route, net, samples=100, seed=11).durations
    b = evaluate(route, net, samples=100, seed=11).durations
    assert np.array_equal(a, b)
