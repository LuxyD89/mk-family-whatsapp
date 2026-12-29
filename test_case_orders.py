"""Jury prompts go through the same HTTP and WhatsApp adapters as real orders."""

import sqlite3
import pytest
import app, bot
from test_v47 import chat, groq

MIXED = "Плов из Afsona и торт из NAN"
LOW = "Накорми троих на 500 тг"


def check_mixed(answer):
    assert (
        "Один заказ" in answer and "Торт из NAN" in answer and "не добавлен" in answer
    )
    assert "Плов" in answer and "3 390" in answer and "Компот" not in answer


def check_low(answer):
    assert answer.startswith("На 500 ₸ накормить троих не получится."), answer
    assert "3 × 990 ₸ = 2 970 ₸" in answer and "не хватает 2 470 ₸" in answer
    assert (
        "подходящих блюд за эту" not in answer.lower()
        and "Увеличить бюджет до 2 970" in answer
    )


@pytest.mark.parametrize("suffix", ["NAN", "nan", "НАН", "NAN Cakes&Bakes"])
def test_names(chat, monkeypatch, suffix):
    calls = groq(monkeypatch)
    check_mixed(chat(MIXED.replace("NAN", suffix)))
    d = chat.state()
    assert not calls and d["cart"] == {"MK302": 1} and not d.get("offer")
    assert d["step"] == "mode"
    receipt = chat("Покажи корзину")
    assert "Плов" in receipt and "3 390" in receipt and "торт" not in receipt.lower()


@pytest.mark.parametrize(
    "msg",
    [
        "Торт из NAN и плов из Afsona",
        "Плов из Afsona и торт из NAN, бюджет на всё 500",
        "Плов из Afsona и торт из NAN без молока",
        "Плов из Afsona и торт из NAN и пицца из Friday",
    ],
)
def test_no_arbitrary_split(chat, msg):
    a = chat(msg)
    assert "NAN" in a and "AFSONA" in a and not chat.state().get("cart"), a


def test_family_brand(chat):
    assert bot.restaurant_ids("Afsona Family") == [5]
    assert bot.restaurant_ids("Afsona и Afsona Family") == [4, 5]
    assert bot.restaurant_ids("Нужен банановый торт") == []
    assert bot.restaurant_ids("Afsona палау мен нан керек") == [4]


@pytest.mark.parametrize("msg", [MIXED, "Добавь торт из NAN"])
def test_cart(chat, msg):
    chat("Плов из Afsona")
    before = chat.state()
    a = chat(msg)
    assert "NAN" in a and chat.state() == before, a


def test_risk(chat):
    a = chat(MIXED + ". Есть аллергия на арахис.")
    assert (
        chat.state().get("blocked") and "оператор" in a and not chat.state().get("cart")
    )


@pytest.mark.parametrize("ai", [False, True])
def test_price(chat, ai, monkeypatch):
    if ai:
        groq(monkeypatch)
    check_low(chat(LOW))
    assert (
        chat.state()["budget"] == 500
        and chat.state()["step"] == "limit"
        and not chat.state().get("approved")
    )
    check_low(chat("Покажи корзину"))
    a = chat("Да")
    d = chat.state()
    assert d["budget"] == 2970 and d["step"] == "mode" and "Сок" not in a, a
    assert bot.total(d["cart"]) == 2970


def test_refuse(chat):
    chat(LOW)
    chat("Нет")
    assert not chat.state().get("cart")
    with sqlite3.connect(app.db) as c:
        assert not c.execute("select * from operations").fetchall()


@pytest.mark.parametrize("budget", [990, 2100, 2969, 2970, 3100])
def test_boundary(chat, budget):
    a = chat(f"Нас трое, бюджет {budget} тенге")
    d = chat.state()
    assert d["n"] == 3 and d["budget"] == budget
    if budget < 2970:
        assert (
            a.startswith("На ")
            and "не получится" in a.splitlines()[0]
            and bot.cash(2970 - budget) in a
            and d["step"] == "limit"
        ), a
    else:
        assert bot.total(d["cart"]) <= budget and d["step"] != "limit", a


def test_price_changed(chat):
    chat(LOW)
    with sqlite3.connect(app.db) as db:
        db.execute("insert into prices values ('MK084',1000,1)")
    a = chat("Да")
    assert "Цена изменилась" in a and "3 000" in a and chat.state()["budget"] == 500, a


def test_kz(chat):
    a = chat("Біз үш адамбыз, бюджет 500 теңге, тамақ керек")
    assert "жетпейді" in a and "2 970" in a and "не хватает" not in a, a


def test_out_of_stock(chat):
    with sqlite3.connect(app.db) as db:
        db.execute("insert into prices values ('MK084',990,0)")
    a = chat(LOW)
    assert not chat.state().get("cart")
    assert "Онигири с курицей WP" not in a and "MK084" not in chat.state()["quote_cart"]
    assert bot.cash(bot.total(chat.state()["quote_cart"])) in a


def test_whatsapp(chat, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "test" * 12)
    monkeypatch.setenv("VONAGE_WHATSAPP_FROM", "15550000001")
    received = []
    monkeypatch.setattr(app, "send_text", lambda phone, text: received.append(text))
    for i, m in enumerate([MIXED, LOW]):
        payload = dict(
            channel="whatsapp",
            message_type="text",
            text=m,
            message_uuid=str(i),
            to="15550000001",
            **{"from": f"1555000000{i+2}"},
        )
        app.v_send(payload)
        app.v_send(payload)
    assert len(received) == 2
    check_mixed(received[0])
    check_low(received[1])
