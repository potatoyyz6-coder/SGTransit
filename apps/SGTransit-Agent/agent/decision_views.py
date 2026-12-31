"""Bounded presentation of backend combination views, never a routing engine."""
from collections import OrderedDict


NOTICE = ('这些是历史数据和离线模型下预先核验的备选走法，实际选择还需结合到站信息；'
          '不能据此判断任意一辆先来都应上。组合没有统一总时间。'
          '本次候选中未找到的服务，不代表现实中没有符合条件的走法。')


class ViewLimit(Exception):
    pass


def service_name(service):
    return service.rsplit('-D', 1)[0] + ' 路'


def action_text(action):
    return {'continue':'继续乘坐，无需下车；不新增等待或换乘',
            'transfer':'下车换乘；需新的等待和换乘缓冲',
            'board':'在此上车；包含首次等待',
            'path_dependent':'取决于已走的前缀，需展开具体分支确认'}.get(action, '路径状态未知')


def options(data):
    """Use each option's own branch, including options folded into one visual node."""
    return [dict(option, start=node['start'], end=node['end'], corridor_id=node['id'])
            for node in data['nodes'] if node['kind']=='choice'
            for option in node.get('options', [node])]


def itinerary(row):
    return '；'.join(f"{service_name(leg['service_id'])}：{leg['board_name']} → {leg['alight_name']}"
                    for leg in row['legs']) or '起终点相同，无需乘车'


def timing(row):
    return (f"模型约 {row['estimated_total_minutes']:.1f} 分钟，换乘 {row['transfers']} 次；"
            f"乘车 {row['ride_minutes']:.1f} + 等待 {row['wait_minutes']:.1f} + "
            f"缓冲 {row['buffer_minutes']:.1f} + 上车延误 {row['delay_minutes']:.1f} 分钟。")


def route_chain(row):
    return ' → '.join(s.rsplit('-D',1)[0] for s in row['services']) or '无需乘车'


def same_downstream_variant(longer, shorter):
    """Fold original references for display only; never build or reject a route.

    The shorter reference boards the later service at the SAME original origin,
    covers its later boarding event and reaches the same alighting event. The
    remaining direction-service chain agrees; transfer-stop variants stay in
    their own original rows. No assertion about actual arrival advantages.
    """
    if (longer['origin'],longer['destination']) != (shorter['origin'],shorter['destination']):
        return False
    extra=len(longer['legs'])-len(shorter['legs'])
    if extra<=0 or not shorter['legs']:
        return False
    if longer['legs'][0]['service_id']==shorter['legs'][0]['service_id']:
        return False
    tail=longer['legs'][extra:]
    if [l['service_id'] for l in tail] != [l['service_id'] for l in shorter['legs']]:
        return False
    a,b=tail[0],shorter['legs'][0]
    if b['board_stop']!=longer['origin'] or a['alight_stop']!=b['alight_stop']:
        return False
    positions=(b.get('board_sequence'),a.get('board_sequence'),a.get('alight_sequence'),b.get('alight_sequence'))
    if not all(isinstance(p,int) for p in positions):
        return False  # no event evidence: keep both references
    return positions[0]<=positions[1]<positions[2] and positions[2]==positions[3]


