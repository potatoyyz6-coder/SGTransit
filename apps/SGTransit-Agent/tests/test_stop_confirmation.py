"""Host checks for suggested stop names; no paid model requests."""
from copy import deepcopy

import pytest

from agent.chat import Chat, stop_selection
from sg_transit.api import TransitTools
from test_chat import NOW, Script, final, plan_result, routes, tool


def lookup(text='Ctrl Lib', identifier='lookup'):
    return tool('transit_find_stops', {'network':'city', 'text':text}, identifier)


def suggest(*references, field='origin'):
    return final({'kind':'stop_candidates', 'field':field, 'call_ids':list(references)})


def test_full_name_rewrite_requires_confirmation_then_plans_with_original_time():
    query = dict(network='city', origins=[{'stop':'16181'}], destinations=[{'stop':'16159'}],
                 departure_time='2026-11-02T10:00:00+08:00', preference='few_transfers')

    def detail(messages):
        plan = plan_result(messages)
        return tool('transit_route_detail', {'plan_id':plan['plan_id'], 'route_id':plan['routes'][0]['id']}, 'detail')

    client = Script([lookup('Central Library', 'original'), lookup(),
                     tool('transit_plan', query, 'premature'), suggest('E2'),
                     tool('transit_plan', query, 'confirmed'), detail, routes])
    chat = Chat(client=client, now=lambda:NOW)
    first = chat.ask('2026年11月2日十点从 Central Library 到16159，少换乘')
    assert first['ok'] and first['kind']=='stop_candidates'
    assert 'Ctrl Lib（16181）' in first['text'] and len(first['candidates'])<=3
    assert '你指的是' not in first['text']
    assert first['trace'][0]['result']['data']['total']==0
    assert first['trace'][2]['result']['error']['code']=='needs_stop_confirmation'
    assert chat.gateway.plan_count==0 and not chat.confirmed_stops
    second = chat.act(first['candidates'][0]['action_token'],consent=True)
    assert second['ok'] and second['kind']=='routes'
    assert second['query']['departure_time']==query['departure_time']
    assert second['routes'][0]['origin']=='16181' and second['routes'][0]['destination']=='16159'
    assert second['preference']=='few_transfers'
    assert ('city','16181') in chat.confirmed_stops and chat.pending_stop is None
    assert '宿主核对到用户选择了已展示候选' in client.requests[-1][0]['content']


def test_multiple_candidates_yes_does_not_pick_first_but_index_does():
    query = dict(network='city', origins=[{'stop':'42189'}], destinations=[{'stop':'16159'}])
    chat = Chat(client=Script([lookup('Hillford'), suggest('E1'),
                              tool('transit_plan', query, 'blocked'), suggest('E1'),
                              final({'kind':'clarify', 'field':'departure_time'})]), now=lambda:NOW)
    first = chat.ask('从 Hillford 到16159')
    assert {'42189','42181'} <= {s['id'] for s in first['candidates']}
    selected = first['candidates'][1]['id']
    unselected = first['candidates'][0]['id']
    assert 'Opp The Hillford' in first['text']
    second = chat.ask('是的')
    assert second['trace'][0]['result']['error']['code']=='needs_stop_confirmation'
    assert not chat.confirmed_stops and chat.gateway.plan_count==0
    assert chat.ask('第二个')['field']=='departure_time'
    assert ('city',selected) in chat.confirmed_stops
    assert ('city',unselected) not in chat.confirmed_stops


def test_rejected_suggestion_cannot_be_confirmed_by_later_yes():
    chat = Chat(client=Script([lookup(), suggest('E1'),
                              final({'kind':'clarify','field':'origin'}),
                              final({'kind':'clarify','field':'origin'})]), now=lambda:NOW)
    chat.ask('从 Central Library 出发')
    assert chat.pending_stop
    chat.ask('不是')
    assert chat.pending_stop is None
    chat.ask('是的')
    assert not chat.confirmed_stops and chat.gateway.plan_count==0


