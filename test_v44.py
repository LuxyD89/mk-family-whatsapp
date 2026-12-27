import json, sqlite3, secrets
from datetime import datetime
import pytest, requests
from fastapi.testclient import TestClient
import app, bot, intent_ai

ORDER = "Брат, нас четверо, есть 15000 тенге на всех, хотим вкусно и сытно поесть, желательно курицу, только без острого. Что посоветуешь?"
LESS = "А можно что-нибудь подешевле, но чтобы все наелись?"
FIVE = "Кстати, нас теперь пятеро, бюджет тот же."
DRINKS = "Добавь по одному айрану каждому из нас. Сколько всего получится?"
RISK = "У одного из нас сильная аллергия на кунжут. В выбранных блюдах он есть? И покажи итоговую корзину."


@pytest.fixture
def chat(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "db", str(tmp_path / "case.db"))
    monkeypatch.setattr(app, "now", lambda: datetime(2026, 12, 27, 13, 10))
    monkeypatch.setenv("WA_NOTIFICATIONS", "0")
    monkeypatch.setenv("AI_WEB", "0")
    key = secrets.token_hex(30)
    monkeypatch.setenv("ADMIN_TOKEN", key)
    with sqlite3.connect(app.db) as c:
        for q in app.schema + app.service.DDL:
            c.execute(q)
    with TestClient(app.app, headers={"Authorization": "Bearer " + key}) as client:

        def send(text):
            r = client.post("/chat", json={"message": text})
            assert r.status_code == 200
            return r.json()["answer"]

        def state():
            with sqlite3.connect(app.db) as c:
                return json.loads(c.execute("select data from chats").fetchone()[0])

        send.state = state
        send.client = client
        yield send


def test_jury_path(chat):
    assert "9 160" in chat(ORDER)
    saved = chat.state()["cart"]
    assert "6 360" in chat(LESS) and chat.state()["cart"] == saved
    a = chat(FIVE)
    assert "12 150" in a and "7 950" in a
    d = chat.state()
    assert d["n"] == 5 and d["budget"] == 15000 and d["mild"]
    assert all("chicken" in bot.items[k]["proteins"] for k in d["cart"])
    a = chat(DRINKS)
    assert all(x in a for x in ["3 450", "15 600", "600 ₸", "14 910"])
    assert chat.state()["cart"] == d["cart"]
    a = chat(RISK)
    assert "12 150" in a and "Айран" not in a and "оператор" in a
    for msg in ["да", "Патверждаю", "продолжить", "покажи корзину"]:
        assert "оператор" in chat(msg)
    client = chat.client
    (row,) = client.get("/admin/orders").json()
    assert row["cart"] == d["cart"] and "кунжут" in row["check"]
    assert "verified" in row["actions"]
    url = "/admin/orders/" + row["id"]
    assert (
        TestClient(app.app)
        .post(url, json=dict(state="verified", version=0))
        .status_code
        == 401
    )
    assert client.post(url, json=dict(state="verified", version=0)).status_code == 200
    assert "12 150" in chat("продолжить")
    assert not chat.state().get("blocked") and chat.state()["step"] == "mode"
    chat("Добавь айран")
    assert chat.state()["blocked"]
    chat("корзина")
    assert len(client.get("/admin/orders").json()) == 2


def test_cheaper(chat):
    chat(ORDER)
    chat(LESS)
    assert "6 360" in chat("да")
    assert sum(chat.state()["cart"].values()) == 4
    assert "9 160" in chat("Верни предыдущую корзину")


def test_threshold(chat):
    chat(ORDER)
    chat(FIVE)
    chat(DRINKS)
    assert "14 910" in chat("Да")
    assert chat.state()["cart"]["MK044"] == 4
    chat("Ещё столько же")
    assert chat.state()["cart"]["MK044"] == 4


def test_each(chat):
    chat(ORDER)
    a = chat(DRINKS)
    assert "11 920" in a and chat.state()["cart"]["MK044"] == 4
    assert "14 680" in chat("Ещё столько же")
    assert chat.state()["cart"]["MK044"] == 8


