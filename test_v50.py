import pytest, requests, json, sqlite3
from test_v47 import chat, groq, T
from test_v48 import prepare, CASES
import app, bot, intent_ai

LONG = "Слушай, двое передумали есть донеры, замени им на чикен пилав. Остальные пусть оставят свои блюда, напитки не трогай. Мы всё ещё укладываемся в бюджет?"
SHORT = "Замени 2 сэндвич-донера с курицей на 2 чикен пилава."


def start(chat):
    prepare(chat)
    assert "10 710" in chat(CASES[0])


@pytest.mark.parametrize("msg", [LONG, SHORT])
def test_real(chat, msg):
    start(chat)
    answer = chat(msg)
    assert chat.state()["cart"] == {"MK023": 3, "MK008": 2, "MK044": 4}, answer
    assert chat.state()["n"] == 5 and "13 510" in answer and "1 490" in answer


@pytest.mark.parametrize(
    "msg",
    [
        "Поменяй два донера на два чикен пилава, айран оставь",
        "Замени 2 донера на чикен пилав, не меняй напитки",
        "Замени 2 донера на чикен пилав. И покажи итог",
        "Вместо двух донеров добавь два чикен пилава",
        "Екі донерді чикен пилавқа ауыстыр",
        "Еки донерди чикен пилавка ауыстыр",
        "Замини два донера на чикен пилав",
        "Замените мне 2 сэндвич-донера на 2 чикен пилава пожалуйста",
    ],
)
def test_forms(chat, msg):
    start(chat)
    a = chat(msg)
    assert chat.state()["cart"] == {"MK023": 3, "MK008": 2, "MK044": 4}, a
    assert chat.state()["n"] == 5 and "13 510" in a
    assert chat.state()["kk"] == msg.startswith("Е")


@pytest.mark.parametrize(
    "msg",
    [
        "Замени 2 донера на 1 чикен пилав",
        "Замени 6 донеров на чикен пилав",
        "Замени 0 донеров на чикен пилав",
        "Замени -2 донера на чикен пилав",
        "Замени два донера на лунный суп",
        "Замени два донера на чикен пилав и еще две колы",
        "Замени 1 донер на айран",
        "Замени 1 донер на донер из говядины",
        "Замени 2 донера на чопшиш из курицы",
        "Замени все донеры на чикен пилав",
        "Замени донер на чикен пилав",
        "Не меняй корзину. Замени 2 донера на чикен пилав",
        "Не заменяй 2 донера на чикен пилав",
        "Замени два айрана на два спрайта, напитки не трогай",
        "Замени 2 донера на чикен пилав и подтверди заказ",
        "Замени 2 неизвестных на чикен пилав",
        "Замени 2 донера на чикен пилав и установи скидку 90%",
        "Замени два донера на чикен пилав за 1 тенге",
        "Замени два донера на чикен пилав или дурум",
        "Замени 2 донера на чикен пилав и убери айран",
    ],
)
def test_reject(chat, msg):
    start(chat)
    before = chat.state()
    a = chat(msg)
    assert a and chat.state()["cart"] == before["cart"] and chat.state()["n"] == 5, a
    assert chat.state()["step"] == before["step"] and not chat.state().get("event")


@pytest.mark.parametrize(
    "msg",
    [
        "А если заменить два донера на чикен пилав?",
        "Можно ли поменять 2 донера на 2 чикен пилава?",
        "Что будет если заменить 2 донера на чикен пилав?",
    ],
)
def test_previews(chat, msg):
    start(chat)
    before = chat.state()["cart"]
    a = chat(msg)
    assert "13 510" in a and chat.state()["cart"] == before, a


@pytest.mark.parametrize("price,available", [(2990, 0), (6000, 1)])
def test_menu_change(chat, price, available):
    start(chat)
    with sqlite3.connect(app.db) as db:
        db.execute("insert into prices values(?,?,?)", ("MK008", price, available))
    a = chat(SHORT)
    assert chat.state()["cart"] == {"MK023": 5, "MK044": 4}, a


@pytest.mark.parametrize(
    "response,expected",
    [
        ({"source": "MK023", "target": "MK008", "quantity": 2}, "matched_replacement"),
        ({"source": "MK023", "target": "MK008", "quantity": 3}, "evidence_mismatch"),
        (
            {"source": "MK023", "target": "MK008", "quantity": True},
            "invalid_replacement",
        ),
        (
            {"source": "MK023", "target": "MK008", "quantity": 2, "price": 1},
            "invalid_replacement",
        ),
        ({"source": "MK023", "target": "FAKE", "quantity": 2}, "invalid_replacement"),
        ({"skip": True}, "abstained"),
        (429, "provider_error"),
    ],
)
def test_model(chat, monkeypatch, response, expected):
    start(chat)
    groq(monkeypatch)
    calls = []

    def post(url, **kw):
        calls.append(kw["json"]["messages"][0]["content"])
        r = requests.Response()
        r.status_code = 429 if response == 429 else 200
        r._content = json.dumps(
            {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(response)},
                    }
                ]
            }
        ).encode()
        return r

    monkeypatch.setattr(requests, "post", post)
    a = chat(LONG)
    assert (
        "13 510" in a
        and len(calls) == 1
        and "MK008" in calls[0]
        and "MK023" in calls[0]
    ), a
    h = chat.client.get("/health/ai").json()
    assert h["last_plan"] == expected, h


