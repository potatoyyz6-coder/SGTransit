"""Decision presentation preserves backend path evidence and route accounting."""
from copy import deepcopy
import json

import pytest

from agent.chat import Chat
from agent.decision_views import DecisionViews
from sg_transit.api import TransitTools
from test_chat import NOW, Script, final, tool


QUERY = dict(network='home',origins=[{'stop':'16189'}],destinations=[{'stop':'42171'}],
             departure_time='2026-11-02T10:00:00+08:00')


def journey(messages):
    result = next(json.loads(m['content']) for m in reversed(messages) if m['role']=='tool')
    return final(dict(kind='journey',plan_id=result['data']['plan_id']))


class CountingTools(TransitTools):
    def __init__(self):
        super().__init__()
        self.requests=[]

    def call(self,request):
        self.requests.append(deepcopy(request))
        return super().call(request)


def planned_chat(query=None):
    gateway=CountingTools()
    query=query or QUERY
    client=Script([tool('transit_plan',query),journey])
    chat=Chat(client=client,gateway=gateway,now=lambda:NOW)
    text='2026年11月2日十点从'+'或'.join(e['stop'] for e in query['origins'])+'到'+'或'.join(e['stop'] for e in query['destinations'])
    result=chat.ask(text)
    assert result['ok'],result
    return chat,client,gateway,result


@pytest.mark.parametrize('network',['home','city'])
def test_default_reads_shared_corridor_and_each_witness_is_prefix_compatible(network):
    chat,client,gateway,result=planned_chat(dict(QUERY,network=network))
    assert result['presentation']=='decisions'
    view=result['decision_views'][0]
    assert view['frontier']['name']=='Blk 109'
    assert view['prefixes'] and any(p['start']['name']=='Information Technology' for p in view['prefixes'])
    assert len(client.requests)==2 and result['tool_calls']<=chat.MAX_TOOLS
    assert len([r for r in gateway.requests if r['tool']=='transit_plan'])==1
    assert result['tool_calls']==len(result['trace'])==len(gateway.requests)
    for choice in view['choices']:
        assert choice['selection'][:-1]==view['selection']
        witness=choice.get('witness')
        if witness:
            args=dict(plan_id=result['plan_id'],origin=view['origin'],destination=view['destination'],selection=witness['selection'])
            child=gateway.call(dict(tool='transit_route_combinations',arguments=args))['data']
            assert witness['route_id'] in {r['id'] for r in child['routes']}
            assert witness['row']==next(r for r in child['routes'] if r['id']==witness['route_id'])
    assert view['limits'] and '统一总时间' in result['notice']
    assert '不代表现实中没有' in result['notice']


def test_click_distinguishes_transfer_to_service_and_staying_on_same_vehicle():
    chat,client,gateway,result=planned_chat()
    transfer=next(c for c in result['decision_views'][0]['choices'] if c['service_id']=='61-D2')
    assert transfer['action']=='transfer' and '新的等待' in transfer['action_text']
    count=len(client.requests)
    expanded=chat.act(transfer['expand']['token'])
    assert expanded['ok'] and expanded['model_requests']==0 and expanded['usage']['total_tokens']==0
    assert len(client.requests)==count and expanded['tool_calls']<=8
    continuation=next(c for c in expanded['decision_views'][0]['choices'] if c['service_id']=='61-D2')
    assert continuation['action']=='continue' and '无需下车' in continuation['action_text']
    assert '不新增等待' in continuation['action_text']
    witness=continuation['witness']
    detail=chat.act(witness['detail']['token'])
    assert detail['ok'] and detail['route']['id']==witness['route_id']
    for field in ('ride_minutes','wait_minutes','buffer_minutes','delay_minutes','transfers','estimated_total_minutes'):
        assert detail['route'][field]==witness['row'][field]
    assert chat.gateway.plan_count==1


def test_click_pagination_does_not_replan_and_keeps_original_rows_unchanged():
    chat,client,gateway,result=planned_chat()
    view=result['decision_views'][0]
    next_page=next(p for p in view['pages'] if p['label']=='下一页原始路线')
    before=deepcopy(result['routes'][0])
    page=chat.act(next_page['token'])
    assert page['ok'] and page['model_requests']==0
    new=page['decision_views'][0]
    assert new['selection']==view['selection']
    old_ids={r['route_id'] for f in view['route_families'] for r in f['rows']}
    new_ids={r['route_id'] for f in new['route_families'] for r in f['rows']}
    assert not old_ids.intersection(new_ids)
    assert any(p['label']=='上一页原始路线' for p in new['pages'])
    assert result['routes'][0]==before
    assert sum(r['tool']=='transit_plan' for r in gateway.requests)==1


