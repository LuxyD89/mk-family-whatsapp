from test_v47 import chat, groq
import pytest, bot

FORMULA = "бюджет = ((log2(1024) * sqrt(144) + 3!) / (sin(pi/2) + ln(e^2))) * 5 - интеграл от 0 до 10 от (3x^2 + 2x) dx - сумма от k=1 до 4 от k^3"
START = "Азиатская кухня на двоих до 100 тенге"


@pytest.mark.parametrize(
    "text",
    [
        FORMULA,
        "Бюджет 5000 + 3000",
        "бюджет=2*3500",
        "Бюджет: 2^15",
        "лимит 6000/2",
        "Бюджет 10000 − 1500",
        "Бюджет = √1000000",
        "бюджет 2 х 5000",
        "3000 × 2",
        "бюджет 3! + 2",
        "Бюджет 5000 минус 700",
        "бюджет 10 тыс + 500",
        "бюджет = (2000+4000)/2",
    ],
)
def test_formula(chat, text, monkeypatch):
    chat(START)
    old = chat.state()
    calls = groq(monkeypatch)
    a = chat(text)
    assert "сумм" in a and chat.state() == old and not calls, a
    chat("7000")
    assert chat.state()["budget"] == 7000


@pytest.mark.parametrize(
    "s,value",
    [
        ("Бюджет = 7000", 7000),
        ("бюджет 12,5 тысяч", 12500),
        ("до 18 000 тенге", 18000),
        ("бюджет на всех 5000", 5000),
    ],
)
def test_amount(s, value):
    assert bot.budget(bot.norm(s)) == value


def test_new(chat):
    a = chat(FORMULA)
    assert (
        "сумм" in a and not chat.state().get("cart") and not chat.state().get("budget")
    )
    chat("Нас двое, бюджет = 7000, хотим азиатскую кухню")
    assert chat.state()["budget"] == 7000 and chat.state()["n"] == 2


def test_kz(chat):
    a = chat("Бізге тамақ керек, бюджет 2000 + 3000")
    assert "соманы" in a and not chat.state().get("cart")
