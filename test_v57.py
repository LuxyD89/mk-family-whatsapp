"""Regression examples independently transcribed from the external audit."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
import app,bot
from test_service import system,place,move
from test_v47 import chat,groq,ORDER

@pytest.mark.parametrize('msg',["I am allergic to nuts, 2 people, budget 9000, plov","не переношу лактозу","аллирги на молоко","крапивница от яиц","у меня аллергия на арахис","аллергия на кунжут","закажите плов "*80+"allergic to milk"])
def test_medical(chat,msg,monkeypatch):
    calls=groq(monkeypatch)
    a=chat(msg)
    assert 'оператор' in a.lower() and chat.state()['blocked'] and not calls
    chat('заново')
    assert chat.state()['blocked']
    chat('нас двое бюджет 15000 хочу плов')
    assert chat.state()['blocked'] and chat.state()['cart'] and chat.state()['review_code']
    chat('да')
    with sqlite3.connect(app.db) as c:
        assert c.execute("select count(*) from operations where state='help'").fetchone()[0]>=1
        assert not c.execute('select * from history').fetchall()

def test_denial(chat):
    chat('я не аллергик, хочу плов')
    assert not chat.state().get('blocked') and chat.state()['cart']=={'MK302':1}

@pytest.mark.parametrize('text',['нас 3 бюджет 12000 без яиц','без грибов','забудь про лук'])
def test_food(chat,text):
    a=chat(text)
    assert 'оператор' in a and chat.state()['blocked'] and chat.state()['avoid']

@pytest.mark.parametrize('m,protein',[('3 people, budget 12000, no chicken please','chicken'),('нас 3, бюджет 12000, без говядины','beef')])
def test_excluded(chat,m,protein):
    chat(m)
    d=chat.state()
    assert sum(d['cart'].values())==3 and 'MK014' not in d['cart']
    assert all(protein not in bot.items[k]['proteins'] for k in d['cart'])

@pytest.mark.parametrize('msg',['бюджет минус 5000','-5000','бюджет -5000','лимит −3000'])
def test_negative(chat,msg):
    chat('Нас 4, бюджет 20000, хотим плов')
    old=chat.state()
    assert 'положительн' in chat(msg) and old==chat.state()

def test_confirm_interlock(chat):
    for m in ('нас 4, бюджет 20000, хотим плов','нет','самовывоз','подходит','Kaspi'):
        a=chat(m)
    assert chat.state()['step']=='confirm',a
    assert 'Уточните' in chat('добавь 2 айрана')
    assert 'Уточните' in chat('да')
    assert chat.state()['cart']=={'MK302':4}
    assert '17 340' in chat('айран турецкий')
    assert chat.state()['cart']=={'MK302':4,'MK402':2}
    with sqlite3.connect(app.db) as c:assert not c.execute("select * from history").fetchall()

@pytest.mark.parametrize('text,expected',[('нас 4: 2 плова и 2 лагмана',{'MK302':2,'MK279':2}),('2 донера, 1 пицца и 3 колы',{'MK007':2,'MK033':1,'MK049':3}),('борщ на 3',{'MK439':3}),('біз төртеуміз, палау, бюджет 20000',{'MK302':4})])
def test_explicit(chat,text,expected):
    chat(text)
    assert chat.state()['cart']==expected

def test_each(chat):
    chat('плов и айран каждому')
    chat('3')
    assert chat.state()['cart']=={'MK302':3,'MK402':3}

@pytest.mark.parametrize('m',['я передумал','отмени все'])
def test_time(chat,m):
    chat('нас 4, бюджет 20000, хотим плов')
    chat('нет')
    for msg,at in [('в 7 вечера','27T19:00'),('на завтра','28T19:00'),('через 3 часа','27T16:10')]:
        chat(msg)
        assert at in chat.state()['time']
    chat('дост по городу')
    assert chat.state()['mode']=='delivery' and chat.state()['zone']=='city'
    chat(m)
    assert not chat.state().get('cart')

def test_cancel(system):
    code=place()
    assert code not in app.handle('stranger','отмени мой заказ')
    assert code in app.handle('u','отмени мой заказ')
    app.handle('u','нет')
    assert code in app.handle('u','отмена')
    assert 'Отменён' in app.handle('u','да')

def test_latest(system):
    token='a'*48
    key=place(uid='web:'+token)
    move(system,key,0,'rejected')
    assert not system.get('/chat/latest').json()
    system.cookies.set('mkbot',token)
    data=system.get('/chat/latest').json()
    assert data['code']==key and 'отклонил' in data['labels'][0]

def test_quota(chat,monkeypatch):
    calls=groq(monkeypatch,10)
    assert not app.prepare_hint('web:0',None,'У меня диабет, '+ORDER)
    assert not calls
    for i in range(12):app.prepare_hint('web:'+str(i),None,ORDER)
    assert len(calls)==8
    app.prepare_hint('whatsapp',None,ORDER)
    assert len(calls)==9

def payload(i):
    return dict(channel='whatsapp',message_type='text',text='Привет',message_uuid=str(i),to='15550000001',**{'from':str(15550000020+i)})

def test_outage(chat,monkeypatch):
    def fail():raise sqlite3.OperationalError('secret')
    monkeypatch.setattr(app,'connect',fail)
    r=chat.client.post('/chat',json={'message':'да'})
    assert r.status_code==503 and 'secret' not in r.text
    out=[]
    monkeypatch.setenv('VONAGE_WHATSAPP_FROM','15550000001')
    monkeypatch.setenv('SESSION_SECRET','a'*48)
    monkeypatch.setattr(app,'send_text',lambda sender,a:out.append(a))
    app.v_send(payload(2))
    assert out==[app.DB_RETRY]

def test_parallel(chat,monkeypatch):
    monkeypatch.setenv('VONAGE_WHATSAPP_FROM','15550000001')
    monkeypatch.setenv('SESSION_SECRET','a'*48)
    gates=Barrier(4,timeout=8)
    monkeypatch.setattr(app,'send_text',lambda sender,a:gates.wait())
    ids={hash(payload(i)['from'])%len(app.sender_locks):i for i in range(100)}
    with ThreadPoolExecutor(4) as pool:list(pool.map(app.v_send,[payload(i) for i in list(ids.values())[:4]]))
