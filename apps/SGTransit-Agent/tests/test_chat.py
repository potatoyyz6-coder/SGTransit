from datetime import datetime
from copy import deepcopy
import json
from types import SimpleNamespace

import pytest

from agent.chat import Chat
from agent.deepseek import DeepSeek, ModelError
from sg_transit.api import SGT


NOW = datetime(2026,10,27,9,tzinfo=SGT)


class Script:
    model = 'scripted-test-not-real-model'
    configured = True

    def __init__(self, steps):
        self.steps = iter(steps)
        self.requests = []

    def complete(self, messages, tools):
        self.requests.append(deepcopy(messages))
        step = next(self.steps)
        return step(messages) if callable(step) else step, {'prompt_tokens':5,'completion_tokens':2,'total_tokens':7}


def final(value):
    return {'role':'assistant','content':json.dumps(value)}


def tool(name, args, identifier='call_1'):
    return {'role':'assistant','tool_calls':[{'id':identifier,'type':'function',
            'function':{'name':name,'arguments':json.dumps(args)}}]}


QUERY = {'network':'home','origins':[{'stop':'16189'}], 'destinations':[{'stop':'42171'}],
         'departure_time':'2026-10-27T10:00:00+08:00','preference':'few_transfers'}


def plan_result(messages):
    return next(json.loads(m['content'])['data'] for m in messages
                if m['role']=='tool' and json.loads(m['content']).get('tool')=='transit_plan')


def detail(messages):
    p = plan_result(messages)
    return tool('transit_route_detail', {'plan_id':p['plan_id'],'route_id':p['routes'][0]['id']}, 'call_2')


def routes(messages):
    p = plan_result(messages)
    return final({'kind':'routes','plan_id':p['plan_id'],'route_ids':[p['routes'][0]['id']]})


def test_tool_loop_grounded_output_and_preference():
    client = Script([tool('transit_plan', QUERY), detail, routes])
    chat = Chat(client=client, now=lambda:NOW)
    result = chat.ask('从16189到42171，今天十点少换乘')
    assert result['ok'] and result['kind']=='routes'
    assert result['preference']=='few_transfers' and result['model_requests']==3
    planned = plan_result(client.requests[-1])
    assert result['routes'][0]['id'] == planned['routes'][0]['id']
    assert '模型' in result['text'] and result['usage']['total_tokens']==21
    assert len(client.requests[1][-1]['content']) > 0 and client.requests[1][-1]['role']=='tool'


def test_followup_uses_existing_plan():
    def combinations(messages):
        p = plan_result(messages)
        return tool('transit_route_combinations', {'plan_id':p['plan_id'],'origin':'16189','destination':'42171'},'call_3')
    chat = Chat(client=Script([tool('transit_plan',QUERY), detail, routes, combinations,
        final({'kind':'alternatives','call_id':'E3'})]),now=lambda:NOW)
    first=chat.ask('今天十点从16189到42171规划')
    second=chat.ask('还有什么备选？')
    assert second['ok'] and second['kind']=='alternatives' and second['plan_id']==first['plan_id']
    assert chat.gateway.plan_count==1 and second['view']['compatible_count']>0


def test_fabricated_route_free_text_and_extra_fields_are_not_shown():
    false = {'kind':'routes','plan_id':'invented','route_ids':['fake']}
    chat=Chat(client=Script([final(false),final(false)]),now=lambda:NOW)
    out=chat.ask('路线')
    assert not out['ok'] and out['error']['code']=='ungrounded_answer' and not chat.history
    chat=Chat(client=Script([final({'kind':'clarify','field':'origin','question':'999路实时还有1分钟'}),
                             final({'kind':'clarify','field':'origin'})]),now=lambda:NOW)
    out=chat.ask('回家')
    assert out['ok'] and '999' not in out['text']


