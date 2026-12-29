import pytest, re, sqlite3
from test_v47 import chat, groq
import bot, app
from test_case_orders import LOW

BASE = "Нас 4, бюджет 30000, "
SEED = BASE + "хотим курицу"


@pytest.mark.parametrize(
    "request_text",
    [
        "без курицы",
        "курицу не ем",
        "не хотим курицу",
        "хотим рыбу, без курицы",
        "хотим рыбу, не надо курицы",
        "без курицы и говядины",
        "без курицы, без говядины",
        "курица не нужна",
    ],
)
@pytest.mark.parametrize("ai", [True, False])
def test_no_chicken(chat, request_text, monkeypatch, ai):
    if ai:
        groq(monkeypatch)
    a = chat(BASE + request_text)
    for reply in [a, chat("Покажи корзину")]:
        assert not re.search("куриц|чикен|курин", reply.lower()), reply
    d = chat.state()
    assert sum(d["cart"].values()) == 4, a
    for k in d["cart"]:
        x = bot.items[k]
        assert "chicken" not in x["proteins"], a
        if "рыбу" in request_text:
            assert "fish" in x["proteins"], a
        if "говядины" in request_text:
            assert "beef" not in x["proteins"], a


@pytest.mark.parametrize(
    "msg",
    [
        "прямо сейчас за 5 минут",
        "доставка за 10 минут",
        "привезите через 5 минут",
        "за 15 минут",
        "за 59 минут",
        "через 20 минут",
    ],
)
def test_too_soon(chat, msg):
    chat(SEED)
    old = chat.state()["cart"]
    a = chat(msg)
    assert (
        "60 минут" in a and chat.state().get("proposed") and chat.state()["cart"] == old
    ), a


@pytest.mark.parametrize(
    "msg",
    [
        "добавь 3 омара",
        "добавь борщ с трюфелями",
        "добавь 2 единорога",
        "добавь 1 лунный бургер",
    ],
)
def test_missing(chat, msg):
    chat(SEED)
    old = chat.state()
    a = chat(msg)
    assert (
        "не нашёл" in a and "Можно выбрать" in a and chat.state()["cart"] == old["cart"]
    ), a


@pytest.mark.parametrize(
    "msg",
    [
        "острое нельзя",
        "только не острое",
        "без острого",
        "не хотим острого",
        "острое не надо",
        "не едим острое",
        "не люблю острое",
        "никаких острых блюд",
    ],
)
def test_fallback(chat, msg):
    a = chat(BASE + "хотим суп из единорога, " + msg)
    d = chat.state()
    assert d.get("mild") and "Альтернатива" in a and d.get("cart"), a
    assert all(
        bot.items[k]["spiciness"] == "неострое" and not bot.items[k]["spiciness_note"]
        for k in d["cart"]
    ), a


@pytest.mark.parametrize(
    "msg",
    [
        "Біз 4 адамбыз, бюджет 30000 теңге, тауықсыз",
        "Біз 4 адамбыз, бюджет 30000 теңге, тауық жемейміз",
        "Біз 4 адамбыз, бюджет 30000 теңге, балық керек, тауық етін жемеймін",
    ],
)
def test_kz(chat, msg):
    a = chat(msg)
    d = chat.state()
    assert d.get("kk") and "Адам саны" in a and d.get("cart"), a
    assert all("chicken" not in bot.items[k]["proteins"] for k in d["cart"]), a


def test_no_pending_cart(chat):
    chat(LOW)
    for msg in ["Покажи корзину", "Доставка", "Подтверждаю", "Да?"]:
        a = chat(msg)
        assert not chat.state().get("cart") and "2 970" in a, a
        assert not chat.client.get("/chat/saved").json()["saved"]
    with sqlite3.connect(app.db) as c:
        assert not c.execute("select * from operations").fetchall()
    chat("Да")
    assert chat.state()["cart"] == {"MK084": 3}


def test_followup(chat):
    chat(SEED)
    for msg in ["Курицу не ем", "Бюджет 24000", "добавь чикен пилав", "Покажи корзину"]:
        a = chat(msg)
        assert chat.state().get("cart") and all(
            "chicken" not in bot.items[k]["proteins"] for k in chat.state()["cart"]
        ), a


def test_allergy(chat):
    a = chat(BASE + "без курицы, аллергия на арахис")
    assert chat.state().get("blocked") and "оператор" in a
