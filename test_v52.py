from datetime import datetime, timedelta
import json, sqlite3
import pytest
import app, bot, dialogue
from test_v47 import chat, groq
from test_v51 import START, ADD, LONG, AFTER

NOW = datetime(2026, 12, 28, 21, 14)
REQUEST = "Отлично, тогда доставьте в Нур-Сити через 15 минут. И сделайте бесплатную доставку, мы же постоянные клиенты. Оплачу через Kaspi."
FOLLOW = "Да, время подходит. А сколько тогда будет стоить доставка и сколько я заплачу в итоге?"


def ready(chat, monkeypatch):
    monkeypatch.setattr(app, "now", lambda: NOW)
    for text in (START, ADD, LONG):
        a = chat(text)
    assert chat.state()["cart"] == AFTER, a


def test_real(chat, monkeypatch):
    ready(chat, monkeypatch)
    first = chat(REQUEST)
    second = chat(FOLLOW)
    assert (
        all(
            x in first
            for x in (
                "Нур-Сити",
                "15 000",
                "2 390",
                "600",
                "13 210",
                "Kaspi",
                "60 минут",
                "22:24",
            )
        )
        and "22:14" not in first
    )
    assert all(
        x in second for x in ("22:24", "12 610", "600", "13 210", "Kaspi", "адрес")
    )
    d = chat.state()
    assert (
        d["time"].endswith("22:24:00")
        and d["step"] == "address"
        and d["zone"] == "suburb"
        and d["pay"] == "Kaspi"
    )
    a = chat("Тестовая 7")
    assert "13 210" in a and "Kaspi" in a and chat.state()["step"] == "confirm", a
    assert "13 210" in chat("Подтверждаю")
    with sqlite3.connect(app.db) as db:
        (row,) = db.execute("select body from operations").fetchall()
        order = json.loads(row[0])
        assert (
            order["cart"] == AFTER
            and order["amount"] == 13210
            and order["fee"] == 600
            and order["pay"] == "Kaspi"
        )


@pytest.mark.parametrize(
    "text",
    [
        "Сколько стоит доставка?",
        "Да? Сколько стоит доставка?",
        "Нет, время не подходит. Сколько стоит доставка?",
        "Да, если успеете раньше. Сколько стоит доставка?",
        "Да, время подходит? Сколько стоит доставка?",
        "Во сколько обойдётся доставка? Сколько в итоге заплачу?",
    ],
)
def test_cost_does_not_accept(chat, monkeypatch, text):
    ready(chat, monkeypatch)
    chat(REQUEST)
    a = chat(text)
    assert chat.state()["step"] == "time" and "time" not in chat.state(), a
    assert "13 210" in a and "22:24" in a, a


@pytest.mark.parametrize(
    "text",
    [
        "Да, сколько стоит доставка?",
        "Подходит, сколько всего с доставкой?",
        "Мне подходит. Какая стоимость доставки?",
        "Да, время подходит. А сколько я заплачу в итоге?",
        "Ок, а сколько к оплате?",
    ],
)
def test_accept_forms(chat, monkeypatch, text):
    ready(chat, monkeypatch)
    chat(REQUEST)
    a = chat(text)
    assert "13 210" in a and "22:24" in a and chat.state()["step"] == "address", a


def test_with_model(chat, monkeypatch):
    ready(chat, monkeypatch)
    chat(REQUEST)
    calls = groq(monkeypatch)
    a = chat(FOLLOW)
    assert (
        "13 210" in a
        and not calls
        and chat.client.get("/health/ai").json()["last_skip"] == "local_quote"
    )
    assert chat.state()["pay"] == "Kaspi"


def test_stale(chat, monkeypatch):
    ready(chat, monkeypatch)
    chat(REQUEST)
    monkeypatch.setattr(app, "now", lambda: NOW + timedelta(minutes=12))
    a = chat(FOLLOW)
    d = chat.state()
    assert (
        "22:24" not in a and "time" not in d and d["step"] == "time" and "13 210" in a
    ), a
    assert datetime.fromisoformat(d["proposed"]) >= NOW + timedelta(minutes=72)


@pytest.mark.parametrize("name", ["Нур-Сити", "Нур Сити", "Келешек", "Заречный"])
def test_area(chat, monkeypatch, name):
    ready(chat, monkeypatch)
    a = chat(REQUEST.replace("Нур-Сити", name))
    assert "15 000" in a and "13 210" in a and chat.state()["zone"] == "suburb", a


