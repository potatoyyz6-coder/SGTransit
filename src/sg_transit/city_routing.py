"""Bounded boarding-round label search over ordered stop events, not timetables.

Every round adds one boarding. Labels retain original event indices and service
history. Small per-stop and onboard beams make this a candidate generator, not
an exhaustive or globally optimal RAPTOR implementation.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
import heapq
import math

from .models import Stop
from .reference import window_status


@dataclass(frozen=True)
class EventPattern:
    id: str
    number: str
    direction: str
    stops: tuple
    rows: tuple
    prefix_minutes: tuple
    sequences: tuple


@dataclass(frozen=True)
class EventLeg:
    service_id: str
    board_index: int
    alight_index: int


@dataclass(frozen=True)
class EventRoute:
    origin: str
    destination: str
    legs: tuple = ()


@dataclass(frozen=True)
class Label:
    elapsed: float
    legs: tuple
    used: frozenset
    visited: frozenset


def signature(legs):
    return tuple((l.service_id, l.board_index, l.alight_index) for l in legs)


def operating(row, at):
    """Check this civil day and previous overnight service, using actual date type.

    No public-holiday calendar is available; weekday/Saturday/Sunday only.
    """
    minute = at.hour*60 + at.minute + at.second/60 + at.microsecond/60000000
    statuses = []
    for offset in (0, 1):
        day = (at-timedelta(days=offset)).weekday()
        kind = 'saturday' if day == 5 else 'sunday' if day == 6 else 'weekday'
        statuses.append(window_status(row, minute+offset*1440, kind))
    if 'within_historical_window' in statuses:
        return 'within_historical_window'
    return 'unknown' if 'unknown' in statuses else 'outside_historical_window'


class EventNetwork:
    def __init__(self, stop_rows, route_rows, *, speed_kmh=20, headway=15, delay_max=3):
        if any(not math.isfinite(x) or x <= 0 for x in (speed_kmh, headway)) or not math.isfinite(delay_max) or delay_max < 0:
            raise ValueError('Invalid timing assumptions')
        self.headway, self.delay_max = headway, delay_max
        self.stops = {r['BusStopCode']: Stop(r['BusStopCode'], r['Description'],
                      float(r['Longitude']), float(r['Latitude'])) for r in stop_rows}
        self.services, self.gaps = {}, []
        grouped = defaultdict(list)
        for row in route_rows:
            grouped[(row['ServiceNo'], row['Direction'])].append(row)
        for (number, direction), rows in sorted(grouped.items()):
            key = f'{number}-D{direction}'
            try:
                rows = sorted(rows, key=lambda r: int(r['StopSequence']))
                seq = [int(r['StopSequence']) for r in rows]
                dist = [float(r['Distance']) for r in rows]
                if len(rows) < 2 or seq[0] < 1 or any(b <= a for a,b in zip(seq,seq[1:])):
                    raise ValueError('invalid_sequence')
                if any(not math.isfinite(d) or d < 0 for d in dist) or any(b < a for a,b in zip(dist,dist[1:])):
                    raise ValueError('invalid_distance')
                codes = tuple(r['BusStopCode'] for r in rows)
                if any(s not in self.stops for s in codes):
                    raise ValueError('missing_stop')
                prefix = [0.0]
                for a,b in zip(dist,dist[1:]):
                    prefix.append(prefix[-1]+max(.5,(b-a)*60/speed_kmh))
                self.services[key] = EventPattern(key,number,direction,codes,tuple(rows),tuple(prefix),tuple(seq))
                for a,b in zip(seq,seq[1:]):
                    if b != a+1:
                        self.gaps.append(dict(service=key,reason='missing_sequence_connection_blocked',from_sequence=a,to_sequence=b))
            except (ValueError, KeyError):
                self.gaps.append(dict(service=key,reason='invalid_pattern_requires_source_review',event_count=len(rows)))
        self.at_stop, self.reverse = defaultdict(set), defaultdict(list)
        for p in self.services.values():
            for i, (a,b) in enumerate(zip(p.stops,p.stops[1:])):
                if p.sequences[i+1] != p.sequences[i]+1:
                    continue
                self.at_stop[a].add(p.id)
                self.reverse[b].append((a,p.prefix_minutes[i+1]-p.prefix_minutes[i]))
        self.covered = {s for p in self.services.values() for s in p.stops}

    def lower_bounds(self, destination):
        lower, heap = {destination:0.0}, [(0.0,destination)]
        while heap:
            cost, stop = heapq.heappop(heap)
            if cost != lower[stop]:
                continue
            for prev, ride in self.reverse.get(stop, ()):
                value = cost+ride
                if value < lower.get(prev,math.inf):
                    lower[prev] = value
                    heapq.heappush(heap,(value,prev))
        return lower

    def route_arcs(self, route):
        """Validate and expand using event indices, including repeated visits."""
        cursor, used, arcs, visited = route.origin, set(), [], set()
        if cursor not in self.stops or route.destination not in self.stops:
            raise ValueError('Unknown endpoint')
        for leg in route.legs:
            p = self.services[leg.service_id]
            a,b = leg.board_index,leg.alight_index
            if type(a) is not int or type(b) is not int or not 0 <= a < b < len(p.stops):
                raise ValueError('Invalid event direction')
            if p.stops[a] != cursor or p.number in used:
                raise ValueError('Disconnected route or reboarding a departed service')
            if any(p.sequences[i+1] != p.sequences[i]+1 for i in range(a,b)):
                raise ValueError('Missing source events cannot be bridged')
            if (visited-{cursor}).intersection(p.stops[a+1:b+1]):
                raise ValueError('Transfer detour revisits an earlier ride')
            visited.update(p.stops[a:b+1])
            used.add(p.number)
            # Sequence participates in branch identity: distinct visits cannot splice.
            arcs.extend((p.id,p.stops[i],p.stops[i+1],p.sequences[i]) for i in range(a,b))
            cursor = p.stops[b]
        if cursor != route.destination:
            raise ValueError('Wrong destination')
        return arcs

    def search(self, origin, destination, departure, parameters, *, labels_per_stop=4):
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
        front = {origin:[Label(0.0,(),frozenset(),frozenset({origin}))]}
        answers = {}
        exhausted = False
        for round_no in range(1,parameters.max_transfers+2):
            next_front = defaultdict(list)
            patterns = sorted({p for stop in front for p in self.at_stop.get(stop,())})
            for key in patterns:
                p = self.services[key]
                onboard = []
                for i,stop in enumerate(p.stops):
                    if i and p.sequences[i] != p.sequences[i-1]+1:
                        onboard = []  # preserve service identity, never fabricate a missing link
                    onboard = [(base,board,adjusted) for base,board,adjusted in onboard
                               if stop not in base.visited or stop == p.stops[board]]
                    # Arrivals from an earlier event; never board and alight at the same event.
                    for base, board, adjusted in onboard:
                        stats['expansions'] += 1
                        if stats['expansions'] > parameters.max_expansions:
                            exhausted = True
                            break
                        elapsed = adjusted+p.prefix_minutes[i]
                        if elapsed+lower.get(stop,math.inf) > parameters.max_trip_minutes:
                            continue
                        legs = base.legs+(EventLeg(p.id,board,i),)
                        label = Label(elapsed,legs,base.used|{p.number},base.visited|frozenset(p.stops[board:i+1]))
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
                        onboard.append((base,i,adjusted))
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
        # Always bounded: do not equate no candidate with citywide impossibility.
        return sorted(answers.values(),key=lambda r:signature(r.legs)),stats

    def reference(self, route, departure, parameters):
        self.route_arcs(route)
        cursor, legs, points, reasons = 0.0, [], [], []
        for leg in route.legs:
            p = self.services[leg.service_id]
            a,b = leg.board_index,leg.alight_index
            buffer = parameters.transfer_walk_minutes if legs else 0
            wait,delay = self.headway/2,self.delay_max/2
            ride = p.prefix_minutes[b]-p.prefix_minutes[a]
            board = departure+timedelta(minutes=cursor+buffer+wait)
            status = operating(p.rows[a],board)
            if status == 'outside_historical_window':
                reasons.append(status)
            cursor += buffer+wait+delay+ride
            visits = defaultdict(int)
            for i,code in enumerate(p.stops[:b+1]):
                visits[code] += 1
                if i >= a:
                    points.append(dict(index=len(points)+1,stop=code,name=self.stops[code].name,
                        service=p.id,sequence=p.sequences[i],visit_number=visits[code]))
            legs.append(dict(service_id=p.id,service_no=p.number,direction=p.direction,
                board_stop=p.stops[a],alight_stop=p.stops[b],board_name=self.stops[p.stops[a]].name,
                alight_name=self.stops[p.stops[b]].name,board_sequence=p.sequences[a],alight_sequence=p.sequences[b],
                ride_minutes=ride,wait_minutes=wait,transfer_minutes=buffer,mean_boarding_delay_minutes=delay,
                board_at=board.isoformat(),alight_at=(departure+timedelta(minutes=cursor)).isoformat(),
                operating_status=status,timing_source='modeled_wait'))
        if cursor > parameters.max_trip_minutes+1e-8:
            reasons.append('estimated_trip_limit_exceeded')
        if len(legs) > parameters.max_transfers+1:
            reasons.append('transfer_count_exceeded')
        return dict(origin=route.origin,destination=route.destination,
            origin_name=self.stops[route.origin].name,destination_name=self.stops[route.destination].name,
            legs=legs,points=points,services=[l['service_id'] for l in legs],
            estimated_total_minutes=cursor,ride_minutes=sum(l['ride_minutes'] for l in legs),
            wait_minutes=sum(l['wait_minutes'] for l in legs),buffer_minutes=sum(l['transfer_minutes'] for l in legs),
            delay_minutes=sum(l['mean_boarding_delay_minutes'] for l in legs),transfers=max(0,len(legs)-1),
            estimated_arrival_at=(departure+timedelta(minutes=cursor)).isoformat(),snapshot_boardings=0,
            modeled_boardings=len(legs),recommendable=not reasons,exclusion_reasons=sorted(set(reasons)),
            operating_status='unknown' if any(l['operating_status']=='unknown' for l in legs) else 'within_historical_windows_not_current_guarantee')
