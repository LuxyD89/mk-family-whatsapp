from test_v47 import chat, groq, T
from test_family import FAMILY, UPDATE
import pytest, bot, app, sqlite3, swap

START = "Салам, нас будет человек десять, бюджет примерно 35 тысяч тенге. Хотим вкусно и сытно поесть, желательно азиатскую кухню. Трое не едят острое. Предложи два варианта — максимально разнообразный и максимально экономный. Объясни разницу и сколько останется денег с учётом доставки в Нур-Сити."
AGAIN = "Я же попросил два варианта. Где экономный? Покажи оба набора, сравни их стоимость и объясни, сколько я сэкономлю. Корзину пока не меняй."
EDIT = "Беру первый вариант. Но двое передумали приходить, поэтому нас теперь восемь, а бюджет сократился до 28 тысяч тенге. Добавь каждому по соку Пико, кроме одного человека. Сохрани разнообразие блюд и пересчитай окончательную стоимость с доставкой в Нур-Сити. Если не укладываемся, предложи замену."
SWAP = "Почему ты добавил Вулкан? Я его не просил. Убери его и замени одной порцией жареного риса с курицей. Остальные позиции не трогай. Сколько получится?"
READ = "Покажи мою текущую корзину, количество гостей, бюджет и остаток денег. Ничего не изменяй."
ADDRESS = "Адрес Тестовая 7, доставьте через 20 минут. Оплачу через Kaspi. Сколько окончательно нужно заплатить и когда привезут заказ?"

UPDATED = {"MK068": 3, "MK063": 2, "MK072": 2, "MK085": 1, "MK095": 7}


def build(chat, again=False):
    a = chat(START)
    assert all(
        x in a
        for x in [
            "30 100",
            "17 900",
            "12 200",
            "Нур-Сити",
            "бесплатная доставка",
            "Экономный",
        ]
    ), a
    if again:
        assert "17 900" in chat(AGAIN)
    a = chat(EDIT)
    d = chat.state()
    assert (
        all(x in a for x in ["Вулкан", "50 ₸", "28 050", "27 050", "950 ₸"])
        and "Предварительный" not in a
    ), a
    assert (d["n"], d["budget"], d["cart"], d["area_name"]) == (
        8,
        28000,
        UPDATED,
        "Нур-Сити",
    )
    assert bot.items["MK085"]["spiciness"] == "неострое"


@pytest.mark.parametrize("again", [False, True])
@pytest.mark.parametrize("ai", [False, True])
def test_live_chain(chat, monkeypatch, again, ai):
    if ai:
        groq(monkeypatch, limit=15)
    build(chat, again)
    a = chat(SWAP)
    assert all(
        x in a
        for x in [
            "потому что",
            "28 050",
            "50 ₸",
            "Увеличить бюджет",
            "Корзину не менял",
        ]
    ), a
    a = chat(READ)
    assert all(
        x in a for x in ["Гостей — 8", "28 000", "950 ₸", "27 050", "7 × Сок Пико"]
    ), a
    assert chat.state()["cart"] == UPDATED and chat.state()["budget"] == 28000
    chat("Да")
    assert chat.state()["cart"] == UPDATED


@pytest.mark.parametrize(
    "answer", ["Да", "Нет", "Да?", "не надо", "Нет, спасибо", "👍"]
)
def test_consent(chat, answer):
    build(chat)
    chat(SWAP)
    a = chat(answer)
    d = chat.state()
    if answer == "Да":
        assert d["budget"] == 28050 and d["cart"] == {
            "MK068": 3,
            "MK063": 3,
            "MK072": 2,
            "MK095": 7,
        }, a
    else:
        assert d["budget"] == 28000 and d["cart"] == UPDATED, a
    with sqlite3.connect(app.db) as c:
        assert not c.execute("SELECT * FROM operations").fetchall()


@pytest.mark.parametrize("price,available", [(2900, 1), (2790, 0)])
def test_stale(chat, price, available):
    build(chat)
    chat(SWAP)
    with sqlite3.connect(app.db) as c:
        c.execute("INSERT INTO prices VALUES ('MK063',?,?)", (price, available))
    a = chat("Да")
    assert chat.state()["budget"] == 28000 and chat.state()["cart"] == UPDATED, a


@pytest.mark.parametrize(
    "edit",
    [
        "А если нас теперь восемь, бюджет 28000, добавь каждому по соку Пико?",
        "Только покажи. " + EDIT,
        EDIT + " Корзину пока не меняй.",
    ],
)
def test_preview(chat, edit):
    chat(START)
    old = chat.state()
    a = chat(edit)
    assert chat.state()["cart"] == old["cart"] and chat.state()["budget"] == 35000, a


def test_address(chat):
    chat(FAMILY)
    chat(UPDATE)
    a = chat(ADDRESS)
    d = chat.state()
    assert (
        d.get("pay") == "Kaspi"
        and d.get("address") == "Тестовая 7"
        and d.get("step") == "time"
        and "28 920" in a
        and "60 минут" in a
    ), a
    a = chat("подходит")
    assert (
        chat.state().get("step") == "confirm" and "Kaspi" in a and "Тестовая 7" in a
    ), a


def test_wa(chat, monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "test" * 12)
    monkeypatch.setenv("VONAGE_WHATSAPP_FROM", "15550000001")
    sent = []
    monkeypatch.setattr(app, "send_text", lambda phone, text: sent.append(text))
    for i, msg in enumerate([START, EDIT, SWAP, READ]):
        payload = dict(
            channel="whatsapp",
            message_type="text",
            text=msg,
            message_uuid=str(i),
            to="15550000001",
            **{"from": "15550000002"}
        )
        app.v_send(payload)
        app.v_send(payload)
    assert (
        len(sent) == 4
        and "Экономный" in sent[0]
        and "27 050" in sent[1]
        and "28 050" in sent[2]
        and "950 ₸" in sent[3]
    ), sent
