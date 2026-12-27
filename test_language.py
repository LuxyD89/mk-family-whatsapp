from datetime import datetime
import pytest
from fastapi.testclient import TestClient
import app, bot


@pytest.fixture
def send(monkeypatch):
    monkeypatch.setattr(app, "now", lambda: datetime(2026, 12, 27, 13, 10))
    with TestClient(app.app) as client:

        def chat(text):
            return client.post("/chat", json={"message": text}).json()

        yield chat


def test_single(send):
    for m, lang, yes, no in [
        ("Привет", "ru", "Здравствуйте", "Сәлем"),
        ("Сәлем", "kk", "Сәлем", "Что"),
        ("салем", "kk", "Сәлем", "Что"),
        ("Привет", "ru", "Что", "Сәлем"),
    ]:
        x = send(m)
        assert x["lang"] == lang and yes in x["answer"] and no not in x["answer"]


def test_complaint(send):
    send("Сәлем")
    x = send("Брат, нас трое, есть 10к, хотим норм поесть, чтоб рот не горел")
    assert x["lang"] == "ru" and "7 470" in x["answer"] and "неострое" in x["answer"]
    for m in [
        "А разве Адана кебаб не острый? Я же просил без острого.",
        "Какой состав у Адана кебаб?",
        "Сколько стоит Адана кебаб?",
    ]:
        x = send(m)["answer"]
        assert "Корзина без изменений" in x and "Айран" in x
    assert "8 160" in send("Да")["answer"]
    assert (
        "7 470" in send("Я не просил менять корзину, верни предыдущий заказ.")["answer"]
    )
    assert "Нет сохранённой" in send("Верни предыдущую корзину")["answer"]


def test_kazakh(send):
    for m in [
        "Сәлем",
        "Екі адамға 7 000 ₸-ге дейін азиялық тағам керек",
        "Жоқ",
        "Жеткізу",
        "Қала ішінде",
        "Сынақ 7",
        "Иә",
        "Kaspi",
        "Растаймын",
    ]:
        x = send(m)
        assert x["lang"] == "kk" and "Тестовая" not in x["answer"]
    assert "оператор кезегінде" in x["answer"]


def test_allergen(send):
    send("Донер на двоих до 8000")
    send("Нет")
    assert "оператор" in send("У меня аллергия на кунжут. Он есть в составе?")["answer"]
    assert "оператор" in send("Верни предыдущую корзину")["answer"]


@pytest.mark.parametrize(
    "m,kk",
    [
        ("Привет", False),
        ("Маған тамақ керек", True),
        ("Хочу курицу", False),
        ("магaн тамак керек", True),
        ("Қала ішінде", True),
        ("по городу", False),
    ],
)
def test_switch(m, kk):
    assert bot.language(m, not kk) is kk