def test_partial_unique_lookup_does_not_authorize_endpoint_and_checks_destination():
    chat = Chat(client=Script([]), now=lambda:NOW)
    result = chat.gateway.call({'tool':'transit_find_stops','arguments':{'network':'city','text':'Ctrl Lib'}})
    records = {'E1':dict(tool='transit_find_stops', arguments={'network':'city','text':'Central Library'}, result=result)}
    query = dict(network='city', origins=[{'stop':'16159'}], destinations=[{'stop':'16181'}])
    guard = chat.endpoint_guard(query, [{'role':'user','content':'从16159到 Central Library'}], records)
    assert guard['error']['code']=='needs_stop_confirmation'
    assert guard['error']['field']=='destination' and guard['error']['evidence_ids']==['E1']
    assert chat.endpoint_guard(query, [{'role':'user','content':'从16159到 Ctrl Lib'}], records) is None


def test_opposite_stop_name_does_not_authorize_the_base_stop():
    chat = Chat(client=Script([]), now=lambda:NOW)
    query = dict(network='city', origins=[{'stop':'42189'}], destinations=[{'stop':'16159'}])
    messages = [{'role':'user','content':'从 Opp The Hillford 到16159'}]
    assert chat.endpoint_guard(query, messages, {})['error']['code']=='needs_origin'
    query['origins'] = [{'stop':'42181'}]
    assert chat.endpoint_guard(query, messages, {}) is None


def test_selection_cannot_accept_negation_ambiguous_or_unshown_candidates():
    pending = dict(candidates=[dict(id='16181',name='Ctrl Lib')])
    for reply in ['不是', '不是16181', '不要选第一个', '也许吧', '第二个', '42189']:
        assert stop_selection(reply,pending) is None
    for reply in ['是的。', 'YES', '1', '第一个', '16181', 'Ctrl Lib']:
        assert stop_selection(reply,pending)['id']=='16181'
    pending['candidates'].append(dict(id='99999', name='Ctrl Lib'))
    assert stop_selection('Ctrl Lib',pending) is None
    assert stop_selection('是的',pending) is None


def test_suggestion_evidence_is_bounded_and_cannot_invent_or_mix_networks():
    chat = Chat(client=Script([]), now=lambda:NOW)
    gateway = TransitTools()
    records = {}
    for key, text in [('E1','Lib'),('E2','Ctrl Lib'),('E3','no_such_stop')]:
        arguments = {'network':'city','text':text}
        result = gateway.call({'tool':'transit_find_stops','arguments':arguments})
        records[key] = dict(tool='transit_find_stops', arguments=arguments, result=result)
    answer = dict(kind='stop_candidates', field='origin', call_ids=['E1','E2'])
    rendered = chat.render(answer, records)
    assert len(rendered['candidates'])==3
    assert len({s['id'] for s in rendered['candidates']})==3
    assert '最多展示 3 个' in rendered['text']
    for invalid in [{**answer, 'name':'fabricated'}, {**answer, 'call_ids':['E999']},
                    {**answer, 'call_ids':['E3']}, {**answer, 'call_ids':['E1','E1']},
                    {**answer, 'field':'invented'}]:
        with pytest.raises((ValueError, KeyError)):
            chat.render(invalid, records)
    mixed = deepcopy(records)
    mixed['E2']['arguments']['network']='home'
    with pytest.raises(ValueError):
        chat.render(answer,mixed)
    records['E1']['tool']='transit_nearby_stops'
    with pytest.raises(ValueError):
        chat.render(answer,records)


def test_confirmation_state_cleared_on_reset_and_expiry():
    clock = [0]
    chat = Chat(client=Script([lookup(), suggest('E1'),
                              final({'kind':'clarify','field':'destination'})]),
                now=lambda:NOW, clock=lambda:clock[0])
    chat.ask('从 Central Library 出发')
    clock[0]=10801
    chat.ask('是的')
    assert chat.pending_stop is None and not chat.confirmed_stops
    chat.pending_stop = {'candidates':[]}
    chat.confirmed_stops.add(('city','16181'))
    chat.reset()
    assert chat.pending_stop is None and not chat.confirmed_stops


def test_empty_lookup_is_useful_without_claiming_no_such_real_world_stop():
    chat = Chat(client=Script([lookup('no_such_stop'), final({'kind':'data','call_id':'E1'})]), now=lambda:NOW)
    result = chat.ask('查站')
    assert result['ok'] and '补充' in result['text'] and '不表示现实中没有' in result['text']
