from test_v47 import chat
from test_party import PARTY
import bot, pytest, sqlite3, app, json


@pytest.mark.parametrize(
    "seed", ["", "Заново", "Нас шестеро, бюджет 18000 тенге, хотим турецкую кухню"]
)
@pytest.mark.parametrize("choice", ["1", "2", "беру первый вариант", "давай второй"])
def test_flow(chat, seed, choice):
    if seed:
        chat(seed)
    chat(PARTY)
    d = chat.state()
    cart = d["pending"]["after" if choice in ("2", "давай второй") else "before"]
    for msg in [
        choice,
        "Доставка",
        "по городу",
        "Тестовая 7",
        "Да, время подходит",
        "Kaspi",
        "потверждаю",
    ]:
        a = chat(msg)
        print(msg, a[:120], chat.state().get("step"))
        if chat.state().get("step") == "fee":
            chat("Да")
    with sqlite3.connect(app.db) as c:
        row = c.execute("select body from operations").fetchall()
        assert len(row) == 1 and json.loads(row[0][0])["cart"] == cart, a


@pytest.mark.parametrize(
    "phrase",
    [
        "восемь человек",
        "человек восемь",
        "человек 8",
        "8 человек",
        "нас восемь",
        "нас 8",
        "гостей примерно восемь",
        "на восьмерых",
        "будет 8 гостей",
        "8 чел",
        "нас будет человек восемь",
        "нас примерно 8",
        "нас около восьми",
        "компания из восьми человек",
        "человек где-то восемь",
        "восьмером",
        "человек 8-9",
    ],
)
def test_variants(chat, phrase):
    chat("Нас шестеро, бюджет 18000 тенге, хотим турецкую кухню")
    a = chat(PARTY.replace("человек восемь", phrase))
    d = chat.state()
    if phrase == "человек 8-9":
        assert "колько" in a
    else:
        assert (d.get("n"), d.get("budget"), d.get("r")) == (8, 25000, 1), a[:65]


def test_range_reply(chat):
    assert "сколько" in chat(PARTY.replace("человек восемь", "человек 8-9"))
    a = chat("9")
    d = chat.state()
    assert d["n"] == 9 and d["budget"] == 25000 and d["r"] == 1, a
