import json
import subprocess
import sys

import pytest

from sg_transit.gateway import ROOT, TransitTools


@pytest.fixture
def gateway():
    return TransitTools()


def call(gateway, name, **args):
    return gateway.call({'tool':name, 'arguments':args})


def test_verified_local_catalog_and_direction_pattern(gateway):
    info = call(gateway, 'transit_data_info')
    assert info['ok'] and info['data']['storage'] == 'local_csv_not_sql'
    assert info['evidence']['api_calls'] == 0 and info['evidence']['verified']
    rows = call(gateway, 'transit_service_pattern', service_no='151', direction='2', limit=100)
    assert rows['ok']
    events = rows['data']['events']
    codes = [e['stop'] for e in events]
    assert codes.index('16189') < codes.index('12061')
    assert all(e['direction'] == '2' for e in events)
    page = call(gateway, 'transit_service_pattern', service_no='151', direction='2', limit=2, offset=2)
    assert page['data']['events'] == events[2:4] and page['data']['next_offset'] == 4


def test_stop_ids_and_nearby_are_not_walking_claims(gateway):
    stops = call(gateway, 'transit_find_stops', network='home', text='01012')
    assert stops['ok'] and stops['data']['stops'][0]['id'] == '01012'
    assert stops['data']['stops'][0]['covered'] is False
    nearby = call(gateway, 'transit_nearby_stops', network='home', center='16189')
    assert nearby['ok'] and nearby['data']['distance_kind'] == 'straight_line_not_verified_walk'
    assert len(nearby['data']['stops']) <= 25


def test_plan_detail_combinations_share_original_ids_and_unknown_access(gateway):
    result = call(gateway, 'transit_plan', network='home', origins=[{'stop':'16189'}],
                  destinations=[{'stop':'42171'}], departure_time='2026-10-27T10:00:00+08:00')
    assert result['ok']
    plan = result['data']
    route = plan['routes'][0]
    assert route['reference_total_minutes'] is None and route['access_minutes'] is None
    detail = call(gateway, 'transit_route_detail', plan_id=plan['plan_id'], route_id=route['id'])
    assert detail['ok'] and detail['data']['points']
    for key in ('estimated_total_minutes','ride_minutes','wait_minutes','buffer_minutes','delay_minutes'):
        assert route[key] == detail['data'][key]
    view = call(gateway, 'transit_route_combinations', plan_id=plan['plan_id'], origin='16189', destination='42171')
    assert view['ok'] and view['data']['compatible_count'] == plan['eligible_count']
    assert {r['id'] for r in view['data']['routes']} <= {r['id'] for r in gateway.planner.state(plan['plan_id'])['rows']}
    other = TransitTools()
    assert call(other, 'transit_route_detail', plan_id=plan['plan_id'], route_id=route['id'])['error']['code'] == 'plan_expired'


@pytest.mark.parametrize('name,args', [
    ('transit_find_stops', {'network':'home','text':'151','sql':'SELECT secret'}),
    ('transit_service_pattern', {'service_no':'151','direction':2}),
    ('transit_nearby_stops', {'network':'home','center':16189}),
    ('transit_nearby_stops', {'network':'home','center':'16189','radius_m':float('nan')}),
    ('transit_data_info', {'path':'../.env'}),
])
def test_contract_rejects_unsafe_or_invalid_arguments(gateway, name, args):
    assert gateway.call({'tool':name,'arguments':args})['error']['code'] == 'invalid_arguments'


def test_unregistered_mutation_and_no_sql_shell_tools(gateway):
    for name in ('transit_start_journey','send_notification','query_sql','run_shell'):
        result = call(gateway, name, consent=True)
        assert result['error']['code'] == 'tool_unavailable'
    assert not gateway.planner.plans


def test_source_hash_mismatch_stops_before_using_data(gateway, monkeypatch, tmp_path):
    import sg_transit.gateway as module
    target = tmp_path/'data/real/raw'
    target.mkdir(parents=True)
    for name in ('BusStops.csv', 'BusRoutes.csv'):
        (target/name).write_bytes(b'wrong source')
    (target.parent/'sources.json').write_bytes((ROOT/'data/real/sources.json').read_bytes())
    monkeypatch.setattr(module, 'ROOT', tmp_path)
    assert call(gateway, 'transit_data_info')['error']['code'] == 'source_mismatch'


def test_jsonl_process_rejects_nonfinite_and_oversize_then_recovers():
    requests = 'x'*17000+'\n'+ '{"tool":"transit_data_info","arguments":{"bad":NaN}}\n'
    requests += json.dumps({'tool':'transit_service_pattern','arguments':{'service_no':'151','direction':'2','limit':2}})+'\n'
    result = subprocess.run([sys.executable, '-m', 'sg_transit.gateway'], input=requests.encode(),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=ROOT, timeout=30)
    assert result.returncode == 0 and not result.stderr
    lines = [json.loads(line) for line in result.stdout.splitlines()]
    assert len(lines) == 3
    assert lines[0]['error']['code'] == 'request_too_large'
    assert lines[1]['error']['code'] == 'invalid_json'
    assert lines[2]['ok'] and len(lines[2]['data']['events']) == 2