def test_no_change(chat):
    chat(ORDER)
    chat(FIVE)
    chat(DRINKS)
    chat("нет")
    assert "MK044" not in chat.state()["cart"]
    chat("Не добавляй каждому айран")
    assert "MK044" not in chat.state()["cart"]


def test_stale_offer(chat):
    chat(ORDER)
    chat(LESS)
    chat.client.post("/admin/menu/MK023", json={"price": 2100, "available": True})
    assert "изменились" in chat("Да")
    assert "pending" not in chat.state()


def test_kz(chat):
    chat(ORDER)
    assert "6 360" in chat("Арзанырақ нұсқа бар ма?")
    chat("Жоқ")
    a = chat("Әр адамға бірден айран қос")
    assert "11 920" in a and "Барлығы" in a


@pytest.mark.parametrize(
    "step", ["offer", "mode", "zone", "address", "time", "payment", "confirm"]
)
def test_every_step(chat, step):
    chat(ORDER)
    for msg in ["нет", "Доставка", "По городу", "Тестовая 7", "да", "Kaspi"]:
        if chat.state()["step"] == step:
            break
        chat(msg)
    assert chat.state()["step"] == step
    a = chat(LESS)
    assert "Заменить" in a
    chat("да")
    assert bot.total(chat.state()["cart"]) == 6360
    assert chat.client.get("/admin/orders").json() == []


def test_model_web(chat, monkeypatch):
    chat(ORDER)
    chat("нет")
    monkeypatch.setenv("OPENAI_API_KEY", "mock-key")
    monkeypatch.setenv("AI_DAILY_LIMIT", "1")
    monkeypatch.setenv("AI_WEB", "1")
    calls = []

    def post(url, **kw):
        calls.append(kw["json"])
        r = requests.Response()
        r.status_code = 200
        r._content = json.dumps(
            dict(
                status="completed",
                output=[
                    dict(
                        type="message",
                        content=[dict(type="output_text", text='{"intent":"cheap"}')],
                    )
                ],
            )
        ).encode()
        return r

    monkeypatch.setattr(requests, "post", post)
    msg = "Нельзя ли как-то сократить расходы?"
    assert "6 360" in chat(msg)
    assert (
        len(calls) == 1
        and calls[0]["input"] == msg
        and "Этап: mode" in calls[0]["instructions"]
    )
    assert bot.total(chat.state()["cart"]) == 9160
    chat("нет")
    chat(msg)
    assert len(calls) == 1
    assert chat.client.get("/health/ai").json()["web_enabled"]


def test_budget(chat):
    chat(ORDER)
    chat("Бюджет теперь 8000 тг")
    assert chat.state()["budget"] == 8000 and bot.total(chat.state()["cart"]) <= 8000


def test_accept_number(chat):
    chat(ORDER)
    chat(FIVE)
    chat(DRINKS)
    chat("Да, добавь 5")
    assert "MK044" not in chat.state()["cart"]
    assert "14 910" in chat("Давай четыре айрана")


@pytest.mark.parametrize(
    "text",
    [
        "Тестовая 7",
        "Мой телефон 77001234567",
        "У меня аллергия на кунжут",
        "Моя карта 4400000000000000",
        "Подтверждаю",
    ],
)
def test_sensitive_followup(chat, text, monkeypatch):
    chat(ORDER)
    monkeypatch.setenv("AI_WEB", "1")
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    monkeypatch.setenv("AI_DAILY_LIMIT", "4")
    monkeypatch.setattr(
        requests, "post", lambda *a, **kw: pytest.fail("unexpected external request")
    )
    chat(text)


def test_both_channels(chat, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "x" * 48)
    monkeypatch.setenv("VONAGE_WHATSAPP_FROM", "15550000001")
    replies = []
    monkeypatch.setattr(app, "send_text", lambda number, text: replies.append(text))
    for i, m in enumerate([ORDER, LESS, FIVE, DRINKS, "да"]):
        data = dict(
            channel="whatsapp",
            to="15550000001",
            message_type="text",
            text=m,
            message_uuid=str(i),
        )
        data["from"] = "15550000002"
        app.v_send(data)
        assert chat(m) == replies[-1]