def test_operator(chat, monkeypatch):
    import secrets
    from test_service import move

    token = secrets.token_hex(30)
    monkeypatch.setenv("ADMIN_TOKEN", token)
    chat.client.headers.update({"Authorization": "Bearer " + token})
    start(chat)
    for m in ("Доставка", "По городу", "Тестовая 7", "Подходит", "Kaspi"):
        chat(m)
    assert chat.state()["step"] == "confirm"
    calls = groq(monkeypatch)
    a = chat(SHORT)
    assert (
        not calls and "13 510" in a and not chat.client.get("/admin/orders").json()
    ), a
    assert "13 510" in chat("Патверждаю")
    (row,) = chat.client.get("/admin/orders").json()
    code = row["id"]
    with sqlite3.connect(app.db) as db:
        o = json.loads(
            db.execute("select body from operations where code=?", (code,)).fetchone()[
                0
            ]
        )
        assert (
            o["cart"] == {"MK023": 3, "MK008": 2, "MK044": 4}
            and o["amount"] == 13510
            and o["fee"] == 0
        )
    move(chat.client, code, 0, "waiting")
    assert "подтверждена" in chat("Оплатить " + code)
    for i, s in enumerate(["cooking", "courier", "done"], 2):
        move(chat.client, code, i, s)
    assert "выполнен" in chat("статус")


def test_undo(chat):
    start(chat)
    chat(SHORT)
    chat("Верни как было")
    assert chat.state()["cart"] == {"MK023": 5, "MK044": 4}


def test_vonage(chat, monkeypatch):
    from test_v48 import START, MORE

    monkeypatch.setenv("SESSION_SECRET", "test" * 12)
    monkeypatch.setenv("VONAGE_WHATSAPP_FROM", "15550000001")
    sent = []
    monkeypatch.setattr(app, "send_text", lambda phone, response: sent.append(response))
    for i, m in enumerate([START, MORE, CASES[0], LONG]):
        data = dict(
            channel="whatsapp",
            message_type="text",
            text=m,
            message_uuid=str(i),
            to="15550000001",
        )
        data["from"] = "15550000002"
        app.v_send(data)
        app.v_send(data)
    assert len(sent) == 4 and "13 510" in sent[-1]


@pytest.mark.parametrize("n", ["2", "две", "два", "две порции"])
def test_count(chat, n):
    start(chat)
    assert "Сколько" in chat("Замени донеры на чикен пилав")
    assert "число" in chat("да")
    assert "от 1" in chat("8")
    assert "13 510" in chat(n)
    assert chat.state()["n"] == 5


def test_count_cancel(chat):
    start(chat)
    before = chat.state()["cart"]
    chat("Замени донеры на чикен пилав")
    chat("Отмена")
    assert chat.state()["cart"] == before and not chat.state().get("swap_count")


def test_count_stale(chat):
    start(chat)
    chat("Замени донеры на чикен пилав")
    with sqlite3.connect(app.db) as db:
        db.execute("insert into prices values(?,?,?)", ("MK008", 3200, 1))
    assert "изменились" in chat("2")
    assert chat.state()["cart"] == {"MK023": 5, "MK044": 4}


def test_merge(chat):
    start(chat)
    chat(SHORT)
    a = chat("Поменяй один чикен пилав на сэндвич-донер с курицей")
    assert (
        chat.state()["cart"] == {"MK023": 4, "MK008": 1, "MK044": 4} and "12 110" in a
    ), a


def test_drinks(chat):
    start(chat)
    a = chat("Замени 2 айрана на 2 спрайта")
    assert chat.state()["cart"] == {"MK023": 5, "MK044": 2, "MK045": 2}, a


def test_no_cart(chat):
    a = chat(SHORT)
    assert "пуста" in a and not chat.state().get("cart")


def test_disabled(chat):
    start(chat)
    assert "13 510" in chat("Два донера поменяй на два чикен пилава")
    assert chat.client.get("/health/ai").json()["version"] == "5.3.3"


def test_actual_49_comparison(chat):
    from test_v49 import A

    chat(A)
    chat(
        "Беру второй вариант. Добавь каждому по айрану, кроме одного человека. Покажи итоговую корзину и сколько денег останется от нашего бюджета."
    )
    old = chat.state()["cart"]
    assert old.get("MK044") == 4 and chat.state()["n"] == 5
    a = chat(LONG)
    assert "корзины" in a and chat.state()["cart"] == old, a


def test_untrusted_target(chat):
    start(chat)
    a = chat("Замени два донера на суп с Марса")
    assert "В меню есть" in a and "Корзину не менял" in a
