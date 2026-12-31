"""Bounded tool-calling conversation with evidence-rendered answers."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime
import json
import re
import secrets
from pathlib import Path
import time

from agent.catalog import CATALOG
from agent.deepseek import DeepSeek, ModelError
from agent.tools import TransitTools, reject_constant
from sg_transit.api import SGT, UserError
from agent.decision_views import DecisionViews, ViewLimit, NOTICE, decision_text, itinerary, timing, route_chain

HERE = Path(__file__).parent
QUESTIONS = {'origin':'你准备从哪个公交站出发？可以给站名或五位站号。',
             'destination':'你要到哪个公交站？可以给站名或五位站号。',
             'departure_time':'你准备哪天、几点出发？按新加坡时间即可。',
             'stop_choice':'站点还有歧义，请确认你要使用的五位公交站号。',
             'nearby_confirmation':'附近站只有直线距离参考。你确认愿意从哪些候选站上车或下车？'}
UNSUPPORTED = {'live_eta':'当前对话只做离线规划，不能查询当前公交到站时间。',
               'probability':'当前没有经过校准的赶车概率，不能给出可靠百分比。',
               'tracking':'当前没有 GPS 定位或实际乘坐车辆识别。',
               'action':'当前对话没有启动行程、采集或通知权限；不会替你开启后台监控。',
               'address':'这一版只接收公交站名/站号，不解析家庭地址。',
               'preference':'当前支持模型时间最短、少换乘、少等车；还不能验证这个偏好。',
               'other':'当前助手只处理声明路网内的公交数据和离线路线解释。'}


def route_text(row):
    text = [f"{row['id']} · {row['origin_name']}（{row['origin']}）→ {row['destination_name']}（{row['destination']}）",
            f"站到站模型约 {row['estimated_total_minutes']:.1f} 分钟；换乘 {row['transfers']} 次。",
            f"乘车 {row['ride_minutes']:.1f} + 等待 {row['wait_minutes']:.1f} + 缓冲 {row['buffer_minutes']:.1f} + 上车延误 {row['delay_minutes']:.1f} 分钟。"]
    for leg in row['legs']:
        number = leg.get('service_no') or leg['service_id'].rsplit('-D',1)[0]
        text.append(f"乘 {number} 路：{leg['board_name']}（{leg['board_stop']}）→ {leg['alight_name']}（{leg['alight_stop']}）。")
    if not row['legs']:
        text.append('起终点相同，无需乘车。')
    if row.get('reference_total_minutes') is None:
        text.append('接驳时间未确认，以上不包含未知的步行接驳。')
    else:
        text.append(f"按手动输入接驳时间合计约 {row['reference_total_minutes']:.1f} 分钟。")
    if row.get('operating_status') == 'unknown':
        text.append('历史运营窗口未知；这里只确认拓扑与模型参考。')
    return '\n'.join(text)


def normalized(text):
    return ''.join(c for c in text.casefold() if c.isalnum())


def mentions_stop(name, text):
    """Do not ground the base stop name in an explicitly opposite/before/after name."""
    words, wanted = normalized(text), normalized(name)
    if not wanted:
        return False
    return any(not words[:match.start()].endswith(('opp','opposite','bef','before','aft','after','对面'))
               for match in re.finditer(re.escape(wanted), words))


def stop_selection(text, pending):
    """Resolve only explicit replies to the candidates actually shown by the host."""
    if not pending:
        return None
    reply = text.strip().casefold().rstrip('。.!！?？,，').strip()
    candidates = pending['candidates']
    if len(candidates) == 1 and reply in {'是', '是的', '对', '对的', '没错', '确认',
                                         '就是这个', 'yes', 'y', 'correct'}:
        return candidates[0]
    for candidate in candidates:
        if reply == candidate['id'] or normalized(reply) == normalized(candidate['name']):
            # Identical names on different sides of the road still need an ID/index.
            matches = [s for s in candidates if reply == s['id'] or normalized(reply) == normalized(s['name'])]
            return candidate if len(matches) == 1 else None
    match = re.fullmatch(r'(?:选|选择)?\s*(?:第\s*)?([1-5一二三四五])\s*(?:个|个站|号)?', reply)
    if match:
        index = '一二三四五'.find(match[1]) + 1 if match[1] in '一二三四五' else int(match[1])
        if index <= len(candidates):
            return candidates[index-1]
    return None


class Chat:
    MAX_REQUESTS = 8
    MAX_TOOLS = 18

    def __init__(self, client=None, gateway=None, *, now=lambda: datetime.now(SGT), clock=time.monotonic):
        self.client = client or DeepSeek()
        self.gateway = gateway or TransitTools()
        self.now, self.clock = now, clock
        self.history, self.records = [], {}
        self.pending_stop = None
        self.confirmed_stops = set()
        self.actions = {}
        self.turns = 0
        self.created = self.clock()

    def reset(self):
        self.history.clear()
        self.records.clear()
        self.pending_stop = None
        self.confirmed_stops.clear()
        self.actions.clear()
        self.gateway = TransitTools()
        self.turns = 0
        self.created = self.clock()

    def system(self):
        files = ['AGENTS.md', 'SYSTEM_PROMPT.md', 'HOST_PROMPT.md',
                 'skills/transit-read-data/SKILL.md', 'skills/transit-plan-trip/SKILL.md']
        return '\n\n'.join((HERE/f).read_text(encoding='utf-8') for f in files) + '\n宿主现在SGT：'+self.now().astimezone(SGT).isoformat()

    def endpoint_guard(self, args, messages, records, confirmed=None, pending=None):
        """A rewritten/partial lookup is evidence for a suggestion, not consent."""
        if not isinstance(args, dict):
            return None  # normal schema validator handles it
        text=' '.join(m['content'] for m in messages if m['role']=='user')
        codes=set(re.findall(r'(?<!\d)\d{5}(?!\d)',text))
        latest=next((m['content'] for m in reversed(messages) if m['role']=='user'),'')
        latest_codes=set(re.findall(r'(?<!\d)\d{5}(?!\d)',latest))
        confirmed = self.confirmed_stops if confirmed is None else confirmed
        for side,field in [('origins','origin'),('destinations','destination')]:
            for endpoint in args.get(side,[]) if isinstance(args.get(side),list) else []:
                code=endpoint.get('stop') if isinstance(endpoint,dict) else None
                if pending and pending['network']==args.get('network') and pending['field'] in (field,'stop_choice') and code not in latest_codes:
                    refs=[ref for ref,r in records.items() if r['tool']=='transit_find_stops' and r['result'].get('ok')]
                    return dict(ok=False,error=dict(code='needs_stop_confirmation',field=field,evidence_ids=refs[-3:],
                        message='The displayed stop choices still need an explicit user selection.'))
                try:
                    name=self.gateway.stop_name(args.get('network'), code) if isinstance(code,str) else None
                except Exception:
                    return None  # registered tool validation reports invalid network/data
                if code in codes or (args.get('network'), code) in confirmed or (name and any(
                        mentions_stop(name, m['content']) for m in messages if m['role']=='user')):
                    continue
                references = [ref for ref, record in records.items()
                              if record['tool']=='transit_find_stops' and record['result'].get('ok')
                              and record['arguments'].get('network')==args.get('network')
                              and any(s['id']==code for s in record['result']['data']['stops'])]
                if references:
                    return dict(ok=False,error=dict(code='needs_stop_confirmation',
                        message='Show stop_candidates for this '+field+' and wait for the user before planning.',
                        field=field, evidence_ids=references[-3:]))
                return dict(ok=False,error=dict(code='needs_'+field,
                    message='Endpoint not grounded in user input; ask for '+field+'. Never use case defaults.'))
        return None

    def stop_candidates(self, answer, records, nearby=None):
        field, references = answer['field'], answer['call_ids']
        if field not in ('origin', 'destination', 'stop_choice') or not isinstance(references, list) or not 1 <= len(references) <= 3:
            raise ValueError('Invalid stop suggestion')
        if any(not isinstance(ref, str) for ref in references) or len(set(references)) != len(references):
            raise ValueError('Invalid stop evidence')
        candidates, networks, evidence, omitted = {}, set(), [], False
        for ref in references:
            record = records[ref]
            result = record['result']
            if record['tool'] != 'transit_find_stops' or not result.get('ok'):
                raise ValueError('Stop suggestions require successful stop lookup evidence')
            networks.add(record['arguments']['network'])
            evidence.append(result['evidence'])
            omitted = omitted or bool(result['data'].get('omitted'))
            for stop in result['data']['stops']:
                candidates.setdefault(stop['id'], {k: stop[k] for k in ('id', 'name', 'covered')})
        if len(networks) != 1 or not candidates:
            raise ValueError('No compatible stop suggestions')
        named = list(candidates.values())
        if nearby and nearby.get('ok'):
            evidence.append(nearby['evidence'])
            near_stops = nearby['data']['stops']
            for stop in near_stops:
                if stop['id'] in candidates:
                    candidates[stop['id']]['distance_m'] = stop['distance_m']
            # Preserve backend name order, reserve space for backend-provided nearby options.
            for stop in near_stops:
                if stop['id'] not in candidates:
                    candidates[stop['id']] = {**{k:stop[k] for k in ('id','name','covered')},
                                              'distance_m':stop['distance_m'], 'match':'nearby'}
            nearby_only = [s for s in candidates.values() if s.get('match')=='nearby']
            shown = named[:2] + nearby_only[:max(0,3-min(2,len(named)))]
            shown += [s for s in named[2:] if s not in shown][:max(0,3-len(shown))]
        else:
            shown = named[:3]
        label = {'origin':'起点站', 'destination':'终点站', 'stop_choice':'公交站'}[field]
        lines = [f'选择你要使用的{label}：']
        lines.extend(f"{index}. {stop['name']}（{stop['id']}）" for index, stop in enumerate(shown, 1))
        text = '\n'.join(lines) + '\n最多展示 3 个候选。如果都不合适，请直接在聊天框补充站名或关键词。'
        if nearby and nearby.get('ok'):
            text += '\n附近距离以第一个名称候选站为中心，按直线计算，不是已核实的步行路线。'
        elif nearby is not None:
            text += '\n附近站暂未展开；名称候选仍可选择。'
        if any(not stop['covered'] for stop in shown):
            text += '\n其中当前路网未覆盖的站：' + '、'.join(s['id'] for s in shown if not s['covered']) + '。'
        return dict(kind='stop_candidates', text=text, field=field, network=next(iter(networks)),
                    intro=f'选择你要使用的{label}。',hint=text[text.index('最多展示'):],
                    candidates=shown, evidence=evidence)

    def register_action(self, action):
        token = secrets.token_urlsafe(24)
        self.actions[token] = deepcopy(action)
        while len(self.actions) > 256:
            del self.actions[next(iter(self.actions))]
        return token

    @staticmethod
    def planned(pid, records):
        return next((r['result']['data'] for r in reversed(list(records.values())) if r['tool']=='transit_plan'
                     and r['result'].get('ok') and r['result']['data']['plan_id']==pid), None)

    def reader(self, records, trace, meter, start, max_tools=18):
        def read(name, args):
            cached = next((r['result'] for r in records.values() if r['tool']==name and r['arguments']==args
                           and r['result'].get('ok')), None)
            if cached is not None:
                return cached
            if meter['calls'] >= max_tools or self.clock()-start > 180:
                raise ViewLimit('已达工具或耗时预算，部分内容尚未展开。')
            tick = self.clock()
            result = self.gateway.call(dict(tool=name,arguments=args))
            meter['calls'] += 1
            ref = f'E{len(records)+1}'
            record = dict(tool=name,arguments=deepcopy(args),result=result,protocol_id='host_'+secrets.token_hex(8))
            records[ref] = record
            trace.append({**record,'call_id':record['protocol_id'],'evidence_id':ref,
                          'milliseconds':round((self.clock()-tick)*1000,2)})
            return result
        return read

    def present(self, rendered, records, read, arguments=None, follow=True, widths=None):
        pid = rendered['plan_id']
        self.gateway.ensure_plan(pid)
        plan = self.planned(pid,records)
        if arguments is None:
            row = rendered['routes'][0]
            arguments = dict(plan_id=pid,origin=row['origin'],destination=row['destination'])
        try:
            view = DecisionViews(read,self.register_action).build(arguments,follow=follow,widths=widths)
        except ViewLimit as exc:
            rendered['text'] += '\n'+str(exc)+'\n'+NOTICE
            rendered['decision_views'] = []
            rendered['display_limits'] = [str(exc)]
            return rendered
        intro = '按决策地点查看共同路段与备选分支。'
        if plan:
            intro += '参考出发时间：'+plan['query']['departure_time']+'。'
            rendered['departure_time']=plan['query']['departure_time']
        rendered.update(intro=intro,notice=NOTICE,decision_views=[view],
                        presentation='decisions',text=intro+'\n\n'+decision_text(view)+'\n\n'+NOTICE)
        if rendered.get('routes'):
            row=rendered['routes'][0]
            rendered['reference'] = dict(route_id=row['id'],itinerary=itinerary(row),timing=timing(row),
                chain=route_chain(row),total_minutes=row['estimated_total_minutes'],transfers=row['transfers'],
                detail=DecisionViews(read,self.register_action).detail_link(pid,row))
            rendered['text'] += '\n\n排名首条时间参考 '+row['id']+'：'+timing(row)
        return rendered

    def act(self, token, *, consent=False):
        if not isinstance(token,str) or token not in self.actions or self.clock()-self.created > 10800:
            return dict(ok=False,error=dict(code='action_expired',message='这个选项已失效，请重新查询或选择最新选项。'))
        action = self.actions[token]
        if action['kind']=='stop':
            if not self.pending_stop or action['choice_id']!=self.pending_stop.get('choice_id'):
                return dict(ok=False,error=dict(code='action_expired',message='站点选项已更新，请选择最新候选。'))
            if consent is not True:
                return dict(ok=False,error=dict(code='consent_required',message='请选择同意向 DeepSeek 发送输入后继续。'))
            return self.ask(action['stop'])
        start=self.clock()
        records,trace,meter=dict(self.records),[],dict(calls=0)
        read=self.reader(records,trace,meter,start,max_tools=8)
        try:
            self.gateway.ensure_plan(action['arguments']['plan_id'])
            if action['kind']=='detail':
                result=read('transit_route_detail',action['arguments'])
                if not result.get('ok'):
                    return dict(ok=False,error=result['error'],model_requests=0,tool_calls=meter['calls'],
                                usage={'total_tokens':0},seconds=round(self.clock()-start,2),trace=trace)
                row=result['data']
                rendered=dict(kind='detail',text=route_text(row),route=row,plan_id=action['arguments']['plan_id'])
            else:
                rendered=self.present(dict(kind='alternatives',plan_id=action['arguments']['plan_id'],text=''),
                    records,read,arguments=action['arguments'],follow=action.get('follow',True),widths=action.get('widths'))
            self.records=records
            return dict(ok=True,**rendered,model_requests=0,tool_calls=meter['calls'],usage={'total_tokens':0},
                        seconds=round(self.clock()-start,2),trace=trace)
        except (UserError,ViewLimit):
            return dict(ok=False,error=dict(code='view_unavailable',message='该计划或展示暂不可用，请重新查询。'),
                        model_requests=0,tool_calls=meter['calls'],usage={'total_tokens':0},
                        seconds=round(self.clock()-start,2),trace=trace)

    def render(self, answer, records):
        if not isinstance(answer, dict):
            raise ValueError('Expected JSON object')
        kind = answer.get('kind')
        expected = {'routes':{'kind','plan_id','route_ids'}, 'clarify':{'kind','field'},
                    'journey':{'kind','plan_id'},
                    'stop_candidates':{'kind','field','call_ids'},
                    'unsupported':{'kind','reason'}, 'alternatives':{'kind','call_id'},
                    'data':{'kind','call_id'}, 'issue':{'kind','call_id'}}
        if kind not in expected or set(answer) != expected[kind]:
            raise ValueError('Invalid answer fields')
        if kind == 'stop_candidates':
            return self.stop_candidates(answer, records)
        if kind == 'clarify':
            return dict(kind=kind, text=QUESTIONS[answer['field']], field=answer['field'])
        if kind == 'unsupported':
            return dict(kind=kind, text=UNSUPPORTED[answer['reason']], reason=answer['reason'])
        if kind in ('routes','journey'):
            pid = answer['plan_id']
            planned = self.planned(pid,records)
            if not planned or not planned['routes']:
                raise ValueError('Unknown plan')
            ids = answer['route_ids'] if kind=='routes' else [planned['routes'][0]['id']]
            if not isinstance(ids, list) or not 1 <= len(ids) <= 3 or any(not isinstance(x, str) for x in ids) or len(set(ids)) != len(ids):
                raise ValueError('Invalid routes')
            planned = next((r['result']['data'] for r in reversed(list(records.values())) if r['tool']=='transit_plan'
                            and r['result'].get('ok') and r['result']['data']['plan_id']==pid), None)
            if not planned:
                raise ValueError('Unknown plan')
            visible = {row['id'] for row in planned['routes']}
            detailed = set()
            for record in records.values():
                result, args = record['result'], record['arguments']
                if not result.get('ok') or args.get('plan_id') != pid:
                    continue
                if record['tool']=='transit_route_detail':
                    visible.add(result['data']['id'])
                    detailed.add(result['data']['id'])
                elif record['tool']=='transit_route_combinations':
                    visible.update(r['id'] for r in result['data']['routes'])
            if not set(ids) <= visible or ids[0] not in detailed:
                raise ValueError('Unobserved route or missing first detail')
            rows = [self.gateway.route_detail(pid, rid) for rid in ids]
            preference = planned['preference']
            label = {'fastest':'模型时间优先','few_transfers':'少换乘优先','less_wait':'少等待优先'}[preference]
            # A model cannot contradict the requested deterministic ranking.
            if ids[0] != planned['routes'][0]['id']:
                raise ValueError('Recommendation conflicts with requested ranking')
            text = f"{label}。参考出发时间：{planned['query']['departure_time']}。\n\n"
            text += '\n\n'.join(route_text(r) for r in rows)
            text += '\n\n这是历史拓扑和假设车程下的参考，不是实时 ETA，也不保证实际到达。'
            if not planned['search']['complete']:
                text += '搜索有范围和预算限制，未证明已找到全部走法。'
            return dict(kind='routes', text=text, plan_id=pid, routes=rows, preference=preference,
                        query=planned['query'], search=planned['search'])
        record = records[answer['call_id']]
        tool, result = record['tool'], record['result']
        if kind == 'issue':
            if not result.get('ok'):
                error = result['error']
                return dict(kind=kind, text='工具未完成：'+error['code']+'。'+error['message'], error=error)
            data = result['data']
            if tool=='transit_find_stops' and data['stops'] and all(not s['covered'] for s in data['stops']):
                return dict(kind=kind, text='该站在历史目录中，但不在本次声明路网覆盖内；这不表示整个城市没有路线。',
                            error=dict(code='outside_network',message='Outside the requested declared network.'), data=data)
            if tool != 'transit_plan' or data['eligible_count']:
                raise ValueError('No supported issue')
            return dict(kind=kind, text='本次没有默认参考候选；可能受覆盖、运营窗口或搜索预算限制，不表示整个城市无路可走。',
                        query=data['query'], search=data['search'], exclusions=data['exclusions'])
        if not result.get('ok'):
            raise ValueError('Failed evidence')
        data = result['data']
        if kind == 'alternatives':
            if tool != 'transit_route_combinations':
                raise ValueError('Wrong evidence type')
            self.gateway.ensure_plan(record['arguments']['plan_id'])
            lines = [f"当前前缀兼容 {data['compatible_count']} 条原始候选。组合本身没有统一总时间。"]
            for node in data['nodes']:
                service = node.get('service', '')
                action = {'continue':'继续乘坐，不新增等待或换乘','transfer':'下车换乘，需要新的等待和缓冲',
                          'board':'首次上车','path_dependent':'是否需要换乘取决于已走路径'}.get(node.get('action'), '候选分支')
                if node.get('start') and node.get('end'):
                    lines.append(f"{service}：{node['start']['name']} → {node['end']['name']}；{action}。")
                if node.get('entry_states'):
                    states = node['entry_states']
                    lines.append(f"对应候选中继续乘坐 {states.get('continue_count',0)} 条、换乘 {states.get('transfer_count',0)} 条。")
            lines.extend(route_text(r) for r in data['routes'][:3])
            lines.append('所有显示选项均来自原始候选；未显示的内容可分页查看，不能跨分支拼接。时间为模型参考。')
            return dict(kind=kind, text='\n\n'.join(lines), view=data, plan_id=record['arguments']['plan_id'])
        if tool not in ('transit_find_stops','transit_nearby_stops','transit_service_pattern','transit_data_info'):
            raise ValueError('Wrong data tool')
        if 'stops' in data:
            lines = [f"{s['id']} · {s['name']} · {'当前路网覆盖' if s['covered'] else '目录中存在，但当前路网未覆盖'}" for s in data['stops']]
            text = '\n'.join(lines) or '本地历史目录未找到匹配站点。可以补充更完整的名称、附近地标关键词或五位站号；这不表示现实中没有该站。'
            if tool == 'transit_nearby_stops':
                text += '\n距离是直线距离，不是已核实的步行路线；需要确认实际端点。'
        elif 'events' in data:
            text = '\n'.join(f"{e['service_no']}-D{e['direction']} · 序号{e['sequence']} · 站{e['stop']} · 第{e['visit_number']}次经过" for e in data['events'])
            text += f"\n历史站序共 {data['total']} 个事件；下一页 offset={data['next_offset']}。不是实时班次。"
        else:
            text = '当前使用本地历史 CSV，支持 city 全岛站点搜索及 home、school、service97 参考网络；覆盖以历史数据为准，不查询实时公交，不解析建筑地址。'
        return dict(kind=kind, text=text, data=data, evidence=result['evidence'])

    def ask(self, text):
        if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1500:
            return dict(ok=False, error={'code':'invalid_input','message':'请输入 1–1500 字的公交查询。'})
        if re.search(r'\bsk-[A-Za-z0-9_-]{16,}', text):
            return dict(ok=False,error={'code':'sensitive_input','message':'请不要在聊天中输入 API 密钥；密钥应只在本机环境变量配置。'})
        if self.clock()-self.created > 10800:
            self.reset()
        if self.turns >= 12:
            return dict(ok=False, error={'code':'turn_limit','message':'已达 12 轮对话上限，请清空对话重新开始。'})
        confirmed = set(self.confirmed_stops)
        pending = self.pending_stop
        selected = stop_selection(text, pending)
        context = ''
        if selected:
            confirmed.add((pending['network'], selected['id']))
            context = '\n宿主核对到用户选择了已展示候选：' + json.dumps(
                dict(field=pending['field'], network=pending['network'], stop=selected['id'], name=selected['name']), ensure_ascii=False)
            context += '。保留已知的另一端、出发时间和偏好，只追问仍缺失的信息。'
            pending = None
        elif pending:
            if text.strip().casefold().rstrip('。.!！,，') in {'不是', '不是这个', '都不是', '不对', 'no', 'none', 'none of these'}:
                pending = None
                context = '\n用户否定了上一组站点候选，宿主已清除待确认选择。请补充查询线索，不能自动选择其中一个。'
            else:
                context = '\n宿主尚未收到明确候选选择；不能把“是的”用于多候选自动选第一站。待确认：' + json.dumps(pending, ensure_ascii=False)
        messages = [{'role':'system','content':self.system()+context}, *deepcopy(self.history), {'role':'user','content':text.strip()}]
        records = dict(self.records)
        functions = [{'type':'function','function':{k: tool[k] for k in ('name','description','parameters')}} for tool in CATALOG]
        trace, usage, calls, corrections = [], {}, 0, 0
        start = self.clock()
        try:
            for request_no in range(self.MAX_REQUESTS):
                if self.clock()-start > 180:
                    raise ModelError('time_budget','本轮已超过 180 秒调度预算，停止继续请求。')
                message, counts = self.client.complete(messages, functions)
                for key, value in counts.items():
                    usage[key] = usage.get(key, 0)+value
                tool_calls = message.get('tool_calls')
                if tool_calls:
                    if not isinstance(tool_calls, list) or calls+len(tool_calls) > self.MAX_TOOLS:
                        raise ModelError('tool_budget','本轮工具调用预算已用完。')
                    ids = [t.get('id') for t in tool_calls if isinstance(t, dict)]
                    prior_ids={r.get('protocol_id') for r in records.values()}
                    if len(ids)!=len(tool_calls) or any(not isinstance(x,str) or not 1<=len(x)<=100 or x in prior_ids for x in ids) or len(set(ids))!=len(ids):
                        raise ModelError('invalid_tool_calls','模型返回了无效的工具调用标识。')
                    messages.append({'role':'assistant','content':None,'tool_calls':tool_calls})
                    for tc in tool_calls:
                        calls += 1
                        function = tc.get('function', {})
                        if not isinstance(function, dict):
                            raise ModelError('invalid_tool_calls','工具调用格式无效。')
                        name, args = function.get('name'), {}
                        tick = self.clock()
                        try:
                            raw = function.get('arguments')
                            if not isinstance(raw,str) or len(raw.encode()) > 16384:
                                raise ValueError()
                            args = json.loads(raw, parse_constant=reject_constant)
                            # Avoid repeating identical immutable queries in one user turn.
                            cached = next((r['result'] for r in trace if r['tool']==name and r['arguments']==args), None)
                            guard = self.endpoint_guard(args,messages,records,confirmed,pending) if name=='transit_plan' else None
                            result = guard or (cached if cached is not None else self.gateway.call({'tool':name,'arguments':args}))
                        except (ValueError, TypeError, RecursionError):
                            result = dict(ok=False,error=dict(code='invalid_arguments',message='Expected valid bounded JSON arguments.'))
                        reference = f'E{len(records)+1}'
                        record = dict(tool=name, arguments=args, result=result, protocol_id=tc['id'])
                        records[reference] = record
                        trace.append({**record,'call_id':tc['id'],'evidence_id':reference,'milliseconds':round((self.clock()-tick)*1000,2)})
                        messages.append({'role':'tool','tool_call_id':tc['id'],'content':json.dumps({**result,'evidence_id':reference}, ensure_ascii=False, allow_nan=False)})
                    continue
                try:
                    meter=dict(calls=calls)
                    answer = json.loads(message.get('content') or '', parse_constant=reject_constant)
                    read=self.reader(records,trace,meter,start,self.MAX_TOOLS)
                    if isinstance(answer,dict) and set(answer)=={'kind','plan_id'} and answer['kind']=='journey':
                        plan=self.planned(answer['plan_id'],records)
                        if plan and plan['routes']:
                            detail=read('transit_route_detail',dict(plan_id=answer['plan_id'],route_id=plan['routes'][0]['id']))
                            calls=meter['calls']
                            if not detail.get('ok'):
                                raise ModelError(detail['error']['code'],'原始路线详情未能读取，请稍后重试；未展示未经核实的路线。')
                    rendered = self.render(answer, records)
                    if rendered['kind']=='stop_candidates':
                        try:
                            nearby=read('transit_nearby_stops',dict(network=rendered['network'],
                                center=rendered['candidates'][0]['id'],radius_m=400))
                        except ViewLimit:
                            nearby=dict(ok=False)
                        rendered=self.stop_candidates(answer,records,nearby)
                    elif rendered['kind']=='routes':
                        rendered=self.present(rendered,records,read)
                    elif rendered['kind']=='alternatives':
                        rendered=self.present(rendered,records,read,arguments=records[answer['call_id']]['arguments'])
                    calls=meter['calls']
                except ViewLimit as exc:
                    calls=meter['calls']
                    raise ModelError('tool_budget',str(exc)) from None
                except UserError:
                    calls=meter['calls']
                    raise ModelError('plan_expired','计划已失效，请重新描述起终点和出发时间。') from None
                except (ValueError, TypeError, KeyError, RecursionError):
                    calls=meter['calls']
                    if corrections:
                        raise ModelError('ungrounded_answer','模型答案未通过证据检查，未显示未经支持的路线。') from None
                    corrections += 1
                    messages.append({'role':'assistant','content':'{"kind":"invalid_answer"}'})
                    messages.append({'role':'system','content':'答案未通过格式/证据校验。默认路线用 journey 且只传已有 plan_id，宿主会读详情和组合。旧 routes 的ID必须来自工具，首选须为排序第一条且已有详情。只可修正一次。'})
                    continue
                messages.append({'role':'assistant','content':json.dumps(answer, ensure_ascii=False)})
                self.history, self.records = messages[1:], records
                self.confirmed_stops = confirmed
                if rendered['kind']=='stop_candidates':
                    choice_id=secrets.token_urlsafe(16)
                    for stop in rendered['candidates']:
                        stop['action_token']=self.register_action(dict(kind='stop',choice_id=choice_id,stop=stop['id']))
                    self.pending_stop = dict(choice_id=choice_id,**{key: rendered[key] for key in ('field','network','candidates')})
                else:
                    self.pending_stop=pending
                self.turns += 1
                return dict(ok=True, **rendered, usage=usage, model_requests=request_no+1,
                            tool_calls=calls, seconds=round(self.clock()-start,2), trace=trace)
            raise ModelError('request_budget','本轮模型请求预算已用完，没有宣称任务成功。')
        except ModelError as exc:
            return dict(ok=False,error=dict(code=exc.code,message=str(exc)), usage=usage,
                        seconds=round(self.clock()-start,2), tool_calls=calls, trace=trace)


def main():
    import sys
    sys.stdin.reconfigure(encoding='utf-8')
    sys.stdout.reconfigure(encoding='utf-8')
    chat = Chat()
    print('SGTransit 只读助手；输入 /reset 清空，/quit 退出。消息与公交工具结果会发送给 DeepSeek。')
    while True:
        try:
            text = input('你：').strip()
        except (EOFError, KeyboardInterrupt):
            break
        if text == '/quit':
            break
        if text == '/reset':
            chat.reset()
            print('已清空对话。')
            continue
        result = chat.ask(text)
        print(result.get('text') or result['error']['message'])
        if result.get('usage'):
            print('调用统计：', result['usage'], '耗时秒：', result['seconds'])


if __name__ == '__main__':
    main()
