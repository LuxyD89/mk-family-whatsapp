"""Offline parameterized regression suite. Invoke explicitly with pytest stress_orders.py.
Each case starts with a fresh copy of an order and runs the shared chat dispatcher.
No network access, real payment, operator credentials or external database required.
"""

from copy import deepcopy
from datetime import datetime
from itertools import product
import sqlite3
import pytest
import app
import bot
from test_chain import START, READ
from test_family import FAMILY

T = datetime(2026, 12, 27, 13, 10)
ZONES = [
    ("по городу", "city", 7000),
    ("в Нур-Сити", "suburb", 15000),
    ("в Заречный", "suburb", 15000),
]
JUICE = [
    ("соку Пико", "MK095", 590),
    ("спрайту", "MK093", 950),
    ("фанте", "MK097", 950),
    ("воде", "MK096", 590),
]
OPTIONS = [
    ("каждому", 0),
    ("всем кроме одного", 1),
    ("каждому кроме двоих", 2),
    ("каждому за исключением 1", 1),
]


@pytest.fixture(scope="module")
def connection():
    with sqlite3.connect(":memory:") as c:
        for stmt in app.schema + app.service.DDL:
            c.execute(stmt)
        yield c
    c.close()


def turn(c, d, msg):
    d["kk"] = bot.language(msg, d.get("kk", False))
    answer = app.with_history(c, "local", d, msg, T)
    assert answer and not d.get("event"), (msg, answer)
    return answer


@pytest.fixture(scope="module")
def wok(connection):
    d = {}
    a = turn(connection, d, START)
    assert "17 900" in a and "30 100" in a
    return d


@pytest.fixture(scope="module")
def family(connection):
    d = {}
    turn(connection, d, FAMILY)
    assert d["children"] == 3
    return d


def price(cart):
    return sum(bot.items[k]["price_kzt"] * qty for k, qty in cart.items())


