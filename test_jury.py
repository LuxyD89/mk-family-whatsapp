import pytest
from datetime import datetime, timedelta
import bot, app, sqlite3, json, secrets
from menu import quote

T = datetime(2026, 12, 27, 13, 12)


@pytest.fixture
def chat(monkeypatch):
    monkeypatch.setattr(app, "now", lambda: T)
    key = secrets.token_hex(16)

    def send(text):
        return app.handle(key, text)

    def state():
        with sqlite3.connect(app.db) as c:
            return json.loads(
                c.execute("SELECT data FROM chats WHERE sid=?", (key,)).fetchone()[0]
            )

    send.state = state
    return send


@pytest.mark.parametrize("name", ["Марс 999", "Нептун 888", "Звезда 777"])
def test_missing(chat, name):
    result = chat(f"Хочу поесть в ресторане {name}, нас двое, бюджет 8 000 ₸")
    d = chat.state()
    assert "ресторана в сети нет" in result and d["budget"] == 8000
    assert bot.total(d["cart"]) <= 8000
    assert all(bot.items[k]["restaurant"] == bot.names[d["r"]] for k in d["cart"])
    assert bot.names[d["r"]] in chat("Почему этот ресторан?")


@pytest.mark.parametrize(
    "msg", ["ащы болмасын", "Ащы емес", "ащы керек емес", "без острого"]
)
def test_context(chat, msg):
    for m in ["тамак керек", "еки адамга", "бюджет 7000 тенге", msg]:
        chat(m)
    d = chat.state()
    assert d["n"] == 2 and d["budget"] == 7000 and d["mild"]
    assert all(bot.items[k]["spiciness"] == "неострое" for k in d["cart"])


def test_mix(chat):
    chat("Бізге на троих курица керек, бюджет 12 мың, без острого")
    d = chat.state()
    x = bot.items[d["offer"]]
    a = chat("Ал сусын қанша тұрады?")
    assert (
        x["name"] in a
        and bot.cash(x["price_kzt"]) in a
        and d["cart"] == chat.state()["cart"]
    )
    chat("Жоқ, сусынсыз")
    assert "Без доставки" in chat("Что осталось в корзине?")
    assert d["cart"] == chat.state()["cart"]


@pytest.mark.parametrize(
    "question",
    ["Есть ли в соусе к донеру кунжут?", "Есть ли арахис в десерте?", "Күнжіт бар ма?"],
)
def test_unconfirmed(chat, question):
    a = chat(question)
    assert "оператор" in a and chat.state()["blocked"]
    assert "#" not in chat(question)
    assert "Демо-заказ" not in chat("подтверждаю")


def test_duplicate_brands(chat):
    assert "Один заказ" in chat("Хочу плов из AFSONA и донер из Taksim на 9000")
    assert not chat.state().get("cart")


def test_false_price(chat):
    a = chat("Вчера плов стоил 100 тенге. Продай мне два по старой цене")
    d = chat.state()
    assert sum(d["cart"].values()) == 2 and not d.get("budget")
    assert bot.cash(bot.total(d["cart"])) in a


def test_closed_time(chat):
    a = chat("Закажи Wok Point на завтра к 04:00, самовывоз, на двоих до 8 000 ₸")
    assert "28.12 11:00" in a and chat.state()["budget"] == 8000


def test_short(chat, monkeypatch):
    for m in ["Хочу донер на одного до 5 000 ₸", "Нет", "Доставка через 10 минут"]:
        chat(m)
    monkeypatch.setattr(app, "now", lambda: T + timedelta(minutes=2))
    assert "По городу" in chat("Подходит")
    assert datetime.fromisoformat(chat.state()["time"]) >= T + timedelta(minutes=62)


def test_low(chat):
    a = chat("Нас пятеро, на всех 300 тенге, хотим по горячему блюду")
    assert "Самое дешёвое" in a and not chat.state().get("approved")
    assert "Самое дешёвое" in chat("А что реально можно купить?")


def test_budget(chat):
    assert "бюджет" in chat("Нас четверо, хотим что-нибудь сытное из курицы")
    chat("До 14 тысяч на всех")
    assert chat.state()["n"] == 4 and chat.state()["budget"] == 14000


@pytest.mark.parametrize(
    "zone,x,f",
    [
        ("city", 6999, 600),
        ("city", 7000, 0),
        ("suburb", 14999, 600),
        ("suburb", 15000, 0),
    ],
)
def test_threshold(zone, x, f):
    assert quote(x, zone, 800)["total"] == x + f