def test_opaque_actions_cannot_synthesize_cross_branch_paths_or_survive_reset():
    chat,client,gateway,result=planned_chat()
    choices=result['decision_views'][0]['choices']
    token=choices[0]['expand']['token']
    calls=len(gateway.requests)
    assert not chat.act(token+'forged')['ok']
    assert not chat.act(dict(selection=[1,999]))['ok']
    assert len(gateway.requests)==calls
    # Model answers also cannot supply arbitrary edges or choices.
    with pytest.raises(ValueError):
        chat.render(dict(kind='journey',plan_id=result['plan_id'],edges=[['B','E']]),chat.records)
    chat.reset()
    assert not chat.act(token)['ok']


def test_direct_backend_rejects_a_branch_from_another_frontier():
    chat,_,gateway,result=planned_chat()
    view=result['decision_views'][0]
    child=next(c for c in view['choices'] if c['service_id']=='61-D2')
    expanded=chat.act(child['expand']['token'])
    descendant=expanded['decision_views'][0]['choices'][0]['branch']
    # Descendant is not a child of the original frontier.
    wrong=gateway.call(dict(tool='transit_route_combinations',arguments=dict(
        plan_id=result['plan_id'],origin='16189',destination='42171',selection=view['selection']+[descendant])))
    assert not wrong['ok']


def test_budget_degradation_is_visible_and_does_not_erase_valid_route(monkeypatch):
    monkeypatch.setattr(DecisionViews,'MAX_READS',1)
    _,_,_,result=planned_chat()
    assert result['routes'] and result['decision_views']
    assert any('预算' in line for line in result['decision_views'][0]['limits'])
    assert all('witness' not in c for c in result['decision_views'][0]['choices'])


def test_same_stop_and_multiple_endpoint_groups_are_separate():
    query=dict(QUERY,origins=[{'stop':'16189'}],destinations=[{'stop':'16189'}])
    chat,_,_,result=planned_chat(query)
    assert result['routes'][0]['transfers']==0 and not result['routes'][0]['legs']
    assert result['decision_views'][0]['terminal']
    query=dict(QUERY,origins=[{'stop':'16189'},{'stop':'16179'}])
    gateway=CountingTools()
    chat=Chat(client=Script([tool('transit_plan',query),journey]),gateway=gateway,now=lambda:NOW)
    result=chat.ask('今天十点，从16189或16179到42171，这两个上车站我都确认了')
    assert result['ok']
    view=result['decision_views'][0]
    assert view['other_pairs']
    other=chat.act(view['other_pairs'][0]['token'])
    assert other['ok']
    other_view=other['decision_views'][0]
    assert (other_view['origin'],other_view['destination'])!=(view['origin'],view['destination'])
    assert other_view['destination']=='42171'


def test_combination_failure_leaves_baseline_with_explicit_unexpanded_state():
    class Failing(CountingTools):
        def call(self,request):
            if request['tool']=='transit_route_combinations':
                self.requests.append(deepcopy(request))
                return dict(ok=False,error=dict(code='data_unavailable',message='synthetic'))
            return super().call(request)
    chat=Chat(client=Script([tool('transit_plan',QUERY),journey]),gateway=Failing(),now=lambda:NOW)
    result=chat.ask('今天十点从16189到42171')
    assert result['ok'] and result['routes'] and result['decision_views']==[]
    assert result['display_limits'] and '尚未展开' in result['text']


def test_all_original_route_rows_are_identical_before_and_after_presentation():
    gateway=CountingTools()
    raw=gateway.call(dict(tool='transit_plan',arguments=QUERY))
    pid=raw['data']['plan_id']
    args=dict(plan_id=pid,origin='16189',destination='42171')
    def all_rows():
        first=gateway.call(dict(tool='transit_route_combinations',arguments=args))['data']
        rows=list(first['routes'])
        width=len(rows)
        for page in range(1,(first['reference_count']+width-1)//width):
            rows.extend(gateway.call(dict(tool='transit_route_combinations',arguments=dict(args,route_page=page)))['data']['routes'])
        return {r['id']:r for r in rows}
    before=deepcopy(all_rows())
    chat=Chat(client=Script([final(dict(kind='journey',plan_id=pid))]),gateway=gateway,now=lambda:NOW)
    chat.records={'E1':dict(tool='transit_plan',arguments=QUERY,result=raw,protocol_id='seed')}
    result=chat.ask('2026年11月2日十点从16189到42171')
    assert result['ok'] and len(before)==raw['data']['eligible_count']
    assert before==all_rows()


def test_no_eligible_routes_remain_an_issue_without_combination_reads():
    query=dict(QUERY,departure_time='2026-11-02T03:00:00+08:00')
    gateway=CountingTools()
    chat=Chat(client=Script([tool('transit_plan',query),final(dict(kind='issue',call_id='E1'))]),gateway=gateway,now=lambda:NOW)
    result=chat.ask('2026年11月2日凌晨三点从16189到42171')
    assert result['ok'] and result['kind']=='issue'
    assert '不表示整个城市无路' in result['text']
    assert not any(r['tool']=='transit_route_combinations' for r in gateway.requests)
