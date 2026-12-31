"""Compact previews fold only existing references; no route construction."""
from copy import deepcopy

from agent.decision_views import same_downstream_variant
from test_decision_views import planned_chat


def leg(service,board,alight,a,b):
    return dict(service_id=service,board_stop=board,alight_stop=alight,board_sequence=a,alight_sequence=b)


def examples():
    short=dict(origin='10000',destination='90000',legs=[leg('871-D1','10000','30000',10,20),
        leg('75-D1','30000','40000',5,8),leg('183-D1','40000','90000',4,8)])
    long=dict(origin='10000',destination='90000',legs=[leg('157-D2','10000','20000',2,4),
        leg('871-D1','20000','30000',15,20),*deepcopy(short['legs'][1:])])
    return long,short


def test_existing_longer_prefix_folds_into_directly_boardable_service_chain():
    long,short=examples()
    before=deepcopy((long,short))
    assert same_downstream_variant(long,short)
    assert (long,short)==before
    assert not same_downstream_variant(short,long)


def test_new_connection_is_retained_and_missing_event_evidence_is_not_guessed():
    long,short=examples()
    separate=deepcopy(long)
    separate['legs'][1]['service_id']='41-D1'
    assert not same_downstream_variant(separate,short)
    wrong_direction=deepcopy(short)
    wrong_direction['legs'][0]['service_id']='871-D2'
    assert not same_downstream_variant(long,wrong_direction)
    long['legs'][1]['board_sequence']=None
    assert not same_downstream_variant(long,short)


def test_transfer_station_variants_are_folded_as_chains_without_splicing_rows():
    long,short=examples()
    short['legs'][1].update(alight_stop='41000',alight_sequence=7)
    short['legs'][2].update(board_stop='41000',board_sequence=3)
    before=deepcopy((long,short))
    assert same_downstream_variant(long,short)
    assert (long,short)==before


def test_cde_preview_shows_direct_871_and_keeps_different_157_connection():
    query=dict(network='city',origins=[{'stop':'42189'}],destinations=[{'stop':'16159'}],
               departure_time='2026-11-03T21:00:00+08:00')
    _,_,_,result=planned_chat(query)
    view=result['decision_views'][0]
    choices={c['service_id']:c for c in view['choices']}
    assert choices['871-D1']['branch'] in view['primary_branches']
    assert choices['871-D1']['witness']['chain'].startswith('871 →')
    assert choices['157-D2']['witness']['chain'].startswith('157 → 41 →')
    assert not choices['157-D2'].get('same_downstream')
    assert len(view['primary_branches'])<=3
    assert len(choices)==4  # the fourth service remains an expandable choice
