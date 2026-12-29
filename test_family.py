from test_v47 import chat, groq
import pytest, bot, app, sqlite3, json

FAMILY = "Привет! Организую небольшой семейный праздник. Будет 11 человек, из них трое детей. Бюджет 35000 тенге вместе с доставкой. Хотим что-нибудь разнообразное, желательно курицу и говядину. Дети острое не едят. Доставка в Нур-Сити. Предложи оптимальный набор, объясни выбор ресторана и скажи, сколько денег останется."
UPDATE = "Добавь каждому по айрану. Двое взрослых не придут, поэтому нас теперь девять, включая троих детей. Бюджет уменьши до 30 тысяч. Пересобери заказ и посчитай окончательную стоимость вместе с доставкой в Нур-Сити."
SEVEN = "Привет, нас семеро, хотим нормально поужинать, есть 23 тысячи на всех. Желательно что-нибудь из мяса, только не острое. Что посоветуешь?"
FIVE = "Слушай, двое гостей не придут. Добавь каждому из оставшихся по айрану, а бюджет уменьши до 18000 тенге. Сохрани разнообразие блюд и посчитай итоговую стоимость с доставкой в Нур-Сити."


@pytest.mark.parametrize("first,second", [(FAMILY, UPDATE), (SEVEN, FIVE)])
def test_observed(chat, first, second):
    for msg in (first, second):
        a = chat(msg)

    assert "Нур-Сити" in a and "Айран" in a
    n, price = (9, 28920) if first == FAMILY else (5, 15400)
    d = chat.state()
    assert d["n"] == n and d["cart"]["MK044"] == n and bot.total(d["cart"]) == price


CART = {"MK023": 3, "MK007": 3, "MK008": 3, "MK044": 9}


def assert_order(d):
    assert (d["n"], d["children"], d["budget"], d["zone"], d["area_name"]) == (
        9,
        3,
        30000,
        "suburb",
        "Нур-Сити",
    ), d
    assert d["cart"] == CART and d["step"] == "address"
    assert bot.total(d["cart"]) == 28920
    assert all(bot.ok(bot.items[k], {"mild": True}) for k in d["cart"])
    assert not any(
        d.get(k) for k in ["offer", "proposed", "approved", "ready", "pending"]
    )


@pytest.mark.parametrize("seed", ["", SEVEN, "Нас 4, бюджет 15000, хотим курицу"])
def test_family_checkout(chat, monkeypatch, seed):
    if seed:
        chat(seed)
    calls = groq(monkeypatch)
    a = chat(FAMILY)
    assert all(
        x in a
        for x in [
            "Детей — 3",
            "7 710",
            "Нур-Сити",
            "бесплатная доставка",
            "курица",
            "говядина",
        ]
    ), a
    a = chat(UPDATE)
    assert_order(chat.state())
    assert not calls and all(
        x in a for x in ["28 920", "1 080", "9 × Айран", "адрес", "Бесплатная доставка"]
    ), a
    for msg in ["Тестовая 7", "Да, время подходит", "Kaspi", "Патверждаю"]:
        a = chat(msg)
    with sqlite3.connect(app.db) as db:
        (row,) = db.execute("select body from operations").fetchall()
        o = json.loads(row[0])
        assert o["cart"] == CART and o["amount"] == 28920 and o["fee"] == 0
        assert all(
            x in o["summary"] for x in ["Детей — 3", "Kaspi", "Нур-Сити", "Тестовая 7"]
        )


from itertools import permutations


@pytest.mark.parametrize(
    "parts",
    list(
        permutations(
            [
                "Добавь каждому по айрану",
                "Двое взрослых не придут",
                "Бюджет уменьши до 30 тысяч",
                "Доставка в Нур-Сити",
            ]
        )
    ),
)
def test_order_independent(chat, parts):
    chat(FAMILY)
    chat(". ".join(parts))
    assert_order(chat.state())


@pytest.mark.parametrize(
    "msg",
    [
        "Нас теперь девять, добавь 9 айранов. Бюджет 30000 тенге.",
        "Нас теперь девять. Добавь всем по айрану. Бюджет 30к.",
        "Екі ересек келмейді, енді біз тоғыз адамбыз, оның ішінде үш бала. Бюджет 30 мың теңге. Әр адамға бір айран қосшы. Нұр-Ситиге жеткізу қанша?",
        "Біз енді 9 адамбыз, бюджет 30000 теңге. Барлығына айран қос. Жеткізу Нұр-Сити.",
        "Нас было 11, теперь нас 9. Новая сумма 30000 тенге. Добавь всем по айрану",
        "Двое не придут. Айран каждому, бюджет 30 000 тг. Доставка Нур-Сити.",
    ],
)
def test_style(chat, msg):
    chat(FAMILY)
    a = chat(msg)
    assert_order(chat.state())
    if "і" in msg or "қ" in msg:
        assert "Жеткізу тегін" in a and "Итого" not in a, a


