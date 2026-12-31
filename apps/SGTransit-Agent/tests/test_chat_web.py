import http.client
import json
import threading

from agent.web import make_server
from agent.chat import Chat
from test_chat import Script, final, NOW, tool


def test_loopback_chat_requires_consent_origin_and_csrf():
    chat=Chat(client=Script([final({'kind':'clarify','field':'origin'})]),now=lambda:NOW)
    server=make_server(0,chat)
    worker=threading.Thread(target=server.serve_forever,daemon=True)
    worker.start()
    def request(path, body=None, headers=None):
        conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
        try:
            conn.request('POST' if body is not None else 'GET',path,json.dumps(body) if body is not None else None,headers or {})
            res=conn.getresponse()
            return res.status,dict(res.getheaders()),res.read()
        finally:
            conn.close()
    try:
        code,headers,raw=request('/')
        assert code==200 and 'frame-ancestors' in headers['Content-Security-Policy']
        assert request('/api/config',headers={'Host':'evil.invalid'})[0]==403
        config=json.loads(request('/api/config')[2])
        auth={'Origin':f'http://127.0.0.1:{server.server_port}','Content-Type':'application/json','X-CSRF-Token':config['csrf']}
        assert request('/api/chat',{'text':'回家'},auth)[0]==400
        assert request('/api/chat',{'text':'回家','consent':True},{**auth,'Origin':'https://evil.invalid'})[0]==403
        code,_,raw=request('/api/chat',{'text':'回家','consent':True},auth)
        assert code==200 and json.loads(raw)['field']=='origin'
        assert len(chat.history)==2
        assert request('/api/reset',{},auth)[0]==200 and not chat.history
        assert request('/../.env')[0]==404
        assert request('/api/action',{'token':'invented'},{**auth,'Origin':'https://evil.invalid'})[0]==403
        action_result=json.loads(request('/api/action',{'token':'invented'},auth)[2])
        assert not action_result['ok'] and action_result['error']['code']=='action_expired'
    finally:
        server.shutdown()
        server.server_close()
        worker.join(5)


def test_stop_action_checks_consent_and_selected_generation_before_model():
    chat=Chat(client=Script([tool('transit_find_stops',dict(network='city',text='Hillford')),
                            final(dict(kind='stop_candidates',field='origin',call_ids=['E1'])),
                            final(dict(kind='clarify',field='destination'))]),now=lambda:NOW)
    offered=chat.ask('从 Hillford 出发')
    assert offered['ok'] and len(offered['candidates'])<=3
    assert {'42189','42181'} <= {s['id'] for s in offered['candidates']}
    assert any(s.get('distance_m') is not None for s in offered['candidates'])
    token=offered['candidates'][0]['action_token']
    model_calls=len(chat.client.requests)
    assert chat.act(token)['error']['code']=='consent_required'
    assert len(chat.client.requests)==model_calls and not chat.confirmed_stops
    selected=chat.act(token,consent=True)
    assert selected['ok'] and selected['field']=='destination'
    assert chat.act(token,consent=True)['error']['code']=='action_expired'
    chat.reset()
    assert chat.act(token,consent=True)['error']['code']=='action_expired'
