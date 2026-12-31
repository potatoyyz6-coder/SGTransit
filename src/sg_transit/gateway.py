"""Local read-only tool gateway. JSONL stdin/stdout; no LLM or HTTP server required."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import sys

from sg_transit.tool_contract import CATALOG
from experiments.local_planner import LocalPlanner, UserError
from experiments.blk18_cde_case import ROOT
from sg_transit.routing import SearchBudgetExceeded

MAX_INPUT = 16384
MAX_OUTPUT = 131072


def reject_constant(value):
    raise ValueError('Non-finite JSON numbers are not supported')


class ToolError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def validate(value, schema):
    """Validate exactly the JSON Schema subset used by our checked-in catalog."""
    types = schema['type']
    types = types if isinstance(types, list) else [types]
    checks = {'null': lambda v: v is None, 'object': lambda v: isinstance(v, dict),
              'array': lambda v: isinstance(v, list), 'string': lambda v: isinstance(v, str),
              'integer': lambda v: type(v) is int,
              'number': lambda v: type(v) in (int, float) and math.isfinite(v)}
    if not any(checks[t](value) for t in types):
        raise ToolError('invalid_arguments', 'Argument type does not match the tool contract.')
    if value is None:
        return
    if 'enum' in schema and value not in schema['enum']:
        raise ToolError('invalid_arguments', 'Argument is outside the supported choices.')
    if isinstance(value, dict):
        if set(value)-set(schema['properties']) or set(schema.get('required', []))-set(value):
            raise ToolError('invalid_arguments', 'Unknown or missing argument fields.')
        for key, item in value.items():
            validate(item, schema['properties'][key])
    elif isinstance(value, list):
        if not schema.get('minItems', 0) <= len(value) <= schema.get('maxItems', 10000):
            raise ToolError('invalid_arguments', 'Array length is outside the supported bounds.')
        for item in value:
            validate(item, schema['items'])
    elif isinstance(value, str):
        if not schema.get('minLength', 0) <= len(value) <= schema.get('maxLength', 10000):
            raise ToolError('invalid_arguments', 'String length is outside the supported bounds.')
        if 'pattern' in schema and re.fullmatch(schema['pattern'], value) is None:
            raise ToolError('invalid_arguments', 'Argument format does not match the tool contract.')
    elif type(value) in (float, int):
        if not schema.get('minimum', -math.inf) <= value <= schema.get('maximum', math.inf):
            raise ToolError('invalid_arguments', 'Number is outside the supported bounds.')


def unavailable_provider():
    raise RuntimeError('This gateway never enables API access')


def compact_row(row):
    # Keep all ride legs and timing components; only omit the expanded stop list.
    return {k: v for k, v in row.items() if k != 'points'}


class TransitTools:
    """One instance per trusted host session. Not thread-safe; serialize calls."""
    def __init__(self):
        self.planner = LocalPlanner(provider_factory=unavailable_provider)
        self.catalog = {t['name']: t for t in CATALOG}

    @property
    def plan_count(self):
        """Host diagnostic; not a model-callable tool."""
        return len(self.planner.plans)

    def stop_name(self, network, code):
        """Ground a user-provided name without exposing a network object."""
        stop = self.planner.stations.bundle(network)[0].stops.get(code)
        return stop.name if stop else None

    def route_detail(self, plan_id, route_id):
        """Revalidate an existing plan/route for trusted host rendering."""
        return self.planner.detail(dict(plan_id=plan_id, route_id=route_id))

    def ensure_plan(self, plan_id):
        """Raise UserError on expired/unknown plan, without returning private state."""
        self.planner.state(plan_id)

    def provenance(self):
        manifest = ROOT/'data/real/sources.json'
        source = json.loads(manifest.read_text(encoding='utf-8'))
        hashes = {name: hashlib.sha256((ROOT/'data/real/raw'/name).read_bytes()).hexdigest()
                  for name in ('BusStops.csv', 'BusRoutes.csv')}
        if hashes != source['raw_sha256']:
            raise ToolError('source_mismatch', 'Local CSV hashes differ from sources.json; stop and review the source update.')
        fingerprint = (hashes['BusStops.csv'], hashes['BusRoutes.csv'], hashlib.sha256(manifest.read_bytes()).hexdigest())
        if hasattr(self, '_fingerprint') and self._fingerprint != fingerprint:
            raise ToolError('source_changed', 'Source changed during this session; restart the tool host after review.')
        self._fingerprint = fingerprint
        return dict(data_kind='historical_topology', source_url=source['source_url'],
                    accessed_at=source['accessed_at'], upstream_accessed_at=source.get('upstream_accessed_at'),
                    source_commit=source['commit'], raw_sha256=hashes, verified=True,
                    manifest_sha256=fingerprint[2], api_calls=0)

    def service_pattern(self, args):
        with (ROOT/'data/real/raw/BusRoutes.csv').open(encoding='utf-8-sig', newline='') as f:
            rows = [r for r in csv.DictReader(f) if r['ServiceNo']==args['service_no'] and r['Direction']==args['direction']]
        rows.sort(key=lambda r: int(r['StopSequence']))
        if not rows:
            raise ToolError('pattern_not_found', 'No matching pattern in the local historical CSV.')
        sequences = [r['StopSequence'] for r in rows]
        if len(set(sequences)) != len(sequences):
            raise ToolError('ambiguous_pattern', 'Duplicate stop-sequence keys require source review.')
        visits, events = {}, []
        for row in rows:
            stop = row['BusStopCode']
            visits[stop] = visits.get(stop, 0)+1
            events.append(dict(service_no=row['ServiceNo'], direction=row['Direction'],
                sequence=int(row['StopSequence']), stop=stop, visit_number=visits[stop],
                cumulative_distance_km=float(row['Distance']),
                historical_windows={k: v for k, v in row.items() if k.endswith(('_FirstBus', '_LastBus'))}))
        offset, limit = args.get('offset', 0), args.get('limit', 50)
        return dict(events=events[offset:offset+limit], total=len(events), offset=offset,
                    next_offset=offset+limit if offset+limit < len(events) else None,
                    repeated_stop_pattern=any(n > 1 for n in visits.values()),
                    timing='distances_and_historical_windows_not_live_timetable')

    def execute(self, name, args):
        if name == 'transit_data_info':
            return dict(storage='local_csv_not_sql', datasets=['BusStops.csv', 'BusRoutes.csv'],
                        routing=self.planner.stations.config())
        if name == 'transit_find_stops':
            result = self.planner.stations.stops(args)
            networks = {name:self.planner.stations.bundle(name)[0] for name in ('city','home','school','service97')}
            for stop in result['stops']:
                stop['available_networks'] = [name for name, net in networks.items() if stop['id'] in getattr(net,'covered',net.stops)]
            return result
        if name == 'transit_nearby_stops':
            result = self.planner.stations.nearby(args)
            result['omitted_from_tool_response'] = max(0, len(result['stops'])-25)
            result['stops'] = result['stops'][:25]
            return result
        if name == 'transit_service_pattern':
            return self.service_pattern(args)
        if name == 'transit_plan':
            result = self.planner.plan({**args, 'query_type':'stations', 'mode':'model'})
            result.pop('families')
            state = self.planner.state(result['plan_id'])
            pref = args.get('preference', 'fastest')
            metric = {'fastest':'estimated_total_minutes', 'few_transfers':'transfers', 'less_wait':'wait_minutes'}[pref]
            eligible = sorted((r for r in state['rows'] if r['recommendable']),
                              key=lambda r: (r[metric], r['estimated_total_minutes'], r['id']))
            groups = {}
            for row in eligible:
                key = (row['route']['origin'], row['route']['destination'], tuple(row['services']))
                groups.setdefault(key, []).append(row)
            result['routes'] = [{**compact_row(self.planner.public_row(group[0], state['data'][0])),
                                 'variant_count':len(group)} for group in list(groups.values())[:8]]
            result['preference'] = pref
            result['ranking_scope'] = 'all_eligible_candidates_in_this_bounded_search'
            result['displayed_families'] = len(result['routes'])
            result['omitted_families'] = max(0, len(groups)-8)
            return result
        if name == 'transit_route_detail':
            return self.planner.detail(args)
        if name == 'transit_route_combinations':
            result = self.planner.combinations(args)
            result['routes'] = [compact_row(row) for row in result['routes']]
            return result
        raise ToolError('tool_unavailable', 'Tool is not registered in the read-only gateway.')

    def call(self, request):
        try:
            if (not isinstance(request, dict) or set(request) != {'tool', 'arguments'} or
                    not isinstance(request['tool'], str)):
                raise ToolError('invalid_request', 'Use exactly tool and arguments fields.')
            name = request['tool']
            if name not in self.catalog:
                raise ToolError('tool_unavailable', 'Tool is not registered in the read-only gateway.')
            args = request['arguments']
            validate(args, self.catalog[name]['parameters'])
            evidence = self.provenance()
            data = self.execute(name, args)
            result = dict(ok=True, tool=name, data=data, evidence=evidence)
            if len(json.dumps(result, ensure_ascii=False, allow_nan=False).encode('utf-8')) > MAX_OUTPUT:
                raise ToolError('response_too_large', 'Narrow the query or use paging; no partial JSON returned.')
            return result
        except ToolError as exc:
            return dict(ok=False, error=dict(code=exc.code, message=str(exc)))
        except UserError as exc:
            return dict(ok=False, error=dict(code='plan_expired' if exc.status == 410 else exc.code, message=str(exc)))
        except SearchBudgetExceeded:
            return dict(ok=False, error=dict(code='budget_exceeded', message='Search budget reached, not proof of no route.'))
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            return dict(ok=False, error=dict(code='data_unavailable', message='Cannot use the local data; inspect the source files locally.'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--catalog', action='store_true')
    args = parser.parse_args()
    # Avoid Windows console encodings corrupting Chinese stop names or JSON input.
    sys.stdin.reconfigure(encoding='utf-8')
    sys.stdout.reconfigure(encoding='utf-8')
    if args.catalog:
        print(json.dumps(CATALOG, ensure_ascii=False, indent=2))
        return
    host = TransitTools()
    while True:
        raw = sys.stdin.buffer.readline(MAX_INPUT+1)
        if not raw:
            break
        if len(raw) > MAX_INPUT:
            while raw and not raw.endswith(b'\n'):
                raw = sys.stdin.buffer.readline(MAX_INPUT+1)
            result = dict(ok=False, error=dict(code='request_too_large', message='One JSON line may be at most 16 KiB.'))
        else:
            try:
                request = json.loads(raw.decode('utf-8-sig'), parse_constant=reject_constant)
                result = host.call(request)
            except (ValueError, UnicodeError, RecursionError):
                result = dict(ok=False, error=dict(code='invalid_json', message='Expected one valid UTF-8 JSON object per line.'))
        print(json.dumps(result, ensure_ascii=False, allow_nan=False), flush=True)


if __name__ == '__main__':
    main()
