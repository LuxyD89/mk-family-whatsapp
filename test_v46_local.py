from datetime import datetime
import bot, dialogue
from copy import deepcopy
DT=datetime(2026,12,27,13,10)
def send(d,m): return dialogue.route(d,m,DT) or bot.reply(d,m,DT)
def setup():
 d={}; send(d,'Нас четверо, бюджет 15000 тенге, хотим сытно поесть, курицу без острого'); send(d,'А можно подешевле, чтобы все наелись?'); send(d,'Кстати, нас теперь пятеро, бюджет тот же.'); send(d,'Добавь по одному айрану каждому и посчитай итоговую сумму.'); return d
MSG='Нет, лучше возьми тот дешёвый набор, который ты предлагал, и добавь пять айранов. Сколько останется от бюджета?'
def test_compound():
 d=setup(); a=send(d,MSG); assert '11 400' in a and '3 600' in a; assert bot.total(d['cart'])==11400
 def check(): return send(d,'Покажи мою текущую корзину и остаток бюджета.')
 assert '3 600' in check()
def test_stale():
 d=setup(); d['budget']=10000; old=deepcopy(d['cart']); send(d,MSG); assert d['cart']==old
 def check(): return send(d,'Покажи мою текущую корзину и остаток бюджета.')
 assert 'Сверх бюджета' in check()
def test_allergy():
 d=setup(); old=deepcopy(d['cart']); a=send(d,'У меня аллергия на кунжут. Покажи корзину.'); assert d['blocked'] and d['cart']==old and '12 150' in a
 assert d['cart']==old
