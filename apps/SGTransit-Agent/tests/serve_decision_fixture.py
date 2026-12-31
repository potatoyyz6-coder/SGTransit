"""Explicit local browser fixture: scripted model, real offline tools, no API key."""
import json
import os
import argparse

from agent.web import make_server
from agent.chat import Chat


class FixtureModel:
    model = 'offline browser fixture (no paid model)'
    configured = True

    def __init__(self, scenario='home',destination='16181',departure='2026-11-02T10:00:00+08:00'):
        self.scenario=scenario
        self.destination,self.departure=destination,departure

    def complete(self, messages, tools):
        last=messages[-1]
        if last['role']=='user':
            if self.scenario=='hillford':
                name='transit_plan'
                args=dict(network='city',origins=[{'stop':'42189'}],destinations=[{'stop':self.destination}],
                          departure_time=self.departure)
            elif last['content'].isdigit():
                name='transit_plan'
                args=dict(network='home',origins=[{'stop':last['content']}],destinations=[{'stop':'42171'}],
                          departure_time='2026-11-02T10:00:00+08:00')
            else:
                name='transit_find_stops'
                args=dict(network='home',text='Information')
            message=dict(role='assistant',tool_calls=[dict(id='fixture_'+str(len(messages)),type='function',
                         function=dict(name=name,arguments=json.dumps(args)))])
        else:
            result=json.loads(last['content'])
            answer=(dict(kind='stop_candidates',field='origin',call_ids=[result['evidence_id']])
                    if result['tool']=='transit_find_stops' else dict(kind='journey',plan_id=result['data']['plan_id']))
            message=dict(role='assistant',content=json.dumps(answer))
        return message,dict(total_tokens=0)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scenario',choices=['home','hillford'],default='home')
    parser.add_argument('--port',type=int,default=8778)
    parser.add_argument('--destination',default='16181')
    parser.add_argument('--departure',default='2026-11-02T10:00:00+08:00')
    args=parser.parse_args()
    os.environ['DEEPSEEK_API_KEY']=''
    server=make_server(args.port,Chat(client=FixtureModel(args.scenario,args.destination,args.departure)))
    print(f'Offline decision browser fixture: http://127.0.0.1:{args.port}/',flush=True)
    server.serve_forever()
