from test_v47 import chat
import bot, pytest

PARTY = "Брат, у нас сегодня небольшая вечеринка, человек восемь, денег где-то 25 тысяч. Хочется чего-нибудь необычного из азиатской кухни, чтобы все нормально наелись. Какие варианты посоветуешь и почему?"


@pytest.mark.parametrize("saved", [False, True])
def test_party(chat, saved):
    if saved:
        chat("Нас шестеро, бюджет 18000 тенге, хотим турецкую кухню")
    a = chat(PARTY)
    d = chat.state()
    print(a)
    assert (
        "Wok Point" in a
        and "25 000" in a
        and "онигири" not in a.lower()
        and "18 000" not in a
    )
    assert sum(d["cart"].values()) == 8 and bot.total(d["cart"]) <= 25000
    assert d["n"] == 8 and d["budget"] == 25000 and d["r"] == 1


def test_model_and_undo(chat, monkeypatch):
    from test_v47 import groq

    chat("Нас шестеро, бюджет 18000 тенге, хотим турецкую кухню")
    old = chat.state()["cart"]
    groq(monkeypatch)
    assert "Wok Point" in chat(PARTY)
    chat("Верни как было")
    assert chat.state()["cart"] == old


def test_block_remains(chat):
    chat("Нас шестеро, бюджет 18000 тенге, хотим турецкую кухню")
    chat("Аллергия на арахис")
    chat(PARTY)
    assert chat.state()["blocked"] and chat.state()["n"] == 6


@pytest.mark.parametrize(
    "words,n",
    [
        ("человек восемь", 8),
        ("человек 7", 7),
        ("гостей примерно десять", 10),
        ("людей около пяти", 5),
    ],
)
def test_number(words, n):
    assert bot.number(words) == n


def test_why(chat):
    chat("Нас шестеро, бюджет 18000 тенге, хотим турецкую кухню")
    d = chat.state()
    assert "Taksim" in chat("Почему этот вариант?")
    assert d["cart"] == chat.state()["cart"]
