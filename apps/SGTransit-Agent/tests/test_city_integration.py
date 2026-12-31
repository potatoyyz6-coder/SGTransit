from datetime import datetime
from agent.chat import Chat
from sg_transit.api import SGT
from test_chat import Script, tool, detail, routes


def test_city_chat_uses_real_backend_and_public_service_numbers():
    query = dict(network='city', origins=[{'stop':'42189'}], destinations=[{'stop':'16159'}],
                 departure_time='2026-10-31T10:00:00+08:00')
    chat = Chat(client=Script([tool('transit_plan', query), detail, routes]),
                now=lambda: datetime(2026, 10, 30, 10, tzinfo=SGT))
    result = chat.ask('明天十点从 The Hillford 到 Coll of Design & Engrg')
    assert result['ok'] and result['routes'][0]['origin'] == '42189'
    assert '-D1' not in result['text'] and '-D2' not in result['text']
    assert '模型' in result['text'] and result['query']['network'] == 'city'
