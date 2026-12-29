"""Independent grid from the reported categories. Not a copy of Claude's generator."""

from itertools import product
import pytest, bot, re
from stress_orders import connection, turn

INGREDIENTS = [
    (
        "курицы",
        "курицу",
        "chicken",
        r"куриц|курин|чикен|цыпл|наггет|крылыш|тауық|chicken",
    ),
    ("говядины", "говядину", "beef", r"говяд|говяж|телят|теляч|beef|сиыр"),
    ("свинины", "свинину", "pork", r"свин|бекон|ветчин|шошқа|pork"),
    ("баранины", "баранину", "lamb", r"баран|ягн[её]н|lamb|қой ет"),
    ("рыбы", "рыбу", "fish", r"рыб|лосос|с[её]мг|судак|тунц|тунец|балық|fish|форел"),
    (
        "морепродуктов",
        "морепродукты",
        "seafood",
        r"морепрод|кревет|кальмар|мидии|seafood",
    ),
]
DISHES = "плов донер пиццу бургер лагман рамен суп роллы суши шашлык салат манты кебаб пиде завтрак стейк дурум бешбармак куырдак еду".split()


@pytest.mark.parametrize(
    "dish,category,style", list(product(DISHES, range(6), range(8)))
)
def test_exclusions(connection, dish, category, style):
    gen, acc, key, pattern = INGREDIENTS[category]
    refusal = [
        f"без {gen}",
        f"{acc} не ем",
        f"не хотим {acc}",
        f"не едим {acc}",
        f"{acc} нельзя",
        f"не добавляй {acc}",
        f"исключи {acc}",
        f"только без {gen}",
    ][style]
    msg = f"Нас 4, бюджет 30000, хотим {dish}, {refusal}"
    d = {}
    a = turn(connection, d, msg)
    assert key not in d.get("protein", []), (msg, a)
    assert d.get("avoid") or d.get("blocked"), (msg, a)
    for k in list(d.get("cart", {})) + ([d["offer"]] if d.get("offer") else []):
        x = bot.items[k]
        assert key not in x["proteins"] and not re.search(pattern, x["text"]), (
            msg,
            a,
            x["name"],
        )
    if d.get("cart"):
        assert sum(d["cart"].values()) == 4 and bot.total(d["cart"]) <= 30000, (msg, a)
    else:
        assert (
            "нет" in a.lower()
            or "не наш" in a.lower()
            or d.get("blocked")
            or d.get("step") == "limit"
        ), (msg, a)
