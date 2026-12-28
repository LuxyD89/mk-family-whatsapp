import pytest, sqlite3, json, app, bot
from test_v47 import chat, groq
from test_party import PARTY

CHANGE = "Беру первый вариант. Но оказывается, двое не придут, поэтому нас теперь шестеро. Бюджет тоже сократился до 18 тысяч. Пересобери набор, желательно сохрани разнообразие. И скажи, будет ли бесплатная доставка в Нур-Сити?"


@pytest.mark.parametrize("model", [False, True])
def test_exact(chat, monkeypatch, model):
    chat(PARTY)
    if model:
        groq(monkeypatch)
    a = chat(CHANGE)
    print(a)
    d = chat.state()
    assert (
        d["n"] == 6 and d["budget"] == 18000 and d["r"] == 1 and d["zone"] == "suburb"
    )
    assert sum(d["cart"].values()) == 6 and len(d["cart"]) == 3
    assert all(
        k in a
        for k in [
            "Нур-Сити",
            "17 940",
            "15 000",
            "Бесплатная доставка",
            "60 ₸",
            "адрес",
        ]
    )
    assert d["step"] == "address" and not d.get("pending") and not d.get("cheap_option")
    for m in ["Тестовая 7", "подходит", "Kaspi", "патверждаю"]:
        ans = chat(m)
    with sqlite3.connect(app.db) as c:
        (row,) = c.execute("select body from operations").fetchall()
        order = json.loads(row[0])
        assert (
            order["cart"] == d["cart"]
            and "Нур-Сити" in order["summary"]
            and "17 940" in order["summary"]
        ), ans


@pytest.mark.parametrize(
    "size,food,fee",
    [
        (4, 7160, 600),
        (5, 8950, 600),
        (6, 10740, 600),
        (7, 12530, 600),
        (8, 14320, 600),
        (9, 16110, 0),
    ],
)
def test_economy(chat, size, food, fee):
    chat(PARTY)
    a = chat(
        f"Выбираю второй набор. Нас теперь {size}, бюджет снизился до 18 тысяч. Сколько стоит доставка в Келешек?"
    )
    d = chat.state()
    assert (
        d["n"] == size
        and d["budget"] == 18000
        and len(d["cart"]) == 1
        and bot.total(d["cart"]) == food
    ), a
    assert bot.cash(food + fee) in a and "Келешек" in a and d["step"] == "address"
    assert ("Курьер от" in a) == bool(fee)


@pytest.mark.parametrize(
    "change",
    [
        "Бюджет уменьшился до 18 тысяч",
        "Лимит теперь 18000",
        "Бюджет тоже снизился до 18 000 тенге",
        "Бюджет сократили до 18к",
    ],
)
def test_budget(chat, change):
    chat(PARTY)
    a = chat(
        f"Беру первый набор. Двое не придут. {change}. Будет ли бесплатная доставка в Заречный?"
    )
    d = chat.state()
    assert (
        d["n"] == 6 and d["budget"] == 18000 and "17 940" in a and d["zone"] == "suburb"
    ), a


def test_small(chat):
    chat(PARTY)
    old = chat.state()
    a = chat(CHANGE.replace("18 тысяч", "3 тысячи"))
    d = chat.state()
    assert (
        "превышен" in a
        and d["cart"] == old["cart"]
        and d["budget"] == 25000
        and d["n"] == 8
    ), a


def test_block(chat):
    chat(PARTY)
    chat("Аллергия на арахис")
    chat(CHANGE)
    assert chat.state()["blocked"] and chat.state()["n"] == 8


def test_nochange(chat):
    chat(PARTY)
    a = chat(
        "Если беру первый вариант, нас теперь шестеро, бюджет 18 тысяч. Только покажи, не меняй корзину."
    )
    assert chat.state()["n"] == 8 and chat.state()["budget"] == 25000, a


def test_paid(chat):
    chat(PARTY)
    a = chat("Беру второй вариант. В Нур-Сити привезёте бесплатно?")
    assert "14 920" in a and "Курьер от 600" in a, a
