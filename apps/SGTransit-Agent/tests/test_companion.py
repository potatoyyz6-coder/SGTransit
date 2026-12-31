from datetime import datetime, timedelta
from dataclasses import asdict
import socket
import threading

import pytest

from transit_companion.engine import Companion
from sg_transit.companion_api import (
    LocalPlanner, UserError, BusArrival, Stop, TransitService, TransitNetwork,
    Leg, Route, RoutingParameters, FrozenForecasts, SGT, snapshot_estimate,
)


class Clock:
    def __init__(self):
        self.value = datetime(2026, 10, 26, 10, tzinfo=SGT)
        self.seconds = 0

    def now(self):
        return self.value

    def mono(self):
        return self.seconds

    def advance(self, seconds):
        self.seconds += seconds
        self.value += timedelta(seconds=seconds)


class Provider:
    def __init__(self, clock):
        self.clock, self.calls, self.fail = clock, [], False

    def fetch(self, stop):
        self.calls.append(stop)
        if self.fail:
            raise RuntimeError('SECRET-should-never-leak')
        services = {'X': ('O', 'B', 1), 'Y': ('A', 'D', 12),
                    'Z': ('A', 'D', 2), 'W': ('B', 'D', 3), 'Q': ('O', 'D', 20)}
        return [BusArrival(s, a, b, (self.clock.now()+timedelta(minutes=eta)).isoformat(),
                           True, 1.2, 103.8, '1', '', '', 'NextBus')
                for s, (a, b, eta) in services.items()]


class Planner(LocalPlanner):
    def __init__(self, clock, provider):
        super().__init__(now=clock.now, clock=clock.mono, provider_factory=lambda: provider)
        net = TransitNetwork([Stop(s, s) for s in ('O', 'A', 'B', 'D')], [
            TransitService('X', ('O', 'A', 'B'), (6, 4), 15, 3),
            TransitService('Y', ('A', 'D'), (6,), 15, 3),
            TransitService('Z', ('A', 'D'), (7,), 15, 3),
            TransitService('W', ('B', 'D'), (8,), 15, 3),
            TransitService('Q', ('O', 'D'), (30,), 15, 3)])
        windows = {s.id: {stop: {k: v for day in ('WD', 'SAT', 'SUN')
                    for k, v in ((f'{day}_FirstBus', '0000'), (f'{day}_LastBus', '2359'))}
                    for stop in s.stops} for s in net.services.values()}
        bindings = {s.id: {stop: dict(service_no=s.id, origin_code=s.stops[0],
                    destination_code=s.stops[-1], visit_number='1') for stop in s.stops}
                    for s in net.services.values()}
        routes = [Route('O', 'D', [Leg('X', 'O', 'A', 6, 7.5), Leg(s, 'A', 'D', t, 7.5, 3)])
                  for s, t in [('Y', 6), ('Z', 7)]]
        routes += [Route('O', 'D', [Leg('X', 'O', 'B', 10, 7.5), Leg('W', 'B', 'D', 8, 7.5, 3)]),
                   Route('O', 'D', [Leg('Q', 'O', 'D', 30, 7.5)])]
        self.data = net, windows, bindings, {}, RoutingParameters(), routes, {}

    def config(self):
        return dict(cases=[], key_present=True)

    def plan(self, body):
        net, windows, bindings, _, p, routes, _ = self.data
        f = FrozenForecasts([], self.now(), bindings)
        rows = [{**snapshot_estimate(r, net, windows, p, f), 'id': f'R{i}'} for i, r in enumerate(routes)]
        self.plans['P'] = dict(mode='model', data=self.data, rows=rows, created=self.clock())
        return dict(plan_id='P', families=[dict(row=self.public_row(r, net)) for r in rows])


@pytest.fixture
def setup(monkeypatch):
    # Unit tests never touch the network, including notification delivery.
    def blocked(*args, **kwargs):
        raise AssertionError('network forbidden')
    monkeypatch.setattr(socket, 'create_connection', blocked)
    clock = Clock()
    provider = Provider(clock)
    engine = Companion(Planner(clock, provider))
    return engine, clock, provider