def test_duplicate_tool_is_cached_and_unknown_action_cannot_execute():
    calls = [tool('transit_start_journey', {'consent':True}, f'call_{i}') for i in range(2)]
    chat=Chat(client=Script([*calls,final({'kind':'issue','call_id':'E2'})]),now=lambda:NOW)
    out=chat.ask('开始行程')
    assert out['ok'] and out['error']['code']=='tool_unavailable'
    assert chat.gateway.plan_count == 0


def test_budget_stops_tool_loop_and_no_partial_history():
    steps=[tool('transit_data_info',{},f'call_{i}') for i in range(Chat.MAX_REQUESTS)]
    chat=Chat(client=Script(steps),now=lambda:NOW)
    out=chat.ask('查数据')
    assert not out['ok'] and out['error']['code']=='request_budget' and not chat.history


def test_model_error_sanitized_and_key_not_in_messages():
    seen=[]
    def transport(body):
        seen.append(body)
        raise RuntimeError('fake-secret-inside-exception')
    model=DeepSeek(key='test-secret', transport=transport)
    with pytest.raises(ModelError) as error:
        model.complete([{'role':'user','content':'hello'}],[])
    assert 'test-secret' not in str(error.value)+json.dumps(seen)
    assert 'fake-secret' not in str(error.value)
    assert seen[0]['thinking']=={'type':'disabled'}


def test_key_missing_and_sensitive_input_do_not_invoke_transport():
    def forbidden(body):
        raise AssertionError('must not invoke')
    chat=Chat(client=DeepSeek(key='',transport=forbidden))
    assert chat.ask('你好')['error']['code']=='missing_key'
    assert chat.ask('sk-'+'x'*30)['error']['code']=='sensitive_input'


def test_reset_and_expiry_discard_conversation():
    clock=SimpleNamespace(value=0)
    client=Script([final({'kind':'clarify','field':'origin'})]*3)
    chat=Chat(client=client, clock=lambda:clock.value, now=lambda:NOW)
    assert chat.ask('回家')['ok']
    clock.value=10801
    chat.ask('回家')
    assert chat.turns==1 and len(chat.history)==2
    chat.reset()
    assert not chat.history and not chat.records


def test_missing_destination_cannot_use_case_default():
    chat=Chat(client=Script([tool('transit_plan',QUERY),
        final({'kind':'clarify','field':'destination'})]),now=lambda:NOW)
    result=chat.ask('今天十点从16189出发')
    assert result['ok'] and result['field']=='destination'
    assert result['trace'][0]['result']['error']['code']=='needs_destination'
    assert chat.gateway.plan_count == 0


def test_evidence_reference_is_in_tool_body_and_not_protocol_metadata():
    def answer(messages):
        result=json.loads(messages[-1]['content'])
        assert result['evidence_id']=='E1'
        return final({'kind':'issue','call_id':result['evidence_id']})
    chat=Chat(client=Script([tool('transit_find_stops',{'network':'home','text':'01012'},'opaque_id'),answer]),now=lambda:NOW)
    result=chat.ask('01012在这个路网吗？')
    assert result['ok'] and result['error']['code']=='outside_network'
    assert result['trace'][0]['evidence_id']=='E1'
    assert result['trace'][0]['call_id']=='opaque_id'


def test_unknown_evidence_reference_fails_closed():
    answer=final({'kind':'data','call_id':'E999'})
    result=Chat(client=Script([answer,answer]),now=lambda:NOW).ask('查站')
    assert not result['ok'] and result['error']['code']=='ungrounded_answer'


def test_model_generated_lookup_does_not_authorize_missing_endpoint():
    chat=Chat(client=Script([]),now=lambda:NOW)
    found=chat.gateway.call({'tool':'transit_find_stops','arguments':{'network':'home','text':'42171'}})
    records={'E1':dict(tool='transit_find_stops',arguments={'text':'42171'},result=found)}
    blocked=chat.endpoint_guard(QUERY,[{'role':'user','content':'从16189出发'}],records)
    assert blocked['error']['code']=='needs_destination'
    assert chat.endpoint_guard(QUERY,[{'role':'user','content':'16189到42171'}],records) is None
