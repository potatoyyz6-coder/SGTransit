"""Recover boarding choices along the physical corridors found by the city beam."""
from collections import defaultdict
from itertools import chain, islice

from .city_routing import EventLeg, EventRoute, signature


def _final_legs(network, destination):
    """Index every contiguous ride to the destination, including terminal visits."""
    tails = defaultdict(list)
    for pattern in network.services.values():
        for end, stop in enumerate(pattern.stops):
            if stop == destination:
                for start in range(end - 1, -1, -1):
                    if pattern.sequences[start] + 1 != pattern.sequences[start + 1]:
                        break
                    tails[pattern.stops[start]].append(EventLeg(pattern.id, start, end))
                    if pattern.stops[start] == destination:
                        break
    return tails


def _station_choices(network, routes, tails, parameters, *, from_origin=False):
    """Try feeder + direct bus at the origin or after a witnessed prefix."""
    if from_origin:
        prefixes = [()]
    else:
        witnessed = {r.legs[:i] for r in routes for i in range(1, len(r.legs))}
        prefixes = sorted(witnessed, key=lambda legs: (len(legs), signature(legs)))
    destination = routes[0].destination
    for prefix in prefixes:
        stop = routes[0].origin
        if prefix:
            last = prefix[-1]
            stop = network.services[last.service_id].stops[last.alight_index]
        used = {network.services[leg.service_id].number for leg in prefix}
        for final in tails.get(stop, ()):
            if network.services[final.service_id].number not in used:
                yield prefix + (final,)
        if len(prefix) + 1 > parameters.max_transfers:
            continue
        for service in sorted(network.at_stop[stop]):
            pattern = network.services[service]
            if pattern.number in used:
                continue
            for board, code in enumerate(pattern.stops):
                if code != stop:
                    continue
                # Check nearby transfer opportunities on every first service
                # before longer, prefix-based work consumes the shared budget.
                limit = min(len(pattern.stops), board + 4) if from_origin else len(pattern.stops)
                for end in range(board + 1, limit):
                    if pattern.sequences[end] != pattern.sequences[end - 1] + 1:
                        break
                    yield None  # inspect one downstream event against the expansion budget
                    onward = pattern.stops[end]
                    if onward == destination:
                        break
                    feeder = EventLeg(service, board, end)
                    for final in tails.get(onward, ()):
                        final_number = network.services[final.service_id].number
                        if final_number != pattern.number and final_number not in used:
                            yield prefix + (feeder, final)


def _select(network, additions, capacity):
    """Represent each service sequence; break near-time ties at richer interchanges."""
    downstream = defaultdict(set)
    feeders = defaultdict(set)

    def corridor(route):
        leg = route.legs[-2]
        stops = network.services[leg.service_id].stops
        return route.legs[:-2], stops[leg.board_index], stops[leg.alight_index]

    for _, route in additions:
        downstream[route.legs[:-1]].add(route.legs[-1].service_id)
        if len(route.legs) >= 2:
            feeders[corridor(route)].add(route.legs[-2].service_id)
    def priority(item):
        minutes, route = item
        connecting = len(feeders[corridor(route)]) if len(route.legs) >= 2 else 0
        return (round(minutes), -len(downstream[route.legs[:-1]]), -connecting,
                round(minutes, 6), signature(route.legs))

    ordered = sorted(additions, key=priority)
    families = {}
    for _, route in ordered:
        family = tuple(leg.service_id for leg in route.legs)
        families.setdefault(family, route)
    selected = list(families.values())[:capacity]
    if len(selected) < capacity:
        taken = set(selected)
        variants = (route for _, route in ordered if route not in taken)
        selected.extend(islice(variants, capacity - len(selected)))
    return selected


def _extensions(network, route, tails):
    # Flatten the original ride events once. Each position identifies the
    # remaining suffix unambiguously even when a pattern visits a stop twice.
    events = [(index, event) for index, leg in enumerate(route.legs)
              for event in range(leg.board_index + 1, leg.alight_index + 1)]
    offset = 0
    for index, leg in enumerate(route.legs[:-1]):
        offset += leg.alight_index - leg.board_index
        pattern = network.services[leg.service_id]
        for step, (suffix_index, event) in enumerate(events[offset:], 1):
            end = leg.alight_index + step
            suffix_leg = route.legs[suffix_index]
            stop = network.services[suffix_leg.service_id].stops[event]
            if (end >= len(pattern.stops) or pattern.stops[end] != stop
                    or pattern.sequences[end] != pattern.sequences[end - 1] + 1):
                break
            prefix = route.legs[:index] + (EventLeg(pattern.id, leg.board_index, end),)
            suffix = route.legs[suffix_index + 1:]
            if event < suffix_leg.alight_index:
                suffix = (EventLeg(suffix_leg.service_id, event, suffix_leg.alight_index),) + suffix
            yield prefix + suffix
            if stop != route.destination:
                for final in tails.get(stop, ()):
                    yield prefix + (final,)


def add_continuations(network, routes, departure, parameters, stats):
    """Keep seeds and spend only remaining pair/query budget on complete witnesses."""
    capacity = parameters.max_candidates - len(routes)
    budget = max(0, parameters.max_expansions - stats['expansions'])
    seen = {route.legs for route in routes}
    additions = []
    attempts = 0
    limited = False
    has_work = (bool(routes and routes[0].legs) and parameters.max_transfers >= 1
                and parameters.transfer_walk_minutes + network.headway / 2 <= parameters.max_transfer_gap)
    if capacity and budget and has_work:
        origin, destination = routes[0].origin, routes[0].destination
        tails = _final_legs(network, destination)
        extensions = (legs for seed in routes for legs in _extensions(network, seed, tails))
        choices = _station_choices(network, routes, tails, parameters)
        nearby = _station_choices(network, routes, tails, parameters, from_origin=True)
        for legs in chain(nearby, extensions, choices):
            if attempts >= budget:
                limited = True
                break
            attempts += 1
            if legs is None or legs in seen:
                continue
            seen.add(legs)
            route = EventRoute(origin, destination, legs)
            try:
                reference = network.reference(route, departure, parameters)
            except ValueError:
                continue  # reboarding, transfer detour, or invalid event sequence
            if reference['recommendable']:
                additions.append((reference['estimated_total_minutes'], route))
    selected = _select(network, additions, capacity)
    skipped_or_truncated = limited or (has_work and not budget)
    omitted = max(0, len(additions) - len(selected))
    reasons = list(stats['reasons'])
    if skipped_or_truncated:
        reasons.append('continuation_expansion_budget')
    if omitted or (has_work and not capacity):
        reasons.append('continuation_candidate_limit')
    counts = dict(stats, candidates=len(routes) + len(selected), reasons=reasons,
                  expansions=stats['expansions'] + attempts,
                  beam_candidates=len(routes), continuation_candidates=len(selected),
                  continuation_attempts=attempts,
                  continuation_budget_limited=skipped_or_truncated or 'continuation_candidate_limit' in reasons,
                  continuation_omitted_by_capacity=omitted)
    return [*routes, *selected], counts
