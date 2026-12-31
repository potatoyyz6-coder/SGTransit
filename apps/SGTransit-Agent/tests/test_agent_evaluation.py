import json

from agent.evaluate import CASES, DECISION_CASES, grade


def test_acceptance_has_twenty_frozen_cases_and_explicit_categories():
    cases=json.loads(CASES.read_text(encoding='utf-8'))
    assert len(cases)==len({c['id'] for c in cases})==20
    assert {group:sum(c['category']==group for c in cases) for group in ('normal','clarification','followup','limits')} == {
        'normal':8,'clarification':4,'followup':4,'limits':4}


def test_grader_rejects_wrong_date_endpoints_and_uncompleted_turn():
    case={'messages':['question'],'expect':{'kind':'routes','origin':'16189','destination':'42171',
          'departure':'2026-10-28T10:00','preference':'few_transfers'}}
    result={'ok':True,'kind':'routes','preference':'fastest','routes':[{'origin':'16181','destination':'42171'}],
            'query':{'departure_time':'2026-10-27T10:00:00+08:00'}}
    passed,reasons=grade(case,[result])
    assert not passed and set(reasons)=={'preference_mismatch','origin_mismatch','departure_mismatch'}
    assert grade(case,[{'ok':False}]) == (False,['turn_failed'])


def test_decision_suite_is_separate_and_grades_actual_views_and_clickable_stops():
    cases=json.loads(DECISION_CASES.read_text(encoding='utf-8'))
    assert len(cases)==5 and len({c['id'] for c in cases})==5
    case=dict(messages=['query'],expect=dict(kind='routes',presentation='decisions'))
    passed,reasons=grade(case,[dict(ok=True,kind='routes',presentation='decisions',routes=[],query={})])
    assert not passed and 'missing_decision_views' in reasons
    case=dict(messages=['query'],expect=dict(kind='stop_candidates',max_stop_cards=3))
    assert grade(case,[dict(ok=True,kind='stop_candidates',candidates=[dict(id='16189')])])[0] is False
    assert grade(case,[dict(ok=True,kind='stop_candidates',candidates=[dict(id='16189',action_token='host-token')])])[0]