class DecisionViews:
    # These are display/read budgets. Backend route candidates are never changed.
    MAX_READS = 8
    LEAD_DEPTH = 3
    PREVIEWS = 5

    def __init__(self, read, register):
        self.read, self.register = read, register
        self.reads = 0

    def fetch(self, args):
        if self.reads >= self.MAX_READS:
            raise ViewLimit('已达本次组合展示读取预算，部分分支尚未展开。')
        self.reads += 1
        result = self.read('transit_route_combinations', args)
        if not result.get('ok'):
            raise ViewLimit('组合工具未完成：' + result['error']['code'] + '，部分分支尚未展开。')
        return result['data']

    def link(self, args, label, **context):
        return dict(label=label, token=self.register(dict(kind='combination', arguments=args, **context)))

    def detail_link(self, pid, row):
        return dict(label='查看原始路线 '+row['id'], token=self.register(
            dict(kind='detail', arguments=dict(plan_id=pid, route_id=row['id']))))

    def build(self, args, *, follow=True, widths=None):
        """Read a leading prefix and a few separate child witnesses; don't cross-product edges."""
        initial = self.fetch(args)
        data, active = initial, dict(args)
        trail, limits = [], []
        if follow:
            for _ in range(self.LEAD_DEPTH):
                choices = options(data)
                # Prefer the broadest supported prefix for display, not a new route ranking.
                if data['terminal'] or not choices or len({o['service'] for o in choices}) >= 3:
                    break
                # At an already-boarded frontier never silently choose a transfer.
                # Candidate multiplicity is not an arrival advantage or a reason to alight.
                continuing = [o for o in choices if o['action']=='continue']
                if data['onboard'] and not continuing:
                    break
                lead = max(continuing or choices, key=lambda o:o['count'])
                trail.extend(self.choice(o, active) for o in choices if o['branch']!=lead['branch'])
                next_args = dict(plan_id=args['plan_id'], origin=args['origin'], destination=args['destination'],
                                 selection=data['selection']+[lead['branch']])
                try:
                    next_data = self.fetch(next_args)
                except ViewLimit as exc:
                    limits.append(str(exc))
                    break
                data, active = next_data, next_args
        choices = [self.choice(o, active) for o in options(data)]
        examples={}
        if follow:
            preview_order = sorted(range(len(choices)), key=lambda i:(choices[i]['action']!='continue', -choices[i]['count']))
            for index in preview_order[:self.PREVIEWS]:
                choice = choices[index]
                child_args = self.arguments_for(active, data['selection']+[choice['branch']])
                try:
                    child = self.fetch(child_args)
                except ViewLimit as exc:
                    limits.append(str(exc))
                    break
                # The row is a complete, backend-filtered witness for THIS exact prefix only.
                if child['routes']:
                    examples[choice['branch']]=child['routes']
                    choice['next_frontier']=child['frontier']
                    choice['next_terminal']=child['terminal']
                    self.set_witness(choice,min(child['routes'],key=self.preview_order),child['selection'],args['plan_id'])
        self.compact_previews(choices,examples,data,args['plan_id'])
        # A group is an explicit backend assertion of the same ordered physical path.
        # Equal endpoint names alone are not evidence that intermediate stops agree.
        corridors = OrderedDict()
        for choice in choices:
            group = corridors.setdefault(choice['corridor_id'],dict(
                start=choice['start'],end=choice['end'],options=[],source_node_id=choice['corridor_id']))
            group['options'].append(choice)
        prefixes = [dict(start=n['start'],end=n['end'],service=service_name(n['service']),
                         action=n.get('action'),text=action_text(n.get('action')))
                    for n in data['nodes'] if n['kind']=='prefix']
        families = OrderedDict()
        for row in data['routes']:
            key = tuple(row['services'])
            family = families.setdefault(key, dict(services=' → '.join(service_name(s) for s in key) or '无需乘车', rows=[]))
            family['rows'].append(dict(route_id=row['id'], itinerary=itinerary(row), timing=timing(row),
                                       detail=self.detail_link(args['plan_id'],row)))
        pages = self.pagination(data, active, widths)
        if not data['search'].get('complete',False):
            limits.append('后端搜索有预算、范围或剪枝限制，未证明找到全部走法。')
        total_routes = data['reference_count']
        remaining = max(0,total_routes-len(data['routes']))
        unpreviewed = sum('witness' not in choice for choice in choices)
        if remaining:
            limits.append(f"当前路线页展示 {len(data['routes'])}/{total_routes} 条原始候选，另有 {remaining} 条未在本页展示。")
        if data['hidden_choices']:
            limits.append(f"当前分支页另有 {data['hidden_choices']} 个选择未在本页展示。")
        if data['hidden_nodes']:
            limits.append(f"当前图页另有 {data['hidden_nodes']} 个节点未在本页展示，前缀片段可能不完整。")
        if unpreviewed:
            limits.append(f'{unpreviewed} 个当前选择尚未预读完整走法，可点击展开。')
        if data['onboard'] and choices and all(c['action']=='transfer' for c in choices):
            limits.append('当前已读分支仅显示换车后续，尚未核验留在 '+service_name(data['onboard'])+
                          ' 上的完整走法；这不表示必须下车。')
        other_pairs = [self.link(dict(plan_id=args['plan_id'],origin=g['origin'],destination=g['destination']),
                                 g['origin_name']+' → '+g['destination_name'])
                       for g in initial.get('groups',[]) if (g['origin'],g['destination'])!=(args['origin'],args['destination'])]
        return dict(plan_id=args['plan_id'],origin=args['origin'],destination=args['destination'],
                    frontier=data['frontier'],onboard=data['onboard'],selection=data['selection'],
                    compatible_count=data['compatible_count'],terminal=data['terminal'],prefixes=prefixes,
                    choices=choices,corridors=list(corridors.values()),other_branches=trail,route_families=list(families.values()),
                    pages=pages,other_pairs=other_pairs,limits=list(dict.fromkeys(limits)),
                    search=data['search'],source_selection=initial['selection'],
                    primary_branches=[c['branch'] for c in sorted(choices,key=lambda c:(
                        c.get('same_downstream',False),not bool(c.get('witness')),
                        self.preview_order(c['witness']['row']) if c.get('witness') else (float('inf'),0,'')))
                        if not c.get('same_downstream')][:3])

    @staticmethod
    def preview_order(row):
        return row['estimated_total_minutes'],row['transfers'],row['id']

    def set_witness(self,choice,row,selection,pid):
        choice['witness']=dict(route_id=row['id'],selection=selection,itinerary=itinerary(row),
            chain=route_chain(row),timing=timing(row),row=row,detail=self.detail_link(pid,row))

    def compact_previews(self,choices,examples,data,pid):
        # Backward comparison of already-read complete references is presentation
        # folding, not a network search or removal of backend candidates.
        if data['onboard'] or data['frontier']['id']!=data['origin']:
            return
        direct_services={choice['service_id'] for choice in choices}
        for choice in choices:
            rows=examples.get(choice['branch'],[])
            if not rows:
                continue
            distinct,folded=[],[]
            for row in rows:
                alternatives=[other for branch,values in examples.items() if branch!=choice['branch']
                              for other in values if same_downstream_variant(row,other)]
                if alternatives:
                    folded.append((row,min(alternatives,key=self.preview_order)))
                else:
                    distinct.append(row)
            choice['folded_example_count']=len(folded)
            if distinct:
                new_connections=[row for row in distinct if len(row['legs'])==1 or
                                 row['legs'][1]['service_id'] not in direct_services]
                self.set_witness(choice,min(new_connections or distinct,key=self.preview_order),choice['selection'],pid)
                choice['different_preview']=bool(new_connections)
            elif folded:
                choice['same_downstream']=True
                row,shorter=min(folded,key=lambda pair:self.preview_order(pair[1]))
                choice['simpler_reference']=dict(route_id=shorter['id'],chain=route_chain(shorter),
                    service=service_name(shorter['legs'][0]['service_id']))
                self.set_witness(choice,row,choice['selection'],pid)

    @staticmethod
    def arguments_for(args, selection):
        return dict(plan_id=args['plan_id'],origin=args['origin'],destination=args['destination'],selection=selection)

    def choice(self, option, args):
        selection = args.get('selection',[])+[option['branch']]
        return dict(service=service_name(option['service']),service_id=option['service'],
                    corridor_id=option['corridor_id'],
                    branch=option['branch'],action=option['action'],action_text=action_text(option['action']),
                    start=option['start'],end=option['end'],count=option['count'],selection=selection,
                    expand=self.link(self.arguments_for(args,selection),'展开 '+service_name(option['service'])+' 的后续走法'))

    def pagination(self, data, args, widths):
        widths = dict(widths or {})
        links = []
        for field,total,size,label in [('choice_page',data['choice_count'],len(options(data)),'公交分支'),
                                       ('route_page',data['reference_count'],len(data['routes']),'原始路线')]:
            current = data[field]
            if current==0:
                widths[field]=size
            capacity=widths.get(field)
            if capacity and (current+1)*capacity < total:
                links.append(self.link(dict(args,**{field:current+1}),'下一页'+label,widths=widths,follow=False))
            if current:
                links.append(self.link(dict(args,**{field:current-1}),'上一页'+label,widths=widths,follow=False))
        if data['graph_page']+1 < data['graph_pages']:
            links.append(self.link(dict(args,graph_page=data['graph_page']+1),'下一页图节点',widths=widths,follow=False))
        if data['graph_page']:
            links.append(self.link(dict(args,graph_page=data['graph_page']-1),'上一页图节点',widths=widths,follow=False))
        return links


def decision_text(view):
    lines = [f"决策地点：{view['frontier']['name']}；此处前缀兼容 {view['compatible_count']} 条原始候选。"]
    if view['prefixes']:
        lines.append('当前候选共用的行程前段（不同服务间仍是换乘）：')
        lines.extend(f"{p['service']}：{p['start']['name']} → {p['end']['name']}；{p['text']}。" for p in view['prefixes'])
    if view['terminal']:
        lines.append('此前缀已到达终点；无需继续换乘。')
    for corridor in view['corridors']:
        services=' / '.join(c['service'] for c in corridor['options'])
        lines.append(f"同段选择 {services}：{corridor['start']['name']} → {corridor['end']['name']}。")
        if len(corridor['options'])>1:
            lines.append('这里只合并这一段乘车；各服务后续分别核验，不能交叉拼接。')
        for choice in corridor['options']:
            lines.append(f"{choice['service']}：{choice['action_text']}。")
            if choice.get('witness'):
                witness=choice['witness']
                lines.append(f"该服务的一条原始走法 {witness['route_id']}（不是要求照此换车）：{witness['itinerary']}。{witness['timing']}")
            else:
                lines.append('该服务的后续走法尚未展开。')
    lines.extend(view['limits'])
    return '\n'.join(lines)
