"""Isolated presearch controls. Production search and the agent are unchanged.

A: current search; B: same search + bounded destination lower-bound cache;
C: B + boarding-event index and compact visited-stop sets. No completed route,
timetable, ETA, operating-status or feasible downstream itinerary is cached.
"""
from collections import OrderedDict, defaultdict
from copy import deepcopy
from dataclasses import dataclass
from datetime import timedelta
import hashlib
import inspect
import math
import time
from types import MappingProxyType

from sg_transit.city_routing import EventNetwork, EventLeg, EventRoute, operating, signature


BASELINE_SEARCH_SHA256 = '97770b6e9510faca0e3e37cad8905f3b103f4c984378b3843689e242b85a4404'


def verify_baseline():
    digest = hashlib.sha256(inspect.getsource(EventNetwork.search).replace('\r\n','\n').encode()).hexdigest()
    if digest != BASELINE_SEARCH_SHA256:
        raise RuntimeError('Production search changed; review experimental parity before benchmarking.')
    return digest


class MeasuredCurrent(EventNetwork):
    def __init__(self, stops, rows, **kwargs):
        # All benchmark arms own snapshots; callers cannot mutate cached source rows.
        super().__init__(deepcopy(stops), deepcopy(rows), **kwargs)
        self.lower_hits = self.lower_misses = 0
        self.lower_seconds = 0.0

    def lower_bounds(self, destination):
        started = time.perf_counter()
        result = super().lower_bounds(destination)
        self.lower_seconds += time.perf_counter()-started
        self.lower_misses += 1
        return result


class CachedBounds(MeasuredCurrent):
    def __init__(self, stops, rows, *, cache_size=16, **kwargs):
        if type(cache_size) is not int or cache_size < 1:
            raise ValueError('Positive destination cache size required')
        super().__init__(stops, rows, **kwargs)
        self.cache_size, self._bounds = cache_size, OrderedDict()

    def lower_bounds(self, destination):
        if destination in self._bounds:
            self.lower_hits += 1
            self._bounds.move_to_end(destination)
            return self._bounds[destination]
        result = MappingProxyType(super().lower_bounds(destination))
        self._bounds[destination] = result
        while len(self._bounds) > self.cache_size:
            self._bounds.popitem(last=False)
        return result


@dataclass(frozen=True)
class CompactLabel:
    elapsed: float
    legs: tuple
    used: frozenset
    visited: int


class IndexedFragments(CachedBounds):
    def __init__(self, stops, rows, **kwargs):
        verify_baseline()
        super().__init__(stops, rows, **kwargs)
        self.stop_bits = {s:1 << i for i,s in enumerate(sorted(self.stops))}
        self.events, self.board_positions = {}, defaultdict(list)
        for p in self.services.values():
            self.events[p.id] = tuple((i,s,self.stop_bits[s],bool(i and p.sequences[i] != p.sequences[i-1]+1))
                                      for i,s in enumerate(p.stops))
            for i,s in enumerate(p.stops[:-1]):
                # Keep even an event before a missing link: the scan resets at the
                # gap, matching the baseline's counters and boarding checks.
                self.board_positions[s].append((p.id,i))

    def search(self, origin, destination, departure, parameters, *, labels_per_stop=4):
        """Same ordered/budgeted traversal as the pinned baseline, compact state.

        The only skipped events precede every possible boarding in this round.
        Same beam ordering, floating-point operations and expansion accounting.
        """
        if origin not in self.stops or destination not in self.stops:
            raise ValueError('Unknown endpoint')
        if departure.tzinfo is None or type(labels_per_stop) is not int or not 1 <= labels_per_stop <= 16:
            raise ValueError('Aware departure and bounded label count required')
        stats = dict(method='bounded_boarding_round_labels', expansions=0,candidates=0,rounds=0,
                     complete=False, pruned_labels=0, operating_rejections=0,
                     labels_per_stop=labels_per_stop,reasons=[])
        if origin == destination:
            stats.update(complete=True,status='same_stop',candidates=1)
            return [EventRoute(origin,destination)],stats
        lower = self.lower_bounds(destination)
        if origin not in lower:
            stats.update(complete=True,status='unreachable_in_loaded_directed_topology')
            return [],stats
        front = {origin:[CompactLabel(0.0,(),frozenset(),self.stop_bits[origin])]}
        answers, exhausted = {}, False
        for round_no in range(1,parameters.max_transfers+2):
            next_front = defaultdict(list)
            patterns = sorted({p for stop in front for p in self.at_stop.get(stop,())})
            starts = {}
            for stop in front:
                for key,i in self.board_positions.get(stop,()):
                    starts[key] = min(starts.get(key,i),i)
            for key in patterns:
                p, onboard = self.services[key], []
                for i,stop,bit,gap in self.events[key][starts[key]:]:
                    if gap:
                        onboard = []
                    onboard = [(base,board,adjusted,visited|bit) for base,board,adjusted,visited in onboard
                               if not base.visited & bit or stop == p.stops[board]]
                    for base,board,adjusted,visited in onboard:
                        stats['expansions'] += 1
                        if stats['expansions'] > parameters.max_expansions:
                            exhausted = True
                            break
                        elapsed = adjusted+p.prefix_minutes[i]
                        if elapsed+lower.get(stop,math.inf) > parameters.max_trip_minutes:
                            continue
                        legs = base.legs+(EventLeg(p.id,board,i),)
                        label = CompactLabel(elapsed,legs,base.used|{p.number},base.visited|visited)
                        if stop == destination:
                            answers.setdefault(signature(legs),EventRoute(origin,destination,legs))
                            if len(answers) >= parameters.max_candidates:
                                exhausted = True
                                break
                        else:
                            pool = next_front[stop]
                            if any(x.legs == legs for x in pool):
                                continue
                            pool.append(label)
                            pool.sort(key=lambda x:(x.elapsed,signature(x.legs)))
                            if len(pool) > labels_per_stop:
                                pool.pop()
                                stats['pruned_labels'] += 1
                    if exhausted:
                        break
                    if i == len(p.stops)-1:
                        continue
                    for base in front.get(stop,()):
                        if p.number in base.used:
                            continue
                        buffer = parameters.transfer_walk_minutes if base.legs else 0
                        if base.legs and buffer+self.headway/2 > parameters.max_transfer_gap:
                            continue
                        board_elapsed = base.elapsed+buffer+self.headway/2
                        if operating(p.rows[i],departure+timedelta(minutes=board_elapsed)) == 'outside_historical_window':
                            stats['operating_rejections'] += 1
                            continue
                        adjusted = board_elapsed+self.delay_max/2-p.prefix_minutes[i]
                        onboard.append((base,i,adjusted,bit))
                    onboard.sort(key=lambda x:(x[2],signature(x[0].legs),x[1]))
                    if len(onboard) > labels_per_stop:
                        stats['pruned_labels'] += len(onboard)-labels_per_stop
                        del onboard[labels_per_stop:]
                if exhausted:
                    break
            stats['rounds'] = round_no
            front = next_front
            if exhausted or not front:
                break
        stats['candidates'] = len(answers)
        stats['status'] = 'budget_exceeded_with_candidates' if exhausted and answers else 'budget_exceeded' if exhausted else 'bounded_candidates' if answers else 'bounded_no_candidate'
        stats['reasons'] = ['label_beam_not_exhaustive'] + (['search_budget'] if exhausted else [])
        return sorted(answers.values(),key=lambda r:signature(r.legs)),stats


METHODS = {'current':MeasuredCurrent, 'cached_bounds':CachedBounds, 'indexed_fragments':IndexedFragments}
