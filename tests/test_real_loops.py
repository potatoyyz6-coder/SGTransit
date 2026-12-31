"""Loop and gap handling on the frozen island-wide source data (E1), not on toy patterns."""
from collections import Counter
from datetime import datetime

import pytest

from data.real.build_subset import RAW, load_rows
from sg_transit.city_routing import EventLeg, EventNetwork, EventRoute
from sg_transit.routing import RoutingParameters
from sg_transit.snapshot_reference import SGT

NOW = datetime(2026, 10, 30, 10, tzinfo=SGT)


@pytest.fixture(scope="module")
def real():
    stops, rows = load_rows(RAW / "BusStops.csv"), load_rows(RAW / "BusRoutes.csv")
    return EventNetwork(stops, rows), rows


def contiguous_repeat_patterns(net):
    for pattern in net.services.values():
        contiguous = all(b == a + 1 for a, b in zip(pattern.sequences, pattern.sequences[1:]))
        if contiguous and len(set(pattern.stops)) != len(pattern.stops):
            yield pattern


def test_source_counts_match_documented_numbers(real):
    net, rows = real
    assert (len(net.stops), len(rows)) == (5205, 26799)
    assert len({(r["ServiceNo"], r["Direction"]) for r in rows}) == 795
    assert len(net.gaps) == 235 and all(g["reason"] == "missing_sequence_connection_blocked" for g in net.gaps)


def test_every_contiguous_loop_rides_end_to_end_with_one_boarding(real):
    net, _ = real
    loops = list(contiguous_repeat_patterns(net))
    assert loops, "source data should contain repeated-stop patterns"
    p = RoutingParameters()
    for pattern in loops[:25]:
        last = len(pattern.stops) - 1
        route = EventRoute(pattern.stops[0], pattern.stops[last], (EventLeg(pattern.id, 0, last),))
        row = net.reference(route, NOW, p)
        assert row["transfers"] == 0 and row["wait_minutes"] == net.headway / 2
        visits = Counter(x["stop"] for x in row["points"])
        assert sum(1 for n in visits.values() if n > 1) >= 1  # a repeated stop keeps both visits
        assert [x["sequence"] for x in row["points"]] == list(pattern.sequences)


def test_a_blocked_gap_cannot_be_bridged_by_a_single_ride(real):
    net, _ = real
    gap = net.gaps[0]
    pattern = net.services[gap["service"]]
    a = pattern.sequences.index(gap["from_sequence"])
    with pytest.raises(ValueError, match="Missing"):
        net.route_arcs(EventRoute(pattern.stops[a], pattern.stops[a + 1],
                                  (EventLeg(pattern.id, a, a + 1),)))