@pytest.mark.parametrize(
    "n,variant,drink,zone,portion",
    list(product(range(3, 51), [1, 2], range(4), range(3), range(4))),
)
def test_resize(connection, wok, n, variant, drink, zone, portion):
    d = deepcopy(wok)
    label, key, unit = JUICE[drink]
    place, z, threshold = ZONES[zone]
    audience, minus = OPTIONS[portion]
    limit = n * 4400
    which = "первый" if variant == 1 else "второй"
    msg = f"Беру {which} вариант. Нас теперь {n}, бюджет {limit} тенге. Добавь {audience} по {label}. Доставка {place}."
    answer = turn(connection, d, msg)
    cart = d["cart"]
    assert (d["n"], d["budget"], d["zone"], cart.get(key)) == (
        n,
        limit,
        z,
        n - minus,
    ), (msg, answer)
    assert sum(cart.values()) == 2 * n - minus
    expected = (
        (3190 * ((n + 2) // 3) + 2790 * ((n + 1) // 3) + 2990 * (n // 3))
        if variant == 1
        else 1790 * n
    )
    subtotal = expected + (n - minus) * unit
    assert price(cart) == subtotal, (msg, answer)
    assert all(bot.items[k]["restaurant"] == "Wok Point" for k in cart)
    final = subtotal + (600 if subtotal < threshold else 0)
    assert bot.cash(final) in answer and bot.cash(limit - final) in answer, (
        answer,
        final,
    )
    before = cart.copy()
    info = turn(connection, d, READ)
    assert (
        d["cart"] == before
        and bot.cash(final) in info
        and bot.cash(limit) in info
        and f"Гостей — {n} " in info
    ), info


@pytest.mark.parametrize(
    "n,kids,kind,place", list(product(range(6, 36), range(1, 6), range(4), range(3)))
)
def test_children(connection, family, n, kids, kind, place):
    d = deepcopy(family)
    who, qty = [
        ("только детям", kids),
        ("каждому взрослому", n - kids),
        ("всем", n),
        ("каждому кроме одного", n - 1),
    ][kind]
    zone, z, threshold = ZONES[place]
    msg = f"Нас теперь {n}, из них {kids} детей. Бюджет {n*4000} тенге. Добавь {who} по айрану. Доставка {zone}."
    a = turn(connection, d, msg)
    assert (d["n"], d["children"], d["cart"].get("MK044"), d["zone"]) == (
        n,
        kids,
        qty,
        z,
    ), (msg, a)
    assert sum(d["cart"].values()) == n + qty and bot.cash(price(d["cart"])) in a
    assert all(
        bot.items[k]["spiciness"] == "неострое"
        for k in d["cart"]
        if bot.items[k]["kind"] == "main"
    )


@pytest.mark.parametrize(
    "n,bad,unit",
    list(
        product(
            range(1, 51),
            ["-1", "0", "51", "1.5", "2,5", "3/4"],
            ["донера", "порции", "айрана", "пиццы"],
        )
    ),
)
def test_reject(connection, family, n, bad, unit):
    d = deepcopy(family)
    a = turn(connection, d, f"Нас {n}, добавь {bad} {unit}")
    assert "50" in a and d == family, a


@pytest.mark.parametrize(
    "n,mode,delta,verb",
    list(
        product(
            range(1, 33),
            range(4),
            [-50, -1, 0, 50],
            ["Замени", "Поменяй", "Смени", "Замени пожалуйста"],
        )
    ),
)
def test_exchange(connection, n, mode, delta, verb):
    qty = [1, max(1, n // 2), n, max(1, n - 1)][mode]
    count = mode + 1
    target = 1790 * (n - qty) + 2790 * qty + 590 * count
    d = dict(
        r=1,
        n=n,
        step="mode",
        budget=target + delta,
        cart={"MK085": n, "MK095": count},
        offered=True,
        kk=False,
    )
    before = deepcopy(d)
    a = turn(
        connection,
        d,
        f"{verb} {qty} Вулкан на жареный рис с курицей. Остальные позиции не трогай. Сколько получится?",
    )
    assert bot.cash(target) in a and d["cart"]["MK095"] == count, a
    if delta < 0:
        assert d["cart"] == before["cart"] and bot.cash(-delta) in a, a
        turn(connection, d, "Нет" if delta == -1 else "Да")
        if delta == -1:
            assert d["cart"] == before["cart"] and d["budget"] == target - 1
            return
    assert (
        d["cart"].get("MK063") == qty
        and d["cart"].get("MK085", 0) == n - qty
        and d["budget"] >= target
    ), (d, a)


@pytest.mark.parametrize(
    "n,value,kind", list(product(range(1, 51), [0, 1, 2, 3], range(3)))
)
def test_kazakh(connection, family, n, value, kind):
    d = deepcopy(family)
    qty = value + 1
    limit = n * 4000 + qty * 690
    loc = ["Нұр-Ситиге", "Заречныйға", "Келешекке"][kind]
    msg = f"Біз енді {n} адамбыз, балаларсыз. Бюджет {limit} теңге. {qty} айран қос. {loc} жеткізу."
    a = turn(connection, d, msg)
    assert (
        d["kk"]
        and d["n"] == n
        and d["children"] == 0
        and d["cart"].get("MK044") == qty
        and d["zone"] == "suburb"
        and d["area_name"] == ["Нур-Сити", "Заречный", "Келешек"][kind]
        and "бюджет" in a.lower()
    ), (msg, a)


@pytest.mark.parametrize("n,case,zone", list(product(range(3, 51), range(6), range(3))))
def test_readonly(connection, wok, n, case, zone):
    d = deepcopy(wok)
    guard = [
        "Только покажи",
        "А если",
        "Не меняй корзину",
        "Пока не оформляй",
        "Представим",
        "Допустим",
    ][case]
    msg = f"{guard}. Беру первый вариант. Нас теперь {n}, бюджет {4000*n}. Добавь каждому по соку Пико. Доставка {ZONES[zone][0]}."
    a = turn(connection, d, msg)
    assert d == wok and "Корзину не менял" in a and bot.cash(4000 * n) in a, (msg, a)
