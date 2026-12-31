"""Merge only backend-confirmed ride segments, keep useful continuations independent."""
from copy import deepcopy

from agent.decision_views import DecisionViews
from sg_transit.api import TransitTools
from test_decision_views import planned_chat


QUERY=dict(network='city',origins=[{'stop':'42189'}],destinations=[{'stop':'16181'}],
           departure_time='2026-11-02T10:00:00+08:00')


def test_same_ride_corridor_groups_services_without_merging_their_followups():
    chat,client,gateway,result=planned_chat(QUERY)
    view=result['decision_views'][0]
    group=next(g for g in view['corridors'] if {o['service_id'] for o in g['options']}=={'66-D1','871-D1'})
    assert group['start']['name']=='The Hillford'
    assert group['end']['name']=='Opp Pei Hwa Presby Pr Sch'
    assert len({o['branch'] for o in group['options']})==2
    assert len({o['expand']['token'] for o in group['options']})==2
    assert len(view['corridors'])==3 and len(view['choices'])==5
    original_requests=len(client.requests)
    for choice in group['options']:
        expanded=chat.act(choice['expand']['token'])
        assert expanded['ok'] and expanded['model_requests']==0
        branch=expanded['decision_views'][0]
        assert branch['source_selection']==choice['selection']
        assert branch['prefixes'][0]['service']==choice['service']
    assert len(client.requests)==original_requests


def test_174_expansion_does_not_silently_select_a_transfer_chain():
    chat,_,_,result=planned_chat(QUERY)
    choice=next(c for c in result['decision_views'][0]['choices'] if c['service_id']=='174-D1')
    expanded=chat.act(choice['expand']['token'])
    view=expanded['decision_views'][0]
    assert view['selection']==view['source_selection']==choice['selection']
    assert [p['service'] for p in view['prefixes']]==['174 路']
    choices={c['service_id']:c for c in view['choices']}
    assert {'174-D1','61-D1','970-D1'} <= choices.keys()
    assert choices['174-D1']['action']=='continue'
    assert all(choices[service]['action']=='transfer' for service in ('61-D1','970-D1'))
    # All three remain choices at this frontier, not an automatically selected transfer.
    for service in ('174-D1','61-D1','970-D1'):
        option=choices[service]
        assert option['selection']==view['selection']+[option['branch']]
        assert option['expand']['token']
    assert not any('不表示必须下车' in text for text in view['limits'])
    # New continuations can grow the pool; original route references stay inspectable.
    assert any(f['rows'] for f in view['route_families'])
    assert expanded['model_requests']==0


def test_matching_endpoints_do_not_merge_different_backend_physical_nodes():
    gateway=TransitTools()
    plan=gateway.call(dict(tool='transit_plan',arguments=QUERY))['data']
    args=dict(plan_id=plan['plan_id'],origin='42189',destination='16181')
    response=gateway.call(dict(tool='transit_route_combinations',arguments=args))
    data=deepcopy(response['data'])
    shared=next(n for n in data['nodes'] if n['kind']=='choice' and {o['service'] for o in n['options']}=={'66-D1','871-D1'})
    data['nodes'].remove(shared)
    # Synthetic equal endpoints with DIFFERENT node identities stand for different stop paths.
    for index,option in enumerate(shared['options']):
        node=deepcopy(shared)
        node.update(id=100+index,service=option['service'],options=[option])
        data['nodes'].append(node)
    view=DecisionViews(lambda name,args:dict(response,data=data),lambda action:'test').build(args,follow=False)
    assert len(view['corridors'])==4
    assert not any({'66-D1','871-D1'} <= {o['service_id'] for o in g['options']} for g in view['corridors'])


def test_all_backend_choices_survive_grouping_including_non_direct_ride_options():
    _,_,gateway,result=planned_chat(QUERY)
    view=result['decision_views'][0]
    raw=gateway.call(dict(tool='transit_route_combinations',arguments=dict(plan_id=result['plan_id'],
        origin='42189',destination='16181',selection=view['selection'])))['data']
    original={(o['branch'],o['service']) for n in raw['nodes'] if n['kind']=='choice' for o in n['options']}
    grouped={(o['branch'],o['service_id']) for g in view['corridors'] for o in g['options']}
    assert original==grouped
    # Keep the two-transfer 66/871 connections as well as the shorter 61 path.
    assert {'66-D1','871-D1','61-D1'} <= {s for _,s in grouped}
