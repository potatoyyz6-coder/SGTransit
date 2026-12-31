"""Provider-neutral JSON Schema contracts for the executable read-only tools."""


def obj(properties, required=()):
    return dict(type='object', properties=properties, required=list(required), additionalProperties=False)


def string(maximum=100, **extra):
    return dict(type='string', minLength=1, maxLength=maximum, **extra)


NETWORK = string(enum=['city', 'home', 'school', 'service97'])
IDENTIFIER = string(100)
STOP = string(5, pattern='^[0-9]{5}$')
PAGE = dict(type='integer', minimum=0, maximum=10000)
MINUTES = dict(type=['number', 'null'], minimum=0, maximum=120)


def endpoint(field):
    return dict(type='array', minItems=1, maxItems=3,
                items=obj({'stop': STOP, field: MINUTES}, ['stop']))


CATALOG = [
    dict(name='transit_data_info', description='Inspect local CSV provenance, verified hashes and declared routing networks. No API request.',
         parameters=obj({})),
    dict(name='transit_find_stops', description='Search historical stop names or IDs. Catalog presence does not prove routing coverage.',
         parameters=obj({'network': NETWORK, 'text': string()}, ['network', 'text'])),
    dict(name='transit_nearby_stops', description='Find stops near a known center stop using straight-line distance, not verified walking paths.',
         parameters=obj({'network': NETWORK, 'center': STOP,
                         'radius_m': dict(type='number', minimum=0, maximum=2000)}, ['network', 'center'])),
    dict(name='transit_service_pattern', description='Read the ordered historical stop events for one service and direction. Preserve repeated visits; paginate without losing order.',
         parameters=obj({'service_no': string(10, pattern='^[A-Za-z0-9]+$'),
                         'direction': string(enum=['1', '2']), 'offset': PAGE,
                         'limit': dict(type='integer', minimum=1, maximum=100)}, ['service_no', 'direction'])),
    dict(name='transit_plan', description='Generate offline candidates inside one declared network with explicit departure time and 1–3 stops per end. No live arrivals or journey execution.',
         parameters=obj({'network': NETWORK, 'origins': endpoint('access_minutes'),
                         'destinations': endpoint('egress_minutes'), 'departure_time': string(40),
                         'buffer': dict(type='integer', minimum=1, maximum=5),
                         'preference': string(enum=['fastest', 'few_transfers', 'less_wait'])},
                        ['network', 'origins', 'destinations', 'departure_time'])),
    dict(name='transit_route_detail', description='Read an original eligible route from a plan held in this tool process; IDs cannot be reused after expiry/restart.',
         parameters=obj({'plan_id': IDENTIFIER, 'route_id': IDENTIFIER}, ['plan_id', 'route_id'])),
    dict(name='transit_route_combinations', description='Explore provenance-preserving branches of one actual endpoint pair. Selection indexes come from the previous view, never synthesized.',
         parameters=obj({'plan_id': IDENTIFIER, 'origin': STOP, 'destination': STOP,
                         'selection': dict(type='array', maxItems=120, items=PAGE),
                         'choice_page': PAGE, 'route_page': PAGE, 'graph_page': PAGE},
                        ['plan_id', 'origin', 'destination'])),
]

for tool in CATALOG:
    tool.update(status='implemented_read_only', side_effects='memory_only', external_requests=False)
