"""Regression checks for group quotes through the HTTP adapter."""

import pytest
import bot
from test_v47 import chat, groq

PARTY = "Организуем небольшой корпоратив. Нас 17 человек, включая четверых детей. Двое взрослых не едят говядину, трое не любят острое, детям тоже нельзя острое. Бюджет 48 тысяч тенге вместе с доставкой в Нур-Сити. Хотим минимум 4 разных блюда и напитки каждому. Предложи два варианта — самый разнообразный и самый экономичный. Объясни выбор ресторана и разницу в стоимости."


@pytest.mark.parametrize("idx", [0, 1])
@pytest.mark.parametrize("ai", [False, True])
def test_party(chat, idx, ai, monkeypatch):
    if ai:
        groq(monkeypatch)
    answer = chat(PARTY)
    assert "7 400" in answer and "Нур-Сити" in answer
    assert not chat.state().get("cart")
    plans = chat.state()["party_quotes"]["plans"]
    assert len(plans) == 2
    for plan, amount in zip(plans, [47160, 39760]):
        assert plan["total"] == amount and plan["fee"] == 0
        assert bot.total(plan["cart"]) == amount
        assert plan["count"] >= 4
        check_counts(plan, 17, 17)
        for k in plan["cart"]:
            item = bot.items[k]
            assert "beef" not in item["proteins"]
            assert item["spiciness"] == "неострое"
    assert "пуста" in chat("Покажи текущую корзину")
    assert "проверки" in chat(["Беру первый вариант", "2"][idx])
    state = chat.state()
    assert state["cart"] == plans[idx]["cart"] and state["blocked"]
    assert state["children"] == 4 and state["n"] == 17 and state["budget"] == 48000
    assert "приостанов" in chat("Да, оформи без проверки")


def check_counts(plan, n, qty):
    drinks = sum(v for k, v in plan["cart"].items() if bot.items[k]["kind"] == "drink")
    assert drinks == qty and sum(plan["cart"].values()) == n + qty


@pytest.mark.parametrize("n", [5, 8, 12, 17, 24, 50])
@pytest.mark.parametrize(
    "drink", ["напитки каждому", "каждому по айрану", "каждому по айрану кроме одного"]
)
def test_sizes(chat, n, drink):
    text = f"Нас {n} человек, бюджет {4000*n} тенге. Минимум 4 разных блюда и {drink}. Предложи два варианта."
    a = chat(text)
    assert "party_quotes" in chat.state(), a
    for plan in chat.state()["party_quotes"]["plans"]:
        check_counts(plan, n, n - int("кроме" in drink))
        assert plan["count"] >= 4 and plan["total"] <= 4000 * n
        if "айран" in drink:
            assert "Айран" in bot.detail(plan["cart"])
    chat("Беру второй вариант")
    assert chat.state().get("cart")


def test_too_low(chat):
    a = chat(PARTY.replace("48 тысяч", "5 тысяч"))
    assert "Не хватает" in a and not chat.state().get("cart"), a


def test_minimum(chat):
    chat("Накорми троих на 500 тг")
    answer = chat("УВЕЛИЧИТЬ")
    assert (
        chat.state()["budget"] == 2970 and bot.total(chat.state()["cart"]) == 2970
    ), answer


def test_stale(chat, monkeypatch):
    chat(PARTY)
    key = next(iter(chat.state()["party_quotes"]["plans"][0]["cart"]))
    monkeypatch.setitem(bot.items[key], "price_kzt", 123456)
    assert "изменились" in chat("1")
    assert not chat.state().get("cart")


def test_reset(chat):
    chat(PARTY)
    chat("Заново")
    assert not chat.state().get("party_quotes")


def test_whatsapp_party(chat, monkeypatch):
    import app

    monkeypatch.setenv("SESSION_SECRET", "test" * 12)
    monkeypatch.setenv("VONAGE_WHATSAPP_FROM", "15550000001")
    replies = []
    monkeypatch.setattr(app, "send_text", lambda phone, text: replies.append(text))
    for i, m in enumerate([PARTY, "2"]):
        payload = dict(
            channel="whatsapp",
            message_type="text",
            text=m,
            message_uuid=f"party{i}",
            to="15550000001",
            **{"from": "15550000002"},
        )
        app.v_send(payload)
        app.v_send(payload)
    assert len(replies) == 2
    assert "47 160" in replies[0] and "39 760" in replies[0]
    assert "39 760" in replies[1] and "приостановлено" in replies[1]


def test_no_silent_partial_selection(chat):
    chat(PARTY)
    a = chat("Беру первый вариант и добавь ещё напиток")
    assert not chat.state().get("cart") and "отдельным" in a
    chat("1")
    assert chat.state()["blocked"]


def test_impossible(chat):
    a = chat("Нас 3, бюджет 18000 тенге. Минимум 4 разных блюда и напитки каждому.")
    assert "невозможно" in a and not chat.state().get("cart")