def start(engine, route='R0', live=False):
    engine.plan({'case': 'home'})
    engine.start(dict(plan_id='P', route_id=route, live=live, consent=live))
    engine.tick()
    return engine.status()


def act(engine, action, **kwargs):
    return engine.action(dict(action=action, session_id=engine.session['id'], **kwargs))


def test_offline_board_alight_manual_and_no_auto_progress(setup):
    e, c, p = setup
    start(e)
    assert e.status()['session']['phase'] == 'waiting'
    act(e, 'board')
    target = e.session['estimated_alight_at']
    assert target == c.now()+timedelta(minutes=6)  # no extra waiting/delay after boarding
    c.advance(180)
    e.tick()
    assert len([x for x in e.events if x['kind']=='estimated_alight']) == 1
    c.advance(600)
    e.tick()
    assert e.session['phase'] == 'onboard' and e.session['stop'] == 'O'
    assert len([x for x in e.events if x['kind']=='estimated_alight']) == 1
    act(e, 'alight', stop='A')
    assert e.session['phase'] == 'waiting' and e.session['stop'] == 'A'
    assert all(r['services'][0] != 'X' for r in e.session['options'])  # cannot reboard service left
    act(e, 'board')
    act(e, 'alight', stop='D')
    assert e.status()['session'] is None and e.events[-1]['kind'] == 'completed'
    assert not p.calls


def test_no_duplicate_actions_wrong_session_and_wrong_stop(setup):
    e, _, _ = setup
    start(e)
    with pytest.raises(UserError):
        e.action(dict(session_id='stale', action='board'))
    with pytest.raises(UserError):
        act(e, 'alight', stop='A')
    act(e, 'board')
    with pytest.raises(UserError):
        act(e, 'board')
    with pytest.raises(UserError):
        act(e, 'alight', stop='B')
    with pytest.raises(UserError):
        act(e, 'choose', route_id='R3')


def test_live_explicit_consent_cooldown_budget_and_directions(setup):
    e, c, p = setup
    e.plan({'case':'home'})
    with pytest.raises(UserError):
        e.start(dict(plan_id='P', route_id='R0', live=True))
    assert not p.calls
    e.start(dict(plan_id='P', route_id='R0', live=True, consent=True))
    e.tick()
    assert p.calls == ['O', 'A']
    assert e.session['selected_reference']['legs'][0]['timing_source'] == 'snapshot_eta'
    assert all('latitude' not in a for _, rec in e.session['observations'] for a in rec['arrivals'])
    e.refresh()
    assert len(p.calls) == 2
    c.advance(60)
    e.tick()
    assert len(p.calls) == 4
    e.session['requests'] = 480
    c.advance(60)
    e.tick()
    assert len(p.calls) == 4 and '480' in e.session['warning']
    assert e.session['selected_reference']['legs'][0]['timing_source'] == 'modeled_wait'


def test_failure_fallback_does_not_leak_or_retain_last_success(setup):
    e, c, p = setup
    start(e, live=True)
    p.fail = True
    c.advance(60)
    e.tick()
    assert e.session['observations'] == []
    assert 'SECRET' not in str(e.status())
    assert e.session['selected_reference']['legs'][0]['timing_source'] == 'modeled_wait'
    assert e.session['suggestion'] is None


def test_new_faster_suggestion_needs_eta_and_user_choice(setup):
    e, c, p = setup
    start(e, 'R3', live=False)
    assert e.session['suggestion'] is None
    act(e, 'stop')
    start(e, 'R3', live=True)
    assert e.session['suggestion']['estimated_saving_minutes'] >= 5
    best = e.session['suggestion']['route_id']
    assert e.session['selected'] == 'R3'  # never automatically switch passenger route
    count = len([x for x in e.events if x['kind'] == 'alternative'])
    c.advance(60)
    e.tick()
    assert len([x for x in e.events if x['kind'] == 'alternative']) == count
    act(e, 'choose', route_id=best)
    assert e.session['selected'] == best


def test_pause_resume_stop_and_cross_session_rate_limit(setup):
    e, c, p = setup
    start(e, live=True)
    n = len(p.calls)
    act(e, 'pause')
    c.advance(61)
    e.tick()
    assert len(p.calls) == n
    with pytest.raises(UserError):
        act(e, 'board')
    act(e, 'resume')
    e.tick()
    assert len(p.calls) > n
    n = len(p.calls)
    act(e, 'stop')
    start(e, live=True)
    assert len(p.calls) == n
    e.close()
    assert not e.session and not e.events and not e.planner.plans


