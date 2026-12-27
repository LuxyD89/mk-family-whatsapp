from unittest.mock import Mock
from fastapi.testclient import TestClient
import app, secrets

def test_vonage(monkeypatch):
    token=secrets.token_hex(32)
    for k,v in dict(VONAGE_API_KEY='test',VONAGE_API_SECRET='test',SESSION_SECRET='test',VONAGE_WHATSAPP_FROM='10000000000',VONAGE_WEBHOOK_TOKEN=token).items():
        monkeypatch.setenv(k,v)
    client=TestClient(app.app)
    post=Mock(return_value=Mock(status_code=202))
    monkeypatch.setattr(app.requests,'post',post)
    path='/vonage/'+token+'/'
    data={'channel':'whatsapp','message_type':'text','from':'10000000001','to':'10000000000','message_uuid':secrets.token_hex(),'text':'Привет'}
    assert client.get('/health/vonage').json()['configured']
    assert client.post('/vonage/wrong/inbound',json=data).status_code==403
    assert client.post(path+'status',json={'status':'delivered'}).status_code==200
    assert client.post(path+'inbound',json={**data,'to':'10000000002'}).status_code==200
    assert not post.called
    for _ in range(2):
        assert client.post(path+'inbound',json=data).status_code==200
    assert post.call_count==1
    sent=post.call_args.kwargs['json']
    assert sent['to']==data['from'] and 'MK Family' in sent['text']
    assert post.call_args.args[0]=='https://messages-sandbox.nexmo.com/v1/messages'
