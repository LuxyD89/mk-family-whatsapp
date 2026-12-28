import json
import requests
import sqlite3
import pytest
import app
import intent_ai
from test_v47 import chat, groq

START = "Привет! Нас пятеро, бюджет 15 тысяч тенге. Хотим неострые блюда из курицы. Предложи разнообразный и максимально бюджетный набор, объясни разницу."
ADD = "Беру второй вариант. Добавь каждому по айрану, кроме одного человека. Покажи итоговую корзину и остаток бюджета."
LONG = "Слушай, двое передумали есть бульон, замени им на чикен пилав. Остальные блюда и напитки не трогай. Мы всё ещё укладываемся в бюджет?"
FULL = "Замени 2 порции блюда «Куриный бульон с лапшой и яйцом» на 2 порции блюда «Чикен пилав». Оставь 4 айрана."
BEFORE = {"MK035": 5, "MK044": 4}
AFTER = {"MK035": 3, "MK008": 2, "MK044": 4}


def prepare(chat):
    a = chat(START)
    assert "6 450" in a, a
    a = chat(ADD)
    assert "9 210" in a and chat.state()["cart"] == BEFORE, a


@pytest.mark.parametrize("msg", [LONG, FULL])
def test_examples(chat, msg):
    prepare(chat)
    a = chat(msg)
    assert chat.state()["cart"] == AFTER, a
    assert "12 610" in a and "2 390" in a and chat.state()["n"] == 5


@pytest.mark.parametrize(
    "msg",
    [
        "Замени две порции бульона на две порции чикен пилава. Напитки не трогай.",
        "Замени 2 блюда «Куриный бульон с лапшой и яйцом» на 2 блюда «Чикен пилав».",
        "Поменяй 2 бульона на 2 чикен пилава. Остальные позиции оставь как есть.",
        "Замени 2 бульона на чикен пилав, оставь четыре айрана как есть",
        "Замени 2 бульона на чикен пилав. Все остальные блюда не меняй.",
        'Замени 2 порции "бульона" на 2 порции "чикен пилава".',
        "Оставь 4 айрана. Замени два бульона на чикен пилав.",
        "Екі бульонды чикен пилавқа ауыстыр. Сусындарды өзгертпе.",
    ],
)
def test_variants(chat, msg):
    prepare(chat)
    a = chat(msg)
    assert chat.state()["cart"] == AFTER, a


@pytest.mark.parametrize(
    "msg",
    [
        FULL.replace("4 айрана", "5 айранов"),
        FULL.replace("4 айрана", "2 бульона"),
        FULL.replace("4 айрана", "4 лимонада"),
        LONG.replace("пилав", "пилав и добавь колу"),
        LONG.replace("замени", "не замени"),
        "Замени два бульона на чикен пилав, не меняй корзину",
        "Замени два бульона на чикен пилав. Оставь 4 айрана и убери один бульон.",
        "Замени два бульона на чикен пилав. Оставь 5 бульонов.",
        "Замени два бульона на чикен пилав. Оставь 4 айрана. И подтверди заказ.",
    ],
)
def test_guard(chat, msg):
    prepare(chat)
    before = chat.state()
    a = chat(msg)
    assert chat.state()["cart"] == BEFORE and chat.state()["step"] == before["step"], a
    assert "Обед с дурумом" not in a


@pytest.mark.parametrize("msg", [LONG, FULL, FULL.replace("«", "“").replace("»", "”")])
def test_model(chat, monkeypatch, msg):
    prepare(chat)
    groq(monkeypatch)
    calls = []

    def post(url, **kw):
        calls.append(kw["json"])
        r = requests.Response()
        r.status_code = 200
        obj = {"source": "MK035", "target": "MK008", "quantity": 2}
        r._content = json.dumps(
            {
                "choices": [
                    {"finish_reason": "stop", "message": {"content": json.dumps(obj)}}
                ]
            }
        ).encode()
        return r

    monkeypatch.setattr(requests, "post", post)
    a = chat(msg)
    info = chat.client.get("/health/ai").json()
    assert (
        info["last_plan"] == "matched_replacement"
        and len(calls) == 1
        and info["last_route"] == "model"
    ), info
    assert chat.state()["cart"] == AFTER, a
    chat("Мой телефон «77001234567»")
    info = chat.client.get("/health/ai").json()
    assert (
        info["last_route"] == "local"
        and info["last_plan"] == "skipped"
        and len(calls) == 1
    )


def test_operator(chat):
    prepare(chat)
    for msg in [
        FULL,
        "Доставка",
        "По городу",
        "Тестовая 7",
        "Подходит",
        "Kaspi",
        "Подтверждаю",
    ]:
        a = chat(msg)
    assert "12 610" in a, a
    with sqlite3.connect(app.db) as db:
        (row,) = db.execute("select body from operations").fetchall()
        order = json.loads(row[0])
        assert order["cart"] == AFTER and order["amount"] == 12610 and order["fee"] == 0


@pytest.mark.parametrize("msg", [LONG, FULL])
def test_whatsapp(chat, monkeypatch, msg):
    monkeypatch.setenv("SESSION_SECRET", "test" * 12)
    monkeypatch.setenv("VONAGE_WHATSAPP_FROM", "15550000001")
    sent = []
    monkeypatch.setattr(app, "send_text", lambda phone, response: sent.append(response))
    for i, m in enumerate([START, ADD, msg, "Корзина"]):
        data = {
            "channel": "whatsapp",
            "message_type": "text",
            "text": m,
            "message_uuid": str(i),
            "to": "15550000001",
            "from": "15550000002",
        }
        app.v_send(data)
        app.v_send(data)
    assert len(sent) == 4 and "12 610" in sent[-1] and "2 390" in sent[-2], sent
    assert chat.state()["cart"] == AFTER


@pytest.mark.parametrize("msg", [FULL, LONG])
def test_unavailable(chat, msg):
    prepare(chat)
    with sqlite3.connect(app.db) as db:
        db.execute("insert into prices values(?,?,?)", ("MK008", 2990, 0))
    a = chat(msg)
    assert "Обед с дурумом" not in a and chat.state()["cart"] == BEFORE, a


def test_non_mutating_preview(chat):
    prepare(chat)
    a = chat(
        "А если заменить 2 порции блюда «Бульон» на 2 порции блюда «Чикен пилав»? Оставь 4 айрана."
    )
    assert "12 610" in a and chat.state()["cart"] == BEFORE, a
