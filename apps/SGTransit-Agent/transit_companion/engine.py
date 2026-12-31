"""Single-session, explicit-action travel companion. No location or journey log."""
from __future__ import annotations

from collections import deque
from dataclasses import asdict
from datetime import timedelta
import secrets
import threading

from sg_transit.companion_api import (
    LocalPlanner, UserError, expanded, remaining_estimate, suffix_route, LIMITED,
    route_key, FrozenForecasts, snapshot_estimate,
)


class Companion:
    """Caller serializes actions/ticks with lock; background worker owns polling.

    Only manual boarding/alighting advances position. ETA predicts a service,
    never identifies the passenger's vehicle. Runtime state expires after 2h.
    """

    def __init__(self, planner=None, push=None):
        self.planner = planner or LocalPlanner()
        self.now, self.clock = self.planner.now, self.planner.clock
        self.push = push
        self.lock = threading.RLock()
        self.session = None
        self.events = deque(maxlen=30)
        self.sequence = 0
        self.last_poll = -float('inf')
        self.last_refresh = -float('inf')
        self.closed = threading.Event()

    def config(self):
        base = self.planner.config()
        return dict(cases=base['cases'], key_present=base['key_present'],
                    interval_seconds=60, max_minutes=120, max_requests=480,
                    push=self.push.config() if self.push else dict(configured=False, subscribed=False))

    def emit(self, kind, message, *, notify=True):
        self.sequence += 1
        event = dict(id=self.sequence, kind=kind, message=message, at=self.now().isoformat())
        self.events.append(event)
        if notify and self.push:
            self.push.notify(event)

    def active(self):
        s = self.session
        if not s:
            raise UserError('请先选择路线并开始行程。', 409)
        if self.clock() - s['started_tick'] >= 7200 or self.now() >= s['expires_at']:
            self.finish('expired')
            raise UserError('行程已超过两小时，已停止检查并清除会话。', 410)
        return s

    def plan(self, body):
        if self.session:
            raise UserError('请先结束当前行程，再规划新的行程。', 409)
        # A local label is a declared stop pair, not an address or geocoder.
        case = body.get('case', 'home')
        if case not in ('home', 'school'):
            raise UserError('请选择一个已有案例。')
        return self.planner.plan(dict(case=case, mode='model', buffer=3))

    def start(self, body):
        if self.session:
            raise UserError('已有行程正在进行，请先结束。', 409)
        state = self.planner.state(body.get('plan_id'))
        if state['mode'] != 'model' or state.get('query_type'):
            raise UserError('助手首版只支持两个当前时刻的模型案例。')
        self.planner.detail(body)  # original default eligibility and ID validation
        selected = body.get('route_id')
        live = body.get('live', False)
        if not isinstance(live, bool) or (live and body.get('consent') is not True):
            raise UserError('启动后台 ETA 查询需要明确勾选授权。')
        now = self.now()
        # Recheck before mutation: a plan may have been left open past service hours.
        network, windows, bindings, _, p, routes, _ = state['data']
        ids = [r['id'] for r in state['rows']]
        route = routes[ids.index(selected)]
        reference = snapshot_estimate(route, network, windows, p, FrozenForecasts([], now, bindings), limited=LIMITED)
        if not reference['recommendable'] or not route.legs:
            raise UserError('当前时刻不在默认参考范围，或无需乘车，请重新规划。')
        if live:
            try:
                self.planner.provider_factory()
            except Exception:
                raise UserError('后端未配置可用的 LTA_DATAMALL_API_KEY。', 503) from None
        self.events.clear()
        self.session = dict(id=secrets.token_urlsafe(12), data=state['data'],
            originals=dict(zip(ids, routes)), selected=selected, history=[], used=set(),
            phase='waiting', stop=route.origin, started_at=now, started_tick=self.clock(),
            expires_at=now+timedelta(hours=2), alighted_at=now, live=live, paused=False,
            requests=0, observations=[], options=[], selected_reference=None, suggestion=None,
            checked_at=None, warning=None, board_leg=None, estimated_alight_at=None,
            notified=set(), revision=0, last_suggestion_tick=-float('inf'))
        self.planner.plans.clear()  # no retained prior plan history
        self.emit('started', '行程已开始；位置仅由你的上车、下车确认更新。', notify=False)
        self.refresh()
        return self.status()

    def candidates(self, s):
        network, _, _, _, p, _, _ = s['data']
        history, seen = s['history'], set()
        result = []
        for identifier, route in s['originals'].items():
            arcs = expanded(route, network)
            if arcs[:len(history)] != history:
                continue
            tail = arcs[len(history):]
            if not tail or tail[0][0] in s['used']:
                continue
            suffix = (suffix_route(tail, s['stop'], route.destination, network, p.transfer_walk_minutes)
                      if history else route)
            key = route_key(suffix)
            # Keep selected ID even if a different original has the same tail.
            if key in seen and identifier != s['selected']:
                continue
            seen.add(key)
            result.append((identifier, suffix))
        return result

    def collect(self):
        """Do blocking provider I/O outside the state lock; cancel at each boundary."""
        with self.lock:
            if not self.session:
                return False
            s = self.active()
            if (not s['live'] or s['paused'] or s['phase'] != 'waiting' or
                    self.clock()-self.last_poll < 60):
                return False
            self.last_poll = self.clock()  # survives stop/restart; cannot evade quota
            revision = s['revision']
            candidates = self.candidates(s)
            chosen = next((r for rid, r in candidates if rid == s['selected']), None)
            stops = list(dict.fromkeys([s['stop']] + ([l.board_stop for l in chosen.legs] if chosen else [])))
        records, warning = [], None
        def still_current():
            if self.session is not s or s['revision'] != revision or s['paused'] or s['phase'] != 'waiting':
                return False
            self.active()  # includes monotonic and wall-clock expiry
            return True
        try:
            provider = self.planner.provider_factory()
            for stop in stops[:4]:
                with self.lock:
                    if not still_current():
                        return False
                    if self.clock()-self.last_poll >= 20:
                        warning = '本轮查询已达 20 秒预算；未覆盖站点使用模型参考。'
                        break
                    if s['requests'] >= 480:
                        warning = '本次行程已达 480 次请求上限；继续提供明确标注的模型参考。'
                        break
                    s['requests'] += 1
                    requested = self.now().isoformat()
                arrivals = [asdict(a) for a in provider.fetch(stop)]
                if self.clock()-self.last_poll >= 20:
                    warning = '本轮响应超过 20 秒预算，迟到响应未采纳；未覆盖站点使用模型参考。'
                    break
                # Vehicle coordinates are unused and never retained by this layer.
                for arrival in arrivals:
                    arrival.pop('latitude', None)
                    arrival.pop('longitude', None)
                records.append((str(s['requests']), dict(bus_stop_code=stop, status='ok',
                    requested_at=requested, received_at=self.now().isoformat(), arrivals=arrivals)))
        except UserError:
            return False
        except Exception:
            warning = 'ETA 查询失败；不会推断车辆已到或错过，下轮最早 60 秒后再试。'
        with self.lock:
            try:
                if not still_current():
                    return False
            except UserError:
                return False
            s['observations'] = records  # no old success reused after a failed round
            s['warning'] = warning
        return True

    def refresh(self):
        s = self.active()
        if s['paused']:
            return
        network, windows, bindings, _, p, _, _ = s['data']
        if s['phase'] == 'onboard':
            # Downstream service forecasts cannot identify the vehicle boarded.
            # Do not waste API calls or move the user's position from a timer.
            self.remind(s)
            return
        candidates = self.candidates(s)
        now = self.now()
        self.last_refresh = self.clock()
        f = FrozenForecasts(s['observations'], now, bindings)
        rows = []
        for identifier, route in candidates:
            if not s['history']:
                row = snapshot_estimate(route, network, windows, p, f, limited=LIMITED)
            else:
                row = remaining_estimate(route, s['data'], f, s['used'], None,
                                         s['started_at'], f.minute(s['alighted_at']))
            if (now-s['started_at']).total_seconds()/60 + row['estimated_total_minutes'] > 120:
                row['recommendable'] = False
            row['id'] = identifier
            if row['recommendable']:
                rows.append(row)
        rows.sort(key=lambda r: (r['estimated_total_minutes'], r['id']))
        s['options'] = rows
        s['selected_reference'] = next((r for r in rows if r['id'] == s['selected']), None)
        s['checked_at'] = now
        s['suggestion'] = None
        current = s['selected_reference']
        if not current:
            if 'unavailable' not in s['notified']:
                self.emit('reference_unavailable', '原路线当前已超出模型参考条件，请打开页面重新选择。这不证明公交停运。')
                s['notified'].add('unavailable')
            return
        s['notified'].discard('unavailable')
        if rows:
            best = rows[0]
            saving = current['estimated_total_minutes'] - best['estimated_total_minutes']
            # Do not push a "faster" claim based solely on assumed waits.
            first_etas = all(r['legs'][0]['timing_source'] == 'snapshot_eta' and
                             r['legs'][0]['monitored'] is True for r in (best, current))
            if best['id'] != current['id'] and saving >= 5 and first_etas:
                s['suggestion'] = dict(route_id=best['id'], estimated_saving_minutes=round(saving, 1),
                    basis='fresh_first_boarding_ETA_plus_modeled_downstream', requires_confirmation=True)
                key = ('alternative', s['revision'], best['id'])
                if key not in s['notified'] and self.clock()-s['last_suggestion_tick'] >= 300:
                    s['notified'].add(key)
                    s['last_suggestion_tick'] = self.clock()
                    self.emit('alternative', f'有一个备选方案模型估计少约 {saving:.0f} 分钟；请查看依据后自行选择。')
        first = current['legs'][0]
        key = ('boarding', s['revision'])
        if first['timing_source'] == 'snapshot_eta' and first['monitored'] is True:
            eta = first['board_minute'] - f.departure
            if 0 <= eta <= 3 and key not in s['notified']:
                s['notified'].add(key)
                self.emit('boarding', f"{first['service_id'].split('-D')[0]} 路预计约 {eta:.0f} 分钟后到上车站；不保证赶上。")

    def remind(self, s):
        remaining = (s['estimated_alight_at']-self.now()).total_seconds()/60
        key = ('alight', s['revision'])
        if remaining <= 3 and key not in s['notified']:
            s['notified'].add(key)
            # Late worker wakeups must never announce that the rider has arrived.
            text = ('模型预计下车时间已过，请自行核对站名。' if remaining < 0 else
                    f'按模型估计，距计划下车约 {remaining:.0f} 分钟；请自行核对站名。')
            self.emit('estimated_alight', text)

    def action(self, body):
        s = self.active()
        if body.get('session_id') != s['id']:
            raise UserError('行程已改变，请刷新页面。', 409)
        action = body.get('action')
        if action == 'stop':
            self.finish('stopped')
            return self.status()
        if action in ('pause', 'resume'):
            s['paused'] = action == 'pause'
            s['revision'] += 1  # also invalidates an in-flight collection
            if not s['paused']:
                self.refresh()
            return self.status()
        if s['paused']:
            raise UserError('请先恢复提醒。', 409)
        if action == 'choose':
            if s['phase'] != 'waiting':
                raise UserError('乘车中不能自动换路线；请在实际下车后确认。', 409)
            self.refresh()
            rid = body.get('route_id')
            if not any(r['id'] == rid for r in s['options']):
                raise UserError('该备选已不可用，请刷新。', 409)
            s['selected'] = rid
            s['revision'] += 1
            s['suggestion'] = None
            self.refresh()
        elif action == 'board':
            if s['phase'] != 'waiting':
                raise UserError('已经处于乘车状态。', 409)
            self.refresh()
            row = s['selected_reference']
            if not row:
                raise UserError('当前参考已失效，请重新选择。', 409)
            s['board_leg'] = row['legs'][0]
            s['phase'] = 'onboard'
            s['revision'] += 1
            s['suggestion'] = None
            s['estimated_alight_at'] = self.now()+timedelta(minutes=s['board_leg']['ride_minutes'])
            s['used'].add(s['board_leg']['service_id'])
            self.emit('boarded', '已按你的确认记录上车；下车倒计时采用模型车程，不识别实际车辆。', notify=False)
            self.remind(s)
        elif action == 'alight':
            if s['phase'] != 'onboard':
                raise UserError('请先确认上车。', 409)
            leg = s['board_leg']
            # Explicit button names the planned stop; never infer an intermediate stop.
            if body.get('stop') != leg['alight_stop']:
                raise UserError('请确认实际位于计划下车站。')
            net = s['data'][0]
            service = net.services[leg['service_id']]
            a, b = service.stops.index(leg['board_stop']), service.stops.index(leg['alight_stop'])
            s['history'].extend((service.id, x, y) for x, y in zip(service.stops[a:b], service.stops[a+1:b+1]))
            s['stop'], s['alighted_at'], s['phase'] = leg['alight_stop'], self.now(), 'waiting'
            s['board_leg'], s['estimated_alight_at'] = None, None
            s['revision'] += 1
            if s['stop'] == s['originals'][s['selected']].destination:
                self.finish('completed')
            else:
                self.refresh()
        else:
            raise UserError('未知操作。')
        return self.status()

    def finish(self, reason):
        self.session = None
        self.events.clear()  # no durable passenger/session history
        self.planner.plans.clear()
        self.emit(reason, {'completed': '已按你的确认结束行程。', 'expired': '两小时会话已过期，后台检查停止。',
                           'stopped': '行程已结束，后台检查停止，行程状态已清除。'}[reason], notify=False)

    def status(self):
        if self.session:
            try:
                self.active()
            except UserError:
                pass
        s = self.session
        base = dict(session=None, events=list(self.events), server_at=self.now().isoformat(),
                    push=self.push.config() if self.push else dict(configured=False, subscribed=False))
        if not s:
            return base
        net = s['data'][0]
        public = lambda row: self.planner.public_row(row, net) if row else None
        leg = s['board_leg']
        base['session'] = dict(id=s['id'], phase=s['phase'], paused=s['paused'], live=s['live'],
            stop=s['stop'], stop_name=net.stops[s['stop']].name, selected=s['selected'],
            expires_at=s['expires_at'].isoformat(), requests=s['requests'], warning=s['warning'],
            checked_at=s['checked_at'].isoformat() if s['checked_at'] else None,
            selected_reference=public(s['selected_reference']),
            options=[public(r) for r in s['options'][:8]], option_count=len(s['options']),
            suggestion=s['suggestion'],
            board_leg=({**leg, 'alight_name': net.stops[leg['alight_stop']].name} if leg else None),
            estimated_alight_at=s['estimated_alight_at'].isoformat() if s['estimated_alight_at'] else None,
            reminder_basis='manual_boarding_plus_modeled_ride_not_vehicle_tracking')
        return base

    def tick(self):
        try:
            collected = self.collect()
        except UserError:
            collected = False
        with self.lock:
            if self.session:
                try:
                    if collected or self.session['phase'] == 'onboard' or self.clock()-self.last_refresh >= 60:
                        self.refresh()
                except UserError:
                    pass

    def run(self):
        while not self.closed.wait(5):
            try:
                self.tick()
            except Exception:
                # Never log provider errors or terminate silently with active monitoring.
                with self.lock:
                    if self.session:
                        self.session['paused'] = True
                        self.session['warning'] = '后台检查出现异常，已暂停；请手动恢复或结束行程。'

    def close(self):
        self.closed.set()
        with self.lock:
            self.session = None
            self.events.clear()
            self.planner.plans.clear()
            if self.push:
                self.push.unsubscribe()
