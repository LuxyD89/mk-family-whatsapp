import pytest
from bot import reply
from datetime import datetime


def t(m):
    return datetime(2026, 12, 27, 13, m)


def start():
    d = {}
    for line in [
        "привет",
        "Нас трое, бюджет 12000 тенге, хотим курицу без острого.",
        "Да",
        "доставка",
        "по городу",
        "Тестовая 7",
    ]:
        a = reply(d, line, t(12))
    assert "14:22" in a
    return d


@pytest.mark.parametrize(
    "ans",
    [
        "подходит",
        "все подходит",
        "потверждаю время подходит",
        "Всё подходит!",
        "да",
        "Да, подходит",
        "подтверждаю время",
        "Уақыт қолайлы",
    ],
)
def test_dialog(ans):
    d = start()
    r = reply(d, ans, t(13))
    assert d["step"] == "payment", r
    assert "8 260" in reply(d, "kaspi", t(14)) and "14:22" in d["ready"]
    for x in ["не подтверждаю", "подтверждаю время", "подходит"]:
        reply(d, x, t(14))
        assert "event" not in d
    assert "DEMO" in reply(d, "оформить", t(15))
    reply(d, "Потверждаю", t(15))
    assert d["event"]["kind"] == "order"


@pytest.mark.parametrize("negative", ["не подходит", "нет", "да, не подходит"])
def test_no(negative):
    d = start()
    assert "ЧЧ:ММ" in reply(d, negative, t(13))
    assert "time" not in d
    reply(d, "14:30", t(14))
    assert "14:30" in reply(d, "kaspi", t(15))


import app, sqlite3, secrets
from bot import total


@pytest.mark.parametrize(
    "word",
    [
        "патверждаю",
        "потверждаю",
        "подтверждаю",
        "подтвержаю",
        "да",
        "да конечно",
        "конечно",
        "конешно",
        "ага",
        "окей",
        "да, всё верно",
        "хорошо",
        "растаймын",
        "иә",
        "👍",
    ],
)
def test_accept(word):
    d = start()
    reply(d, "подходит", t(17))
    assert "DEMO" in reply(d, "каспи", t(19))
    reply(d, word, t(22))
    assert d["event"]["kind"] == "order"


@pytest.mark.parametrize(
    "word",
    [
        "да нет конечно",
        "да, нет",
        "нет",
        "да не надо",
        "не подтверждаю",
        "да, но позже",
        "да?",
        "не подходит",
        "патверждаю?",
        "не патверждаю",
        "жоқ",
        "да или нет",
        "подтверждаю время",
        "да, убери айран",
    ],
)
def test_negative(word):
    d = start()
    reply(d, "да", t(17))
    reply(d, "касип", t(18))
    assert d.get("ready")
    reply(d, word, t(19))
    assert not d.get("event")


def test_changes():
    d = start()
    assert "8 260" in reply(d, "покажи карзину", t(13))
    assert "7 570" in reply(d, "убери айран", t(14))
    assert "10 750" in reply(d, "добавь еще два донера", t(15))
    assert "11 440" in reply(d, "добавь айран", t(16))
    reply(d, "да", t(18))
    reply(d, "kaspi", t(19))
    assert "11 440" in d["ready"]
    reply(d, "убери №4", t(19))
    assert "10 750" in d["ready"]
    reply(d, "нет", t(19))
    assert "ready" not in d and not d.get("event")
    reply(d, "очисти корзину", t(20))
    assert not d.get("cart")


def test_delay():
    d = start()
    reply(d, "конечно", t(14))
    reply(d, "карта", t(15))
    assert "Не успеем" in reply(d, "да", t(23))
    assert "event" not in d
    assert "14:33" in reply(d, "ок", t(25))
    assert "event" not in d
    reply(d, "да", t(27))
    assert d["event"]["kind"] == "order"


def test_history(monkeypatch):
    monkeypatch.setattr(app, "now", lambda: t(12))
    u = secrets.token_hex(8)

    def send(text):
        return app.handle(u, text)

    for x in ["плов", "нет", "самовывоз", "да", "карта"]:
        send(x)
    mid = secrets.token_hex(16)
    res = app.handle(u, "патверждаю", mid)
    assert app.handle(u, "патверждаю", mid) == res
    key = res.split("№")[1].split()[0]
    assert send("мои заказы").split("Открыть")[0].count(key) == 1
    assert "Плов" in send("заказ №" + key)
    assert "не найден" in app.handle(u + "2", "заказ №" + key)
    assert "Плов" in send("повтори заказ №" + key)
    with sqlite3.connect(app.db) as con:
        con.execute("update chats set stamp=stamp-3600 where sid=?", (u,))
    assert "Плов" in send("корзина")
    assert "доставка" in send("продолжить").lower()


def test_vonage_full_chat(monkeypatch):
    from unittest.mock import Mock
    from fastapi.testclient import TestClient

    token = secrets.token_hex(32)
    for k, v in dict(
        VONAGE_API_KEY="test",
        VONAGE_API_SECRET="test",
        SESSION_SECRET=secrets.token_hex(),
        VONAGE_WHATSAPP_FROM="10000000000",
        VONAGE_WEBHOOK_TOKEN=token,
    ).items():
        monkeypatch.setenv(k, v)
    client = TestClient(app.app)
    post = Mock(return_value=Mock(status_code=202))
    monkeypatch.setattr(app.requests, "post", post)
    monkeypatch.setattr(app.time, "sleep", lambda x: None)
    answers = []
    for minute, word in [
        (12, "привет"),
        (12, "Нас трое, бюджет 12000 тенге, хотим курицу без острого."),
        (12, "да конечно"),
        (12, "доствка"),
        (12, "по городу"),
        (12, "Тестовая 7"),
        (15, "подходит"),
        (17, "kaspi"),
        (19, "патверждаю"),
        (20, "мои заказы"),
    ]:
        monkeypatch.setattr(app, "now", lambda: t(minute))
        data = {
            "channel": "whatsapp",
            "message_type": "text",
            "from": "10000000001",
            "to": "10000000000",
            "message_uuid": secrets.token_hex(),
            "text": word,
        }
        for _ in range(2):
            assert (
                client.post("/vonage/" + token + "/inbound", json=data).status_code
                == 200
            )
        answers.append(post.call_args.kwargs["json"]["text"])
    assert post.call_count == len(answers)
    assert "14:22" in answers[5] and "14:22" in answers[7]
    assert (
        "8 260" in answers[7] and "Демо-заказ №" in answers[8] and "8 260" in answers[9]
    )