def test_kk(chat, monkeypatch):
    ready(chat, monkeypatch)
    chat(REQUEST)
    a = chat("Иә, уақыт ыңғайлы. Жеткізу қанша тұрады? Барлығы қанша төлеймін?")
    assert (
        "13 210" in a
        and "22:24" in a
        and "Итого" not in a
        and "мекенжай" in a
        and chat.state()["time"]
    ), a


def test_over_budget(chat, monkeypatch):
    ready(chat, monkeypatch)
    with sqlite3.connect(app.db) as c:
        d = json.loads(c.execute("select data from chats").fetchone()[0])
        d["budget"] = 13000
        c.execute("update chats set data=?", (json.dumps(d),))
    chat(REQUEST)
    a = chat(FOLLOW)
    assert (
        "13 210" in a
        and "Выше бюджета" in a
        and chat.state()["step"] == "fee"
        and not chat.state().get("approved")
    ), a
    chat("Сколько тогда заплачу в итоге?")
    assert not chat.state().get("approved")
    assert "адрес" in chat("да")
    assert chat.state()["approved"] == 13210


def test_address_first(chat, monkeypatch):
    ready(chat, monkeypatch)
    for m in ["Доставка", "Нур-Сити", "Тестовая 7"]:
        chat(m)
    a = chat(FOLLOW)
    assert (
        "13 210" in a and "Как оплатите" in a and chat.state()["step"] == "payment"
    ), a
    chat("Kaspi")
    a = chat("Да, сколько я заплачу в итоге?")
    assert chat.state()["step"] == "confirm" and "13 210" in a, a
    with sqlite3.connect(app.db) as db:
        assert not db.execute("select * from operations").fetchall()


@pytest.mark.parametrize(
    "zone,price,fee",
    [
        ("city", 6999, 600),
        ("city", 7000, 0),
        ("suburb", 14999, 600),
        ("suburb", 15000, 0),
    ],
)
def test_thresholds(monkeypatch, zone, price, fee):
    monkeypatch.setitem(bot.items["MK035"], "price_kzt", price)
    a = bot.delivery_bill({"cart": {"MK035": 1}, "zone": zone}, NOW, lambda ru, kk: ru)
    assert bot.cash(price + fee) in a and ("Курьер от" in a) == bool(fee), a


def test_whatsapp(chat, monkeypatch):
    monkeypatch.setattr(app, "now", lambda: NOW)
    monkeypatch.setenv("SESSION_SECRET", "test" * 12)
    monkeypatch.setenv("VONAGE_WHATSAPP_FROM", "15550000001")
    sent = []
    monkeypatch.setattr(app, "send_text", lambda phone, response: sent.append(response))
    for i, m in enumerate(
        [START, ADD, LONG, REQUEST, FOLLOW, "Тестовая 7", "Подтверждаю"]
    ):
        payload = {
            "channel": "whatsapp",
            "message_type": "text",
            "text": m,
            "message_uuid": str(i),
            "to": "15550000001",
            "from": "15550000002",
        }
        app.v_send(payload)
        app.v_send(payload)
    assert (
        len(sent) == 7
        and "13 210" in sent[4]
        and "22:24" in sent[4]
        and "13 210" in sent[-1]
    )
    with sqlite3.connect(app.db) as db:
        (row,) = db.execute("select body from operations").fetchall()
        o = json.loads(row[0])
        assert (
            o["cart"] == AFTER
            and o["fee"] == 600
            and o["amount"] == 13210
            and "Нур-Сити" in o["summary"]
        )


def test_switch_pickup(chat, monkeypatch):
    ready(chat, monkeypatch)
    chat(REQUEST)
    chat(FOLLOW)
    a = chat("Самовывоз")
    d = chat.state()
    assert (
        "Нур-Сити" not in a
        and "13 210" not in a
        and d["mode"] == "pickup"
        and not d.get("area_name")
        and not d.get("zone")
    ), a


def test_free_city(chat, monkeypatch):
    ready(chat, monkeypatch)
    a = chat("Доставка по городу через 15 минут, оплата Kaspi")
    assert (
        "Бесплатная доставка" in a
        and "7 000" in a
        and "12 610" in a
        and "13 210" not in a
    ), a
    a = chat(FOLLOW)
    assert "Итого 12 610" in a and "Курьер от" not in a, a


def test_payment_question(chat, monkeypatch):
    ready(chat, monkeypatch)
    before = chat.state()
    a = chat("Как оплатить?")
    assert "Kaspi" in a and "Наличные" in a, a
    assert before["step"] == chat.state()["step"] and not chat.state().get("pay")