def test_expiration_no_requests_or_late_notification(setup):
    e, c, p = setup
    start(e, live=True)
    n = len(p.calls)
    c.advance(7200)
    e.tick()
    assert not e.session and len(p.calls) == n and e.events[-1]['kind'] == 'expired'


def test_after_alighting_all_alternatives_share_travelled_prefix(setup):
    e, _, _ = setup
    start(e)
    act(e, 'board')
    act(e, 'alight', stop='A')
    assert {r['id'] for r in e.session['options']} == {'R0', 'R1'}
    with pytest.raises(UserError):
        act(e, 'choose', route_id='R3')


def test_no_vehicle_eta_used_as_onboard_countdown(setup):
    e, c, p = setup
    start(e, live=True)
    act(e, 'board')
    n, target = len(p.calls), e.session['estimated_alight_at']
    c.advance(61)
    e.tick()
    assert len(p.calls) == n and e.session['estimated_alight_at'] == target
    assert e.status()['session']['reminder_basis'].endswith('not_vehicle_tracking')


def test_real_cases_reuse_existing_search_without_network(monkeypatch):
    c = Clock()
    def blocked():
        raise AssertionError('No API in offline workflow')
    e = Companion(LocalPlanner(now=c.now, clock=c.mono, provider_factory=blocked))
    for case in ('school', 'home'):
        p = e.plan({'case':case})
        row = p['families'][0]['row']
        state = e.start(dict(plan_id=p['plan_id'], route_id=row['id']))
        assert state['session']['selected_reference']['id'] == row['id']
        act(e, 'stop')


def test_freshness_and_wrong_pattern_never_become_live(setup):
    e, c, p = setup
    start(e, live=True)
    for _, rec in e.session['observations']:
        for a in rec['arrivals']:
            a['destination_code'] = 'WRONG'
    e.refresh()
    assert e.session['selected_reference']['snapshot_boardings'] == 0
    assert not e.session['suggestion']


def test_sleep_past_target_reports_uncertainty_not_arrival(setup):
    e, c, _ = setup
    start(e)
    act(e, 'board')
    c.advance(600)
    e.tick()
    assert '已过' in e.events[-1]['message'] and e.session['phase'] == 'onboard'


def test_stop_cancels_inflight_round_without_waiting_for_provider(setup):
    e, _, p = setup
    start(e)
    e.session['live'] = True
    entered, release = threading.Event(), threading.Event()
    def fetch(stop):
        p.calls.append(stop)
        entered.set()
        assert release.wait(3)
        return []
    p.fetch = fetch
    worker = threading.Thread(target=e.tick)
    worker.start()
    try:
        assert entered.wait(2)
        with e.lock:
            act(e, 'stop')
        assert e.session is None
    finally:
        release.set()
        worker.join(3)
    assert not worker.is_alive() and len(p.calls) == 1
    assert [x['kind'] for x in e.events] == ['stopped']


def test_collection_rechecks_expiry_before_second_request(setup):
    e, c, p = setup
    start(e)
    e.session['live'] = True
    c.advance(7199)
    def fetch(stop):
        p.calls.append(stop)
        c.advance(2)
        return []
    p.fetch = fetch
    e.tick()
    assert len(p.calls) == 1 and e.session is None


def test_round_budget_stops_additional_requests(setup):
    e, c, p = setup
    start(e)
    e.session['live'] = True
    def fetch(stop):
        p.calls.append(stop)
        c.advance(21)
        return []
    p.fetch = fetch
    e.tick()
    assert len(p.calls) == 1 and '20' in e.session['warning']
    assert e.session['observations'] == []


def test_last_response_over_budget_is_not_applied(setup):
    e, c, p = setup
    start(e, 'R3')
    e.session['live'] = True
    def fetch(stop):
        p.calls.append(stop)
        c.advance(21)
        return []
    p.fetch = fetch
    e.tick()
    assert len(p.calls) == 1 and e.session['observations'] == []
    assert '20' in e.session['warning']
