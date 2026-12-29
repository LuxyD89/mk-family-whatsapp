import pytest
from datetime import datetime
from fastapi.testclient import TestClient
import app, bot

T = datetime(2026, 12, 27, 13, 10)
ORDER = "Нас трое, бюджет 12000 тенге, хотим курицу без острого"


@pytest.fixture
def order():
    d = {}
    bot.reply(d, ORDER, T)
    return d


@pytest.mark.parametrize(
    "text",
    [
        "Да, добавь напиток",
        "добавь напиток",
        "Ага, добавь его",
        "Да, добавь айран, пожалуйста",
        "Давай напиток",
        "Иә, сусын қос",
        "Сусынды қосшы",
        "конечно, добавьте",
    ],
)
def test_accept_drink(order, text):
    k = order["offer"]
    result = bot.reply(order, text, T)
    assert order["cart"][k] == 1 and "8 260" in result and order["step"] == "mode"


@pytest.mark.parametrize(
    "text",
    [
        "Нет, напиток не нужен",
        "не добавляй напиток",
        "Да нет, не надо",
        "без напитка",
        "Жоқ, сусынсыз",
        "Добавить напиток?",
        "Да, но без напитка",
        "Да, добавь напиток ❌",
        "Сколько стоит напиток?",
    ],
)
def test_not_consent(order, text):
    before = order["cart"].copy()
    bot.reply(order, text, T)
    assert order.get("cart") == before


def test_combined(order):
    a = bot.reply(order, "Да, добавь напиток и доставку", T)
    assert "8 260" in a and "По городу" in a


def test_web(monkeypatch):
    monkeypatch.setattr(app, "now", lambda: T)
    with TestClient(app.app) as c:
        page = c.get("/")
        assert page.headers["cache-control"] == "no-store" and "5.4.1" in page.text
        assert "Сәлем! Что" not in page.text and "бирдене" not in page.text

        def send(m):
            return c.post("/chat", json={"message": m}).json()["answer"]

        send("Заново")
        send("Привет")
        assert "7 570" in send(ORDER)
        a = send("А почему именно этот ресторан?")
        assert (
            all(
                s in a
                for s in ("Taksim", "неострое", "курицы", "7 570", "12 000", "690")
            )
            and "1 ×" not in a
        )
        assert "8 260" in send("Да, добавь напиток")
        assert "По городу" in send("Доставка")
        send("По городу")
        send("Тестовая 7")
        a = send("Через 10 минут")
        assert "60 минут" in a and a.count("27.12") == 1
        assert "оплатите" in send("Хорошо, подходит")
        assert "8 260" in send("Каспи")
        a = send("Патверждаю")
        assert "в очереди оператора" in a and a.count("1 × Айран") == 1 and "8 260" in a
