import pytest
from test_v47 import chat, groq

START = "Нас двое, бюджет 7000 тенге, хотим турецкую кухню"


@pytest.mark.parametrize(
    "msg",
    [
        "3,141592 гостей",
        "1,314159265358979 гостейэ",
        "нас 2.5",
        "3/4 человека",
        "0 гостей",
        "51 человек",
        "1000 гостей",
        "-2 гостя",
        "на 2,5 человека",
        "нас 3.5, бюджет 25000",
        "2,5 адамға",
    ],
)
def test_bad(chat, msg):
    chat(START)
    old = chat.state()
    a = chat(msg)
    current = chat.state()
    if "адам" in msg:
        assert current["kk"] and "бүтін" in a
        old["kk"] = True
    assert current == old and "50" in a and "реквизит" not in a, a


def test_subtract(chat):
    chat(START)
    old = chat.state()
    a = chat("нет,нас минус два человек")
    assert "Сейчас" in a and "2" in a and old == chat.state(), a
    chat("3 гостей")
    assert chat.state()["n"] == 3
    chat("нет,нас минус два человек")
    assert chat.state()["n"] == 1


def test_model(chat, monkeypatch):
    calls = groq(monkeypatch)
    a = chat("1,314159265358979 гостейэ")
    assert "50" in a and not calls, a


def test_money(chat):
    chat("Нас трое, бюджет 12,5 тысяч, хотим курицу")
    assert chat.state()["budget"] == 12500 and chat.state()["n"] == 3


@pytest.mark.parametrize(
    "increase", ["УВЕЛИЧИТЬ?", "увеличь бюджет", "Да, увеличим", "поднять"]
)
def test_raise(chat, increase):
    chat("Азиатская кухня на двоих до 100 тенге")
    before = chat.state()
    a = chat(increase)
    assert "новый бюджет" in a and before == chat.state(), a
    a = chat("7000")
    d = chat.state()
    assert (
        d["budget"] == 7000 and d["n"] == 2 and d["r"] == 1 and d["step"] != "limit"
    ), a