@pytest.mark.parametrize(
    "msg",
    [
        "бюджет 5000 тенге 3.14 донера",
        "донер 2.5 шт",
        "добавь - 2 айрана",
        "Нас трое, купи нам 3.14 донера",
        "добавь -2 айрана",
        "добавь 0 порций плова",
        "добавь 2,5 пиццы",
        "закажи 3/4 бургера",
        "Нас 2 купи нам 3.14 донера",
        "51 порция",
        "1.5 порции",
        "2,3 донер",
        "нас -2 купи нам 3.14 донера",
        "Добавь 1.5 × Сэндвич-донер",
        "купить 100000 донеров",
    ],
)
def test_invalid(chat, msg, monkeypatch):
    chat(FAMILY)
    old = chat.state()
    calls = groq(monkeypatch)
    a = chat(msg)
    assert (
        not calls
        and "50" in a
        and chat.state()["cart"] == old["cart"]
        and chat.state()["step"] == old["step"]
    ), a


@pytest.mark.parametrize(
    "msg",
    [
        "Нас 9, из них 12 детей, добавь каждому по айрану. Бюджет 30 тысяч.",
        "А если нас теперь девять и каждому по айрану, бюджет 30 тысяч?",
        "Только покажи, нас теперь 9, добавь каждому по айрану и посчитай доставку в Нур-Сити.",
        "Нас теперь 9, добавь каждому по айрану, бюджет 5000 тенге.",
        "Бюджет 30000, нас теперь 9, добавь каждому по айрану и коле",
    ],
)
def test_no_partial(chat, msg):
    chat(FAMILY)
    old = chat.state()
    a = chat(msg)
    assert chat.state() == old, a
    with sqlite3.connect(app.db) as db:
        assert not db.execute("select * from operations").fetchall()


def test_no_drink(chat):
    chat(FAMILY)
    old = chat.state()
    with sqlite3.connect(app.db) as db:
        db.execute("insert into prices values ('MK044',690,0)")
    a = chat(UPDATE)
    assert chat.state() == old and "напиток" in a, a


def test_price(chat):
    chat(FAMILY)
    with sqlite3.connect(app.db) as db:
        db.execute("insert into prices values ('MK044',710,1)")
    a = chat(UPDATE)
    assert "29 100" in a and "900 ₸" in a, a


def test_undo(chat):
    chat(FAMILY)
    old = chat.state()
    chat(UPDATE)
    chat("Верни как было")
    for k in ("cart", "n", "budget", "zone", "mode", "children"):
        assert old[k] == chat.state()[k]


def test_blocked(chat):
    chat(FAMILY)
    chat("Аллергия на арахис")
    old = chat.state()
    chat(UPDATE)
    assert chat.state()["blocked"] and old["cart"] == chat.state()["cart"]


def test_no_drinks_asked(chat):
    chat(FAMILY)
    a = chat(
        "Нас теперь девять, бюджет 30 тысяч. Не добавляй каждому по айрану. Пересобери, без напитков."
    )
    assert chat.state()["n"] == 9 and "MK044" not in chat.state()["cart"], a


@pytest.mark.parametrize(
    "sub,n",
    [
        ("каждому взрослому", 6),
        ("только детям", 3),
        ("каждому кроме одного", 8),
        ("каждому кроме детей", 6),
    ],
)
def test_exclude(chat, sub, n):
    chat(FAMILY)
    a = chat(UPDATE.replace("каждому", sub))
    assert chat.state()["cart"].get("MK044") == n, a


def test_vonage(chat, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "test" * 12)
    monkeypatch.setenv("VONAGE_WHATSAPP_FROM", "15550000001")
    sent = []
    monkeypatch.setattr(app, "send_text", lambda phone, text: sent.append(text))
    for i, m in enumerate(
        [FAMILY, UPDATE, "Тестовая 7", "подходит", "Kaspi", "Подтверждаю"]
    ):
        payload = dict(
            channel="whatsapp",
            message_type="text",
            text=m,
            message_uuid=str(i),
            to="15550000001",
            **{"from": "15550000002"}
        )
        app.v_send(payload)
        app.v_send(payload)
    with sqlite3.connect(app.db) as db:
        (row,) = db.execute("select body from operations").fetchall()
        assert json.loads(row[0])["cart"] == CART and len(sent) == 6


def test_adults_and_children(chat):
    a = chat(FAMILY.replace("11 человек, из них трое детей", "8 взрослых и 3 ребенка"))
    d = chat.state()
    assert d.get("n") == 11 and d.get("children") == 3 and "Taksim" in a, a


def test_kitchen(chat, monkeypatch):
    import secrets
    from test_service import move

    token = secrets.token_hex(30)
    monkeypatch.setenv("ADMIN_TOKEN", token)
    chat.client.headers.update({"Authorization": "Bearer " + token})
    for msg in [
        FAMILY,
        UPDATE,
        "Тестовая 7",
        "Да, время подходит",
        "Kaspi",
        "Патверждаю",
    ]:
        chat(msg)
    (row,) = chat.client.get("/admin/orders").json()
    code = row["id"]
    move(chat.client, code, 0, "waiting")
    assert "подтверждена" in chat("Оплатить " + code)
    for i, state in enumerate(["cooking", "courier", "done"], 2):
        move(chat.client, code, i, state)
    assert "выполнен" in chat("статус")
