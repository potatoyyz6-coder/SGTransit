"""Evidence and usability checks for the key-free offline showcase."""
from copy import deepcopy
import json

import pytest

from experiments.city_demo import describe, main, make_record, prefix_options, validate_candidates
from experiments.local_planner import LocalPlanner
from sg_transit.city_routing import EventLeg, EventRoute
from sg_transit.route_combinations import CombinationIndex
from sg_transit.routing import RoutingParameters
from test_city_routing import NOW, network


def fixture_routes():
    # R3 can reach the same junction but did not follow R1's travelled prefix.
    net, _, _ = network([('1', '1', 'ABCD'), ('2', '1', 'BD'),
                         ('3', '1', 'AEC'), ('4', '1', 'CD')])
    routes = [EventRoute('A', 'D', (EventLeg('1-D1', 0, 3),)),
              EventRoute('A', 'D', (EventLeg('1-D1', 0, 1), EventLeg('2-D1', 0, 1))),
              EventRoute('A', 'D', (EventLeg('3-D1', 0, 2), EventLeg('4-D1', 0, 1)))]
    p = RoutingParameters()
    rows = [dict(net.reference(r, NOW, p), id=f'R{i}') for i, r in enumerate(routes)]
    index = CombinationIndex(net, [(row['id'], r) for row, r in zip(rows, routes)])
    return net, routes, rows, p, index


def test_compatible_prefix_and_same_vehicle_accounting():
    net, routes, rows, p, index = fixture_routes()
    validate_candidates(net, routes, rows, NOW, p, index)
    choices = prefix_options(index, rows, 'R0')
    assert [j['stop'] for j in choices] == ['B']
    options = {o['service_no']: o for o in choices[0]['options']}
    assert options['1']['action'] == 'continue'
    assert options['1']['added_boarding_wait_minutes'] == 0
    assert options['2']['action'] == 'transfer'
    assert options['2']['added_boarding_wait_minutes'] == 7.5
    assert options['2']['route_ids'] == ['R1']
    # Reaching C via a different prefix must not expose service 4 as an option.
    assert all('R2' not in o['route_ids'] for j in choices for o in j['options'])
    assert rows[0]['wait_minutes'] == 7.5 and rows[0]['transfers'] == 0


@pytest.mark.parametrize('field,value', [('wait_minutes', 22.5), ('transfers', 1),
                                        ('estimated_total_minutes', 99)])
def test_validation_rejects_changed_route_evidence(field, value):
    net, routes, rows, p, index = fixture_routes()
    rows = deepcopy(rows)
    rows[0][field] = value
    with pytest.raises(ValueError, match='evidence changed'):
        validate_candidates(net, routes, rows, NOW, p, index)


def test_validation_rejects_missing_or_spliced_combination():
    net, routes, rows, p, index = fixture_routes()
    index.paths['R0'] = index.paths['R2']
    with pytest.raises(ValueError, match='stop-event path'):
        validate_candidates(net, routes, rows, NOW, p, index)
    index.route_ids.remove('R1')
    with pytest.raises(ValueError, match='lost/added'):
        validate_candidates(net, routes, rows, NOW, p, index)


def test_offline_cli_preserves_all_candidates_and_reproducible_explanations(tmp_path, monkeypatch):
    import socket

    def forbidden(*args, **kwargs):
        raise AssertionError('The offline demo must not open any connection')

    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(socket.socket, 'connect_ex', forbidden)
    monkeypatch.setattr(socket, 'getaddrinfo', forbidden)
    main(['--origin', '16189', '--destination', '42171', '--output', str(tmp_path)])
    payload = json.loads((tmp_path/'queries.json').read_text(encoding='utf-8'))
    record = payload['records'][0]
    assert record['candidate_count'] == len(record['rows']) > 3
    assert record['combination_count'] == record['eligible_count']
    assert record['junctions']
    assert payload['lta_requests'] == payload['model_requests'] == 0
    assert len(payload['source_hashes']) == 7
    assert 'src/sg_transit/city_continuations.py' in payload['source_hashes']
    report = (tmp_path/'report.md').read_text(encoding='utf-8')
    assert '继续乘坐' in report and '下车换乘' in report
    assert '不是实时剩余时间' in report and '接驳未确认' in report
    again = make_record(LocalPlanner(), '16189', '42171', record['departure'])
    for key in ('rows', 'representative_ids', 'junctions', 'provenance', 'search'):
        assert again[key] == record[key]
    assert describe(again) == describe(record)


@pytest.mark.parametrize('args', [[], ['--origin', '16189'],
                                ['--suite', '--origin', '16189'],
                                ['--suite', '--departure', '2026-10-30T10:00']])
def test_cli_rejects_ambiguous_inputs(args):
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2


def test_unknown_stop_has_clear_error_and_no_success_artifact(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        main(['--origin', 'XXXXX', '--destination', '16159', '--output', str(tmp_path)])
    assert exc.value.code == 2
    assert 'Unknown stop ID' in capsys.readouterr().err
    assert not (tmp_path/'report.md').exists()


def test_same_stop_and_no_candidate_are_explained():
    planner = LocalPlanner()
    same = make_record(planner, '16189', '16189', '2026-10-31T10:00:00+08:00')
    assert same['rows'][0]['estimated_total_minutes'] == 0
    assert '无需乘车' in describe(same)
    night = make_record(planner, '16189', '42171', '2026-10-31T02:00:00+08:00')
    assert not night['rows']
    text = describe(night)
    assert '本次没有默认参考路线' in text
    assert '无候选仅说明本次' in text
