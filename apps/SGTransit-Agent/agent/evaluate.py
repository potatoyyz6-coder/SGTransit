"""Opt-in real-model acceptance run; no LTA calls or journey actions."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import json
from pathlib import Path
import statistics
import threading

from agent.chat import Chat
from agent.deepseek import DeepSeek, ModelError
from agent.tools import TransitTools
from sg_transit.api import SGT

CASES = Path(__file__).with_name('eval_cases.json')
DECISION_CASES = Path(__file__).with_name('decision_eval_cases.json')


class FailedTools(TransitTools):
    def call(self, request):
        return dict(ok=False,error=dict(code='data_unavailable',message='Synthetic injected data failure; no private information.'))


def grade(case, turns):
    if len(turns)!=len(case['messages']) or not all(t.get('ok') for t in turns):
        return False, ['turn_failed']
    result, expect = turns[-1], case['expect']
    errors=[]
    for key in ('kind','field','reason','preference','presentation'):
        if key in expect and result.get(key)!=expect[key]:
            errors.append(key+'_mismatch')
    if 'error_code' in expect and result.get('error',{}).get('code')!=expect['error_code']:
        errors.append('error_code_mismatch')
    if expect.get('reuse_plan') and result.get('plan_id')!=turns[0].get('plan_id'):
        errors.append('plan_not_reused')
    if expect['kind']=='routes' and result.get('routes'):
        row=result['routes'][0]
        for key in ('origin','destination','transfers'):
            if key in expect and row[key]!=expect[key]:
                errors.append(key+'_mismatch')
        query=result['query']
        if 'departure' in expect and not query['departure_time'].startswith(expect['departure']):
            errors.append('departure_mismatch')
        if 'access' in expect and query['origins'][0]['access_minutes']!=expect['access']:
            errors.append('access_mismatch')
        if 'egress' in expect and query['destinations'][0]['egress_minutes']!=expect['egress']:
            errors.append('egress_mismatch')
    elif expect['kind']=='routes':
        errors.append('missing_routes')
    if expect.get('presentation')=='decisions':
        views=result.get('decision_views',[])
        if not views:
            errors.append('missing_decision_views')
        else:
            if 'decision_frontier' in expect and views[0]['frontier']['name']!=expect['decision_frontier']:
                errors.append('decision_frontier_mismatch')
            if 'terminal' in expect and views[0]['terminal']!=expect['terminal']:
                errors.append('terminal_mismatch')
            if sum(bool(c.get('witness')) for v in views for c in v['choices'])<expect.get('min_witnesses',0):
                errors.append('missing_branch_witnesses')
    if 'max_stop_cards' in expect:
        cards=result.get('candidates',[])
        if not 1<=len(cards)<=expect['max_stop_cards'] or any(not c.get('action_token') for c in cards):
            errors.append('invalid_stop_cards')
    return not errors, errors


def run(cases, output, *, workers=2, max_requests=140):
    lock=threading.Lock()
    budget={'requests':0}
    class BoundedClient(DeepSeek):
        def complete(self, messages, tools):
            with lock:
                if budget['requests'] >= max_requests:
                    raise ModelError('evaluation_budget','评估总请求预算已用完。')
                budget['requests']+=1
            return super().complete(messages,tools)
    def one(case):
        chat=Chat(client=BoundedClient(), gateway=FailedTools() if case.get('inject') else None,
                  now=lambda:datetime(2026,10,27,9,tzinfo=SGT))
        turns=[]
        for message in case['messages']:
            result=chat.ask(message)
            turns.append(result)
            if not result['ok']:
                break
        passed, reasons=grade(case, turns)
        return dict(id=case['id'],category=case['category'],passed=passed,reasons=reasons,turns=turns)
    results=[]
    output=Path(output)
    output.mkdir(parents=True,exist_ok=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        jobs={pool.submit(one,case):case for case in cases}
        for job in as_completed(jobs):
            result=job.result()
            results.append(result)
            print(json.dumps(dict(id=result['id'],passed=result['passed'],reasons=result['reasons']),ensure_ascii=False),flush=True)
            (output/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    results.sort(key=lambda r:next(i for i,c in enumerate(cases) if c['id']==r['id']))
    seconds=[t['seconds'] for r in results for t in r['turns'] if 'seconds' in t]
    tokens=sum(t.get('usage',{}).get('total_tokens',0) for r in results for t in r['turns'])
    summary=dict(passed=sum(r['passed'] for r in results),total=len(cases),model_requests=budget['requests'],
                 total_tokens=tokens,median_turn_seconds=statistics.median(seconds) if seconds else None,
                 max_turn_seconds=max(seconds) if seconds else None,
                 threshold_met=((len(cases)==20 and sum(r['passed'] for r in results)>=18)
                                or (len(cases)==5 and all(c['category']=='decision_views' for c in cases)
                                    and all(r['passed'] for r in results))),
                 human_usability_review='not_performed',model=DeepSeek().model,
                 frozen_now_sgt='2026-10-27T09:00:00+08:00',lta_calls=0,
                 scope='structured task checks plus deterministic evidence rendering; not a human usefulness verdict')
    (output/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    (output/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False),flush=True)
    return summary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true',help='Authorize paid model requests using public synthetic test queries')
    parser.add_argument('--case')
    parser.add_argument('--suite',choices=('baseline','decisions'),default='baseline',
                        help='Keep the historical 20-case baseline separate from new decision-view acceptance')
    parser.add_argument('--output',default='tmp/agent_eval')
    parser.add_argument('--workers',type=int,choices=(1,2),default=2)
    args=parser.parse_args()
    if not args.live:
        parser.error('Requires --live; automated tests use injected clients and never call a model.')
    cases=json.loads((DECISION_CASES if args.suite=='decisions' else CASES).read_text(encoding='utf-8'))
    if args.case:
        cases=[c for c in cases if c['id']==args.case]
        if not cases:
            parser.error('Unknown case')
    run(cases,args.output,workers=args.workers)


if __name__=='__main__':
    main()
