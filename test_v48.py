from test_v47 import chat, groq, T
import json, pytest, requests, app, bot, intent_ai, sqlite3

START = "Брат, нас четверо, на всех есть 15к. Хотим нормально наесться, желательно курицу, только чтоб рот не горел. Подбери что-нибудь и объясни, почему именно этот ресторан."
MORE = "Ой, к нам ещё один человек присоединится, но больше денег не стало. Пересчитай заказ и предложи ещё вариант подешевле."
CASES = [
    "Давай возьмём второй вариант, добавь каждому по айрану, но одному человеку вместо айрана ничего не надо. Покажи итоговую корзину и сколько денег останется.",
    "Выбери экономный набор, добавь 4 айрана и покажи итоговую стоимость и остаток бюджета.",
    "Да, замени набор. Добавь четыре айрана.",
]


def prepare(chat):
    chat(START)
    a = chat(MORE)
    assert chat.state()["n"] == 5 and "7 950" in a, a


@pytest.mark.parametrize("msg", CASES)
def test_screenshot(chat, msg):
    prepare(chat)
    a = chat(msg)
    assert (
        "10 710" in a
        and "4 290" in a
        and chat.state()["cart"] == {"MK023": 5, "MK044": 4}
    ), a


@pytest.mark.parametrize(
    "n,status,expected",
    [
        (4, 200, "matched_local"),
        (5, 200, "evidence_mismatch"),
        (True, 200, "invalid_schema"),
        (4, 429, "provider_error"),
    ],
)
def test_plan_api(chat, monkeypatch, n, status, expected):
    prepare(chat)
    groq(monkeypatch)

    def post(url, **kwargs):
        system = kwargs["json"]["messages"][0]["content"]
        assert "MK044" in system and "actions" in system
        result = {
            "actions": [
                {"type": "select", "value": "economy"},
                {"type": "add", "item": "MK044", "quantity": n},
                {"type": "show"},
            ]
        }
        r = requests.Response()
        r.status_code = status
        r._content = json.dumps(
            {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(result)},
                    }
                ]
            }
        ).encode()
        return r

    monkeypatch.setattr(requests, "post", post)
    assert "10 710" in chat(CASES[1])
    info = chat.client.get("/health/ai").json()
    assert info["last_plan"] == expected, info


@pytest.mark.parametrize(
    "msg",
    [
        "Выбери второй вариант и добавь 12 айранов",
        "Выбери второй вариант и добавь 4 айрана и 1 газировку с Марса",
        "Не выбирай второй вариант и добавь четыре айрана",
        "Выбери первый или второй вариант и добавь 4 айрана",
        "Выбери второй вариант и добавь по айрану каждому кроме шести",
    ],
)
def test_no_partial(chat, msg):
    prepare(chat)
    before = chat.state()["cart"]
    a = chat(msg)
    assert chat.state()["cart"] == before, a


@pytest.mark.parametrize(
    "msg",
    [
        "А если взять второй вариант и добавить 4 айрана?",
        "А если выберу второй вариант и добавлю 4 айрана?",
    ],
)
def test_preview(chat, msg):
    prepare(chat)
    before = chat.state()["cart"]
    a = chat(msg)
    assert "10 710" in a and chat.state()["cart"] == before, a


def test_kk_order(chat):
    prepare(chat)
    a = chat("Екінші нұсқаны таңда, төрт айран қос")
    assert "10 710" in a and chat.state()["kk"], a


@pytest.mark.parametrize("price", [("MK023", 1690, 1), ("MK044", 690, 0)])
def test_changed_menu(chat, price):
    prepare(chat)
    before = chat.state()["cart"]
    with sqlite3.connect(app.db) as c:
        c.execute("insert into prices values (?,?,?)", price)
    a = chat(CASES[1])
    assert chat.state()["cart"] == before, a


def test_vonage_plan(chat, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "test" * 12)
    monkeypatch.setenv("VONAGE_WHATSAPP_FROM", "15550000001")
    sent = []
    monkeypatch.setattr(app, "send_text", lambda phone, response: sent.append(response))
    for i, m in enumerate([START, MORE, CASES[0]]):
        payload = {
            "from": "15550000002",
            "to": "15550000001",
            "channel": "whatsapp",
            "message_type": "text",
            "text": m,
            "message_uuid": str(i),
        }
        app.v_send(payload)
        app.v_send(payload)
    assert len(sent) == 3 and "10 710" in sent[-1], sent


@pytest.mark.parametrize(
    "msg,expected",
    [
        ("Возьми второй вариант и добавь каждому по айрану кроме двух", 3),
        ("Берем экономный набор и добавь по два айрана каждому", 10),
        ("Давай второй вариант и добавь три айрана и один айран", 4),
    ],
)
def test_variable_counts(chat, msg, expected):
    prepare(chat)
    a = chat(msg)
    assert chat.state()["cart"] == {"MK023": 5, "MK044": expected}, a


def test_current_option(chat):
    prepare(chat)
    before = chat.state()["cart"]
    a = chat("Выбери первый вариант и добавь 2 айрана")
    assert chat.state()["cart"] == dict(before, MK044=2) and "13 530" in a, a
