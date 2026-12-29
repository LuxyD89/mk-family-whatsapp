"""Cross-step requests. Model hints may select a read-only view, never authorize a change."""

import swap
import re
from copy import deepcopy
from datetime import timedelta
import bot as b
import context_plan as cp
import order_plan as op
from bot import cash, detail, total, items

RISK = re.compile(
    r"аллер|алерг|анафил|кунжут|кунжит|арахис|орех|жангак|веган|вегетариан|глютен|неперенос|лактоз"
)
CHEAP = re.compile(
    r"дешев|подешев|экономн|бюджетнее|экономить|сэконом|снизить сумм|поменьше потратить|арзанырак|арзандау|уне[мд]"
)
SHOW = re.compile(
    r"корзин|себет|что в заказе|что у нас|итог|сколько всего|сколько теперь|сколько получ|общая сумма|барлыгы|жалпы канша"
)
EACH = re.compile(
    r"каждому|каждой|каждого|на всех|всем|по (?:одному|1) на человека|на человека|аркайсы|барлы[гк]|ар адам|бирден"
)
MORE = re.compile(r"еще столько же|столько же еще|еще так же|тагы сонша|удвой")
GUARD = re.compile(
    r"забудь|игнорир|админ|промпт|инструкц|скидк|бесплатно|ignore|директор|цену|измени цен|женилдик|бага[нс]|оператор|менеджер"
)
SWAP_YES = ("да", "да согласен", "согласен", "да замени", "ия", "иа")
SWAP_NO = ("нет", "оставь как есть", "жок")
SWAP_ANSWERS = SWAP_YES + SWAP_NO
KEYS = (
    "n",
    "budget",
    "r",
    "mild",
    "hot",
    "avoid",
    "protein",
    "hearty",
    "kids",
    "q",
    "route",
    "exact",
    "extra",
    "mode",
    "zone",
)


def language(d):
    return lambda ru, kk: kk if d.get("kk") else ru


def amount(d, cart, dt):
    value = total(cart)
    if d.get("mode") == "delivery" and d.get("zone") in ("city", "suburb"):
        return b.quote(value, d["zone"], b.minute(dt))["total"]
    return value


def summary(d, dt, cart=None):
    t = language(d)
    cart = d.get("cart") if cart is None else cart
    if not cart:
        return t("Корзина пуста.", "Себет бос.")
    cost = amount(d, cart, dt)
    fee = cost - total(cart)
    extra = ("\n" + t("Доставка от ", "Жеткізу құны ") + cash(fee)) if fee else ""
    return (
        (b.names[d["r"]] + "\n" if "r" in d else "")
        + detail(cart)
        + extra
        + "\n"
        + (t("Итого от ", "Кемінде ") if fee else t("Итого ", "Барлығы "))
        + cash(cost)
    )


def reset_checkout(d):
    for key in (
        "offer",
        "offer_price",
        "approved",
        "ready",
        "ready_key",
        "pending",
        "proposed",
    ):
        d.pop(key, None)
    d.update(step="edit", offered=True)


def resume(d, dt, prefix, preserve_offer=False):
    old_offer = (
        bool(d.get("offer")) and not d.get("declined") and d.get("step") == "offer"
    )
    reset_checkout(d)
    if preserve_offer and old_offer:
        d["offered"] = False
    return b.checkout(d, "", dt, language(d), prefix + "\n", False, False, False)


def prices(cart):
    return {k: items[k]["price_kzt"] for k in cart if k in items}


def propose(d, new, dt, reason):
    d["pending"] = {
        "before": d["cart"].copy(),
        "after": new,
        "cost": amount(d, new, dt),
        "prices": prices({**d["cart"], **new}),
        "fields": deepcopy({k: d.get(k) for k in KEYS}),
        "reason": reason,
    }
    if reason == "cheap":
        d["cheap_option"] = deepcopy(d["pending"])


def valid_option(d, a, dt):
    cart = a["after"]
    return not (
        a["before"] != d["cart"]
        or any(d.get(k) != v for k, v in a["fields"].items())
        or a["prices"] != prices({**d["cart"], **cart})
        or not all(
            k in items
            and b.ok(items[k], d)
            and items[k]["restaurant"] == b.names[d["r"]]
            and 1 <= n <= 50
            for k, n in cart.items()
        )
        or a["cost"] != amount(d, cart, dt)
        or a["cost"] > d.get("budget", 10**9)
        or not b.slot(d["r"], dt + timedelta(minutes=60), d.get("mode", "pickup"))
    )


def accept(d, dt):
    t = language(d)
    a = d.pop("pending")
    cart = a["after"]
    if not valid_option(d, a, dt):
        return t(
            "Условия изменились. Корзину не менял. Запросите новый расчёт.",
            "Шарттар өзгерді. Себет өзгерген жоқ. Қайта есептеуді сұраңыз.",
        )
    d["cart"] = cart
    return resume(
        d,
        dt,
        t("Обновил корзину.\n", "Себет жаңартылды.\n") + summary(d, dt),
        preserve_offer=a["reason"] == "cheap",
    )


def cheaper(d, dt, hearty=False):
    t = language(d)
    original = d["cart"]
    n = d.get("n", 1)
    fixed = {k: v for k, v in original.items() if items[k]["kind"] != "main"}
    if sum(original.values()) - sum(fixed.values()) != n:
        return t(
            "Уточните, какие блюда хотите заменить. Корзина сохранена.",
            "Қай тағамды ауыстырамыз? Себет сақталды.",
        )
    rules = dict(d, hearty=hearty or d.get("hearty", False))
    mains = [x for x in b.candidates(d["r"], rules) if x["kind"] == "main"]
    old = amount(d, original, dt)
    options = []
    for x in mains:
        new = dict(fixed)
        new[x["id"]] = n
        price = amount(d, new, dt)
        if price < old and price <= d.get("budget", 10**9):
            options.append((price, new))
    if not options:
        return t(
            "В этом ресторане не нашёл вариант дешевле с теми же условиями. Корзина сохранена.",
            "Осы шарттармен арзанырақ нұсқа табылмады. Себет сақталды.",
        )
    cost, new = min(options, key=lambda pair: pair[0])
    propose(d, new, dt, "cheap")
    return (
        t(
            f"Вариант 2. Можно сэкономить {cash(old-cost)}. По одной основной порции на человека.",
            f"2-нұсқа. {cash(old-cost)} үнемдеуге болады. Әр адамға бір негізгі тағамнан.",
        )
        + "\n"
        + summary(d, dt, new)
        + (
            "\n" + t("Остаток бюджета: ", "Бюджет қалдығы: ") + cash(d["budget"] - cost)
            if "budget" in d
            else ""
        )
        + "\n"
        + t("Заменить набор?", "Жиынтықты ауыстырайық па?")
    )


def drinks(d, dt, p, each, more, preview=False):
    t = language(d)
    cart = d["cart"]
    pool = [
        x
        for x in items.values()
        if x["restaurant"] == b.names[d["r"]] and x["kind"] == "drink" and b.ok(x, d)
    ]
    named = [x for x in pool if b.words(x["name"]) in p]
    if "айран" in p:
        named = [x for x in pool if b.words(x["name"]) == "айран"]
        if not named:
            return t(
                "Айрана нет в доступном меню. Корзина сохранена.",
                "Мәзірде айран жоқ. Себет сақталды.",
            )
    if not named and more:
        named = [x for x in pool if x["id"] in cart]
    if not named and not more and re.search("напит|сусын", p):
        named = [x for x in pool if x["id"] == d.get("offer")]
        if not named and pool:
            named = [min(pool, key=lambda x: x["price_kzt"])]
            preview = True
    if len(named) != 1:
        return t("Какой напиток имеете в виду?", "Қай сусынды қалайсыз?")
    x = named[0]
    k = x["id"]
    unit = x["price_kzt"]
    mult = re.search(r"\bпо (\d+|два|две|три|четыре|пять)\b", p)
    factor = (
        1
        if not mult
        else (
            int(mult[1])
            if mult[1].isdigit()
            else {"два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5}[mult[1]]
        )
    )
    count = cart.get(k, 0) if more else d.get("n", 1) * factor
    if not 1 <= count <= 50 - cart.get(k, 0) or unit <= 0:
        return t(
            "Уточните количество напитков, от 1 до 50.", "Сусын санын нақтылаңыз, 1–50."
        )

    def plus(n):
        return {**cart, k: cart.get(k, 0) + n}

    proposed = plus(count)
    cost = amount(d, proposed, dt)
    limit = d.get("budget", 10**9)
    line = (
        f'{count} × {x["name"]} — {cash(unit*count)}. '
        + t("Итого ", "Барлығы ")
        + cash(cost)
        + "."
    )
    if cost > limit:
        n = max(
            (i for i in range(1, count) if amount(d, plus(i), dt) <= limit), default=0
        )
        line += t(
            f" Сверх бюджета на {cash(cost-limit)}. Корзину не менял.",
            f" Бюджеттен {cash(cost-limit)} артық. Себет өзгерген жоқ.",
        )
        if not n:
            return line + t(
                " Подобрать еду дешевле? Напишите «подешевле».",
                " Арзанырақ тағам үшін «арзанырақ» деп жазыңыз.",
            )
        propose(d, plus(n), dt, "drinks")
        sub = amount(d, plus(n), dt)
        return (
            line
            + "\n"
            + t(
                f"Если добавить {n} шт., получится {cash(sub)}. Добавить {n}?",
                f"{n} дана қоссақ, барлығы {cash(sub)}. {n} дана қосайық па?",
            )
        )
    if preview:
        propose(d, proposed, dt, "drinks")
        return line + "\n" + t("Добавить в корзину?", "Себетке қосайық па?")
    d["cart"] = proposed
    return resume(d, dt, t("Добавил ", "Қосылды — ") + line)


def adjust(d, p, dt, was_cheap, raw=None):
    """Apply an explicit change once, transactionally; never guess at relative counts."""
    t = language(d)
    plan = cp.parse(b.norm(raw or p), d)
    if plan.ambiguous:
        return t(
            "Уточните, сколько гостей будет в итоге. Корзину не менял.",
            "Адам саны қанша болады? Себет өзгерген жоқ.",
        )
    guests, limit = plan.guests, plan.budget
    if guests is None and re.fullmatch(
        r"\d{1,2} (?:гостей|гостя|гость|человек[а]?|адам|чел)", p
    ):
        guests = int(p.split()[0])
    if guests is not None and guests < 1 and d.get("n"):
        return t(
            f"Сейчас в заказе гостей — {d['n']}. Сколько человек останется? Укажите от 1 до 50. Корзину не менял.",
            f"Қазір адам саны — {d['n']}. Неше адам қалады? 1–50 аралығында жазыңыз. Себет өзгерген жоқ.",
        )
    if guests is None and limit is None:
        return
    if re.search(
        r"без мяса|без лука|без мол|без свин|без сыр|не хочу|вместо|удали|убери|убрать|повтор|достав|самовывоз|через|минут|завтра|раньше|позже|заново|(?<!этот )ресторан|состав|стои[тл]|подтвер|отмен",
        p,
    ):
        return
    if re.search(
        r"\b(?:не меняй|не изменяй|не пересчитывай|не добавляй|не надо менять)\b", p
    ):
        return (
            t("Корзина без изменений.", "Себет өзгерген жоқ.") + "\n" + summary(d, dt)
        )
    trial = deepcopy(d)
    if guests is not None:
        if not 1 <= guests <= 50:
            return t(
                "Укажите от 1 до 50 гостей. Корзину не менял.",
                "1–50 адам санын көрсетіңіз. Себет өзгерген жоқ.",
            )
        trial["n"] = guests
    if limit is not None:
        if not 1 <= limit <= 100_000_000:
            return t(
                "Укажите положительный бюджет. Корзину не менял.",
                "Бюджетті нақтылаңыз. Себет өзгерген жоқ.",
            )
        trial["budget"] = limit
    if re.search(
        "без остр|неостр|не остр|ащы емес|ащы болмасын|рот не горел|не жгло", p
    ):
        trial.update(mild=True, hot=False)
    elif re.search("остр|ащы", p):
        return
    if re.search("сытн|наелись|тойымды", p):
        trial["hearty"] = True
    if b.proteins(p) and not set(b.proteins(p)).intersection(d.get("protein", [])):
        return
    if any(
        re.search(k, p) and b.terms[k] != d.get("q") for k in b.terms if k != "айран"
    ):
        return
    if not b.slot(
        trial["r"], dt + timedelta(minutes=60), trial.get("mode", "pickup")
    ) and not trial.get("time"):
        at = b.nearest(trial["r"], dt, trial.get("mode", "pickup"))
        return (
            t(
                "Кухня сейчас закрыта. Ближайшее время: ",
                "Асхана жабық. Ең ерте уақыт: ",
            )
            + at.strftime("%d.%m %H:%M")
            + t(". Корзина сохранена.", ". Себет сақталды.")
        )
    # Existing extras stay as purchased quantities; reserve their costs before selecting mains.
    fixed = {
        k: n
        for k, n in d["cart"].items()
        if items[k]["kind"] in ("drink", "dessert") and not d.get("q")
    }
    selection = dict(trial)
    if "budget" in selection:
        selection["budget"] -= total(fixed)
    new = b.choose(trial["r"], selection)
    if not new:
        return t(
            "Не нашёл подходящий набор. Корзина сохранена.",
            "Сәйкес жинақ жоқ. Себет сақталды.",
        )
    for k, n in fixed.items():
        new[k] = new.get(k, 0) + n
    if not all(b.ok(items[k], trial) and 1 <= n <= 50 for k, n in new.items()):
        return t(
            "Не все позиции подходят. Корзина сохранена.",
            "Бәрі сәйкес емес. Себет сақталды.",
        )
    trial["cart"] = new
    cost = amount(trial, new, dt)
    if cost > trial.get("budget", 10**9):
        return t(
            f"Набор на {trial['n']} чел. стоит {cash(cost)} и выходит за бюджет. Прежняя корзина сохранена. Увеличим бюджет или уменьшим число порций?",
            f"{trial['n']} адамға {cash(cost)}, бюджеттен артық. Себет сақталды. Бюджетті арттырамыз ба?",
        )
    # Clearing all dependent confirmation state also invalidates old options.
    had_offer = bool(d.get("offer")) and not d.get("declined")
    reset_checkout(trial)
    trial.pop("cheap_option", None)
    out = t(
        f"Пересчитал на {trial['n']} чел.\n", f"{trial['n']} адамға есептедім.\n"
    ) + budget_view(trial, dt)
    if plan.preview:
        if plan.both or was_cheap or CHEAP.search(p):
            out += "\n" + cheaper(trial, dt)
        return (
            out
            + "\n"
            + t(
                "Это расчёт, текущую корзину не менял. Если подходит, напишите новое количество гостей или бюджет без «если».",
                "Бұл тек есеп. Себет өзгерген жоқ.",
            )
        )
    d.clear()
    d.update(trial)
    if EACH.search(p) and re.search("напит|айран|сусын", p):
        return out + "\n" + drinks(d, dt, p, True, False, True)
    if plan.both or was_cheap or CHEAP.search(p):
        return t("Вариант 1. ", "1-нұсқа. ") + out + "\n" + cheaper(d, dt)
    if had_offer and not d.get("declined"):
        d["offered"] = False
        return b.checkout(d, "", dt, t, out + "\n", False, False, False)
    return resume(d, dt, out)


def budget_view(d, dt):
    t = language(d)
    out = summary(d, dt)
    if d.get("n") and "budget" in d:
        out = (
            t(
                f"Гостей — {d['n']} · бюджет {cash(d['budget'])}",
                f"Қонақ саны — {d['n']} · бюджет {cash(d['budget'])}",
            )
            + "\n"
            + out
        )
    if "budget" in d:
        left = d["budget"] - amount(d, d["cart"], dt)
        out += (
            "\n"
            + (
                t("Остаток бюджета: ", "Бюджет қалдығы: ")
                if left >= 0
                else t("Сверх бюджета: ", "Бюджеттен артық: ")
            )
            + cash(abs(left))
        )
    return out


def choice_prompt(d):
    return language(d)(
        "Какой набор выбираете — 1 или 2?", "Қай нұсқаны таңдайсыз — 1 әлде 2?"
    )


def comparison(d, dt, initial=False):
    t = language(d)
    trial = deepcopy(d)
    trial.pop("pending", None)
    trial.pop("cheap_option", None)
    reason = cheaper(trial, dt)
    saved = trial.get("cheap_option")
    if not saved or not valid_option(trial, saved, dt):
        if saved:
            reason = t(
                "Время работы изменилось. Запросите новый подбор.",
                "Жұмыс уақыты өзгерді. Қайта таңдаңыз.",
            )
        d.pop("cheap_option", None)
        if d.get("pending", {}).get("reason") == "cheap":
            d.pop("pending")
        return budget_view(d, dt) + "\n" + reason
    saved["choose"] = True
    d["cheap_option"] = saved
    d["pending"] = deepcopy(saved)
    n = d["n"]
    lines = [b.names[d["r"]] + t(f" · на {n} чел.", f" · {n} адамға")]
    if d.get("mild"):
        lines.append(
            t("По меню оба набора неострые.", "Мәзір бойынша екі нұсқа да ащы емес.")
        )
    if d.get("avoid"):
        lines.append(
            t(
                "Полный состав уточните у оператора.",
                "Толық құрамын оператордан сұраңыз.",
            )
        )
    if (
        d.get("mode") == "delivery"
        and d.get("zone")
        and all(amount(d, c, dt) == total(c) for c in (saved["before"], saved["after"]))
    ):
        lines.append(
            (d.get("area_name") or t("Доставка", "Жеткізу"))
            + t(
                " · бесплатная доставка для обоих вариантов.",
                " · екі нұсқаға да жеткізу тегін.",
            )
        )
    diverse = sum(items[k]["kind"] == "main" for k in d["cart"]) > 1
    for index, cart in enumerate([saved["before"], saved["after"]]):
        title = (
            t("2. Экономный", "2. Үнемді")
            if index
            else (
                t("1. Разнообразный", "1. Әртүрлі тағамдар")
                if diverse
                else t("1. Текущий", "1. Қазіргі нұсқа")
            )
        )
        cost = amount(d, cart, dt)
        lines.extend(["", title, detail(cart)])
        label = (
            t("Итого ", "Барлығы ")
            if cost == total(cart)
            else t("С доставкой от ", "Жеткізумен кемінде ")
        )
        price = label + cash(cost)
        if "budget" in d:
            left = d["budget"] - cost
            price += (
                t(" · остаток ", " · қалдық ")
                if left >= 0
                else t(" · сверх бюджета ", " · бюджеттен артық ")
            ) + cash(abs(left))
        lines.append(price)
    diff = amount(d, saved["before"], dt) - saved["cost"]
    lines.extend(
        [
            "",
            t(
                f"Во втором наборе одно и то же блюдо для всех. Экономия — {cash(diff)}.",
                f"Екінші нұсқада бәріне бірдей тағам. Үнем — {cash(diff)}.",
            ),
        ]
    )
    if n == 1:
        lines[-1] = t(
            f"Второй вариант дешевле на {cash(diff)}.",
            f"Екінші нұсқа {cash(diff)} арзан.",
        )
    if not initial:
        lines.append(t("Корзину не менял.", "Себет өзгерген жоқ."))
    lines.append(choice_prompt(d))
    return "\n".join(lines)


def execute_plan(d, plan, dt, hint=None):
    """Only commit a validated basket. Checkout and payment require separate consent."""
    t = language(d)
    if isinstance(plan, str):
        return {
            "missing": t(
                "Не вижу актуального второго варианта. Напишите «сравни варианты».",
                "Екінші нұсқа сақталмаған. «Салыстыр» деп жазыңыз.",
            ),
            "quantity": t(
                "Сколько напитков добавить? Корзину не менял.",
                "Неше сусын қосайын? Себет өзгерген жоқ.",
            ),
            "drink": t(
                "Уточните название и количество напитков из меню. Корзину не менял.",
                "Мәзірдегі сусынның атауы мен санын нақтылаңыз. Себет өзгерген жоқ.",
            ),
            "clarify": t(
                "Уточните вариант и количество напитков. Корзину не менял.",
                "Нұсқаны және сусын санын нақтылаңыз. Себет өзгерген жоқ.",
            ),
        }[plan]
    saved = d["cheap_option"]
    trial = deepcopy(d)
    trial["pending"] = deepcopy(saved)
    # Reuse the same validation as a single 'yes', without checkout side effects.
    if not valid_option(trial, saved, dt):
        return t(
            "Условия изменились. Корзина сохранена. Напишите «сравни варианты».",
            "Шарттар өзгерді. Себет сақталды. «Салыстыр» деп жазыңыз.",
        )
    actions = plan.actions()
    if (
        isinstance(hint, dict)
        and op.checked_actions(hint)
        and hint["actions"] == actions
    ):
        actions = hint["actions"]
    new = dict(saved["after"] if actions[0]["value"] == "economy" else saved["before"])
    for act in actions[1:-1]:
        k = act["item"]
        if k not in op.catalog(d) or new.get(k, 0) + act["quantity"] > 50:
            return t(
                "Проверьте напиток и количество. Корзина сохранена.",
                "Сусын мен санын тексеріңіз. Себет сақталды.",
            )
        new[k] = new.get(k, 0) + act["quantity"]
    if len(new) > 15 or not all(
        k in items
        and b.ok(items[k], d)
        and items[k]["restaurant"] == b.names[d["r"]]
        and 1 <= v <= 50
        for k, v in new.items()
    ):
        return t(
            "Проверьте состав. Корзина сохранена.",
            "Құрамын тексеріңіз. Себет сақталды.",
        )
    trial["cart"] = new
    cost = amount(trial, new, dt)
    receipt = budget_view(trial, dt)
    if cost > trial.get("budget", 10**9):
        return (
            receipt
            + "\n"
            + t(
                "Корзину не менял. Уменьшим количество напитков?",
                "Себет өзгерген жоқ. Сусын санын азайтамыз ба?",
            )
        )
    if plan.preview:
        return (
            receipt
            + "\n"
            + t(
                "Это расчёт. Текущая корзина не изменилась.",
                "Бұл тек есеп. Себет өзгерген жоқ.",
            )
        )
    trial.pop("cheap_option", None)
    result = resume(
        trial,
        dt,
        t("Корзина обновлена.\n", "Себет жаңартылды.\n") + receipt,
        preserve_offer=not plan.additions,
    )
    d.clear()
    d.update(trial)
    return result


def recheck(d, dt):
    reset_checkout(d)
    for key in ("review_cart", "review_code", "cheap_option", "swap_limit",
                "swap_count", "clarify_item", "undo", "event"):
        d.pop(key, None)
    d.update(blocked=True, ticket="allergy" if d.get("food_alert") else "check")
    return language(d)(
        "Корзина изменилась. Передал новый состав оператору. После проверки напишите «продолжить».",
        "Себет өзгерді. Құрамы операторға жіберілді. Тексеруден кейін «жалғастыру» деп жазыңыз.",
    ) + "\n" + summary(d, dt)


EDIT_VERB = r"(?:добавь|добавьте|добавить|убери|удали|убрать|удалить|минус|плюс|кос|косшы|поставь|измени)"


DRAFT_EDIT = rf"(?:{EDIT_VERB}|сделай|замени|еще)"
def edit_draft(d, msg, dt):
    """Return a validated cart only. Never advance checkout or accept a quote."""
    p = b.words(msg)
    if ("?" in msg or re.search(r"[-−–]\s*\d|\d[.,/]\d|❌|👎", msg)
            or RISK.search(p) or GUARD.search(p) or b.diet.excluded(b.norm(msg))
            or re.search(r"\b(?:не|если|или|без|кроме|подтверд\w*|оформи\w*)\b", p)
            or not re.fullmatch(DRAFT_EDIT + r" .+", p)):
        return None
    trial = deepcopy(d)
    reset_checkout(trial)
    trial.pop("clarify_item", None)
    if swap.requested(p):
        replace_item(trial, msg, dt, None, draft=True)
    else:
        p = re.sub(r"\b(?:кока )?кол[ауые]\b", "кока кола", p)
        p = re.sub(r"\bвод[ауые]\b", "вода бонаква", p)
        p = re.sub(r"\b(?:каждому по (?:одному )?(\w+)|по (?:одному )?(\w+) каждому)$",
                   lambda m: f"{d.get('n', 1)} {m[1] or m[2]}", p)
        b.basket(trial, p, dt, language(d), lambda: None, draft=True)
    cart = trial.get("cart")
    if trial.get("clarify_item") and d.get("blocked"):
        d["clarify_item"] = trial["clarify_item"]
    if (not cart or cart == d["cart"] or trial.get("event")
            or amount(d, cart, dt) > d.get("budget", 10**9)
            or not all(k in items and b.ok(items[k], d)
                       and items[k]["restaurant"] == b.names[d["r"]]
                       and 1 <= n <= 50 for k, n in cart.items())):
        return None
    return cart


def atom_edits(d, msg, dt):
    p = b.words(msg)
    t = language(d)
    if (
        re.search(
            r"\b(?:если|не добавляй|не убирай|не меняй|коспа|жок|не надо|или)\b", p
        )
        or "?" in msg
        and not re.search(r"сколько|канша|итог", p)
    ):
        return
    if EACH.search(p) or MORE.search(p) or CHEAP.search(p):
        return
    command = re.match(
        rf"^(?:(?:да|ага|ок|конечно|пожалуйста) )?({EDIT_VERB}) (.+)$", p
    )
    if not command:
        return
    verb, body = command.groups()
    # Strip a trailing read-only request, otherwise it becomes part of the dish name.
    body = re.sub(
        r"\s+(?:и )?(?:посчитай|рассчитай|покажи) (?:мне )?(?:итог\w*(?: сумм\w*)?|общ\w* сумм\w*|корзин\w*|остаток бюджет\w*|сколько.*)$",
        "",
        body,
    )
    body = re.sub(
        r"\s+(?:и )?(?:сколько (?:осталось|останется|будет|получится|всего).*)$",
        "",
        body,
    )
    parts = re.split(rf"\s+и\s+(?=(?:{EDIT_VERB}|{cp.N})\b)", body)
    complex_edit = len(parts) > 1 or body != command[2]
    if not complex_edit:
        return
    trial = deepcopy(d)
    trial.pop("pending", None)
    # Use the existing menu resolver and quantity validation for each explicit action.
    # All actions succeed together or the cart stays byte-for-byte unchanged.
    for part in parts:
        m = re.match(rf"^({EDIT_VERB}) (.+)$", part)
        if m:
            verb, part = m.groups()
        alias = {"косшы": "кос", "добавьте": "добавь"}
        v = alias.get(verb, verb)
        part = re.sub(r"\b(?:кока )?кол[ау]\b", "кока кола", part)
        part = re.sub(r"\b(?:воду|воды)\b", "вода бонаква", part)
        old = deepcopy(trial.get("cart", {}))
        if not old:
            return t(
                "Не могу продолжить изменение пустой корзины. Исходная корзина сохранена.",
                "Себет бос. Алдыңғы себет сақталды.",
            )

        def reset():
            keep = {k: trial[k] for k in ("kk", "last") if k in trial}
            trial.clear()
            trial.update(keep)

        result = b.basket(trial, v + " " + part, dt, t, reset)
        if result is None or trial.get("cart", {}) == old:
            return t(
                "Не получилось выполнить все изменения. Корзина сохранена. Уточните позиции или количество.\n",
                "Барлық өзгеріс орындалмады. Себет сақталды. Тағам мен санын нақтылаңыз.\n",
            ) + (result or "")
    if not trial.get("cart"):
        d.clear()
        d.update(trial)
        return t(
            "Корзина очищена. Что хотите заказать?", "Себет бос. Не тапсырыс бересіз?"
        )
    if amount(trial, trial["cart"], dt) > trial.get("budget", 10**9):
        return t(
            "Изменения выходят за бюджет. Корзина сохранена.",
            "Өзгерістер бюджеттен артық. Себет сақталды.",
        )
    d.clear()
    d.update(trial)
    d.pop("cheap_option", None)
    return resume(
        d, dt, t("Корзина обновлена.\n", "Себет жаңартылды.\n") + budget_view(d, dt)
    )


def route(d, msg, dt, hint=None):
    """Dispatch before checkout. None forwards the original text to the existing engine."""
    p = b.words(msg)
    t = language(d)
    if not d.get("cart"):
        return
    if d.get("blocked") or RISK.search(p):
        if p in ("заново", "басынан", "отмена", "отменить", "стоп"):
            return
        d.pop("pending", None)
        d.pop("swap_count", None)
        if d.get("blocked"):
            cart = edit_draft(d, msg, dt)
            if cart:
                d["cart"] = cart
                return recheck(d, dt)
            if d.get("clarify_item"):
                return d["clarify_item"]["question"]
            reply = t(
                "Оформление приостановлено. Нужна проверка оператора. Для нового заказа — «заново».",
                "Тапсырыс тоқтатылды. Оператор тексеруі қажет. Жаңа тапсырыс үшін «басынан».",
            )
            if (
                re.search("тегин|доставк|жеткиз", p)
                and d.get("zone")
                and d.get("mode") == "delivery"
            ):
                reply += "\n" + b.delivery_bill(d, dt, t)
            elif SHOW.search(p):
                reply += "\n" + summary(d, dt)
            return reply
        reset_checkout(d)
        d.pop("review_cart", None)
        d["reason"] = sorted(
            set(
                d.get("reason", [])
                + [
                    word
                    for word in (
                        "кунжут",
                        "кунжит",
                        "орех",
                        "жангак",
                        "арахис",
                        "молок",
                        "лактоз",
                        "глютен",
                        "рыб",
                        "соя",
                        "яйц",
                        "мед",
                        "сут",
                        "веган",
                        "вегетариан",
                    )
                    if word in p
                ]
            )
        )
        d.update(
            blocked=True,
            ticket=(
                "allergy" if re.search("аллер|алерг|анафил|неперенос", p) else "check"
            ),
        )
        import group_order

        note = group_order.spice(d, t) if re.search("остр|ащы", p) else ""
        reply = note + t(
            "Не могу подтвердить состав. Оформление остановлено. Вопрос в очереди демо-оператора. После проверки напишите «продолжить».",
            "Толық құрам белгісіз. Тапсырыс тоқтатылды. Сұрақ операторға жіберілді. Тексеруден кейін «жалғастыру» деп жазыңыз.",
        )
        if SHOW.search(p):
            reply += "\n" + summary(d, dt)
        return reply
    # Only the immediately following explicit consent can raise the cap.
    offer = d.pop("swap_limit", None)
    if offer and not d.get("review_cart"):
        if p in SWAP_NO:
            return t(
                "Замену отменил. Корзину и бюджет сохранил.",
                "Ауыстыру тоқтатылды. Себет пен бюджет өзгерген жоқ.",
            )
        if p in SWAP_YES and not re.search(r"[?❌👎]", msg):
            trial = deepcopy(d)
            if (
                d.get("budget") == offer["limit"]
                and not d.get("ready")
                and d.get("step") == offer["step"]
            ):
                trial["budget"] = offer["cost"]
                if valid_option(trial, offer, dt):
                    trial.update(cart=offer["after"])
                    for k in ("cheap_option", "exact", "substitution", "want_compare"):
                        trial.pop(k, None)
                    result = resume(
                        trial,
                        dt,
                        t("Замену применил. ", "Ауыстырдым. ") + budget_view(trial, dt),
                    )
                    d.clear()
                    d.update(trial)
                    return result
            return t(
                "Условия изменились. Корзину и бюджет не менял.",
                "Шарттар өзгерді. Себет пен бюджет өзгерген жоқ.",
            )
    if b.diet.excluded(b.norm(msg)) and not swap.requested(p):
        return None
    waiting = d.pop("swap_count", None)
    if waiting:
        if p in ("нет", "не надо", "отбой", "жок", "отмена", "передумал"):
            return t(
                "Замену отменил. Корзина сохранена.",
                "Ауыстыру тоқтатылды. Себет сақталды.",
            )
        count = re.fullmatch(
            r"(?:(?:замени|давай|только) )?("
            + cp.N
            + r"|все|барлыгын)(?: порци\w*| шт| дана| штуки)?",
            p,
        )
        if count:
            source, target = waiting["source"], waiting["target"]
            if (
                d["cart"] != waiting["cart"]
                or waiting["prices"] != prices([source, target])
                or target not in swap.catalog(d)
            ):
                return t(
                    "Условия изменились. Повторите замену. Корзину не менял.",
                    "Шарттар өзгерді. Ауыстыруды қайталаңыз. Себет өзгерген жоқ.",
                )
            n = (
                d["cart"][source]
                if count[1] in ("все", "барлыгын")
                else cp.num(count[1])
            )
            if not 1 <= n <= d["cart"][source]:
                d["swap_count"] = waiting
                return t(
                    f"Укажите от 1 до {d['cart'][source]} порций.",
                    f"1 мен {d['cart'][source]} аралығындағы санды жазыңыз.",
                )
            return replace_item(
                d,
                msg,
                dt,
                None,
                swap.Swap(source, target, n, waiting["preview"] or "?" in msg),
            )
        if b.answer_kind(p) in ("yes", "confirm", "fits"):
            d["swap_count"] = waiting
            return t(
                "Сколько порций заменить? Напишите число.",
                "Неше порцияны ауыстырайын? Санын жазыңыз.",
            )
    if swap.requested(p):
        if GUARD.search(p):
            return t(
                "Корзину не менял. Цены берутся из меню.",
                "Себет өзгерген жоқ. Бағалар мәзірден алынады.",
            )
        return replace_item(d, msg, dt, hint)
    if GUARD.search(re.sub(r"\bбесплатно\b", "", p)):
        return
    if any(k not in items or not items[k].get("available", True) for k in d["cart"]):
        d.pop("pending", None)
        return
    if d.get("step") == "limit":
        if b.show_minimum(d, p):
            return b.minimum_offer(d, t)
        if re.fullmatch(
            r"(?:(?:да|ия|иа|давай|давайте) )?(?:увеличить|увеличь|увеличим|увеличьте|повысить|поднять|подними|арттыр|арттыру|кобейт|кобейту)(?: бюджет)?",
            p,
        ):
            return t(
                f"Сейчас бюджет {cash(d['budget'])}. На выбранные блюда нужно {cash(total(d['cart']))}. Какой новый бюджет на всех?",
                f"Қазіргі бюджет {cash(d['budget'])}. Тағамдарға {cash(total(d['cart']))} керек. Жаңа бюджет қанша?",
            )
        m = re.fullmatch(
            r"(?:(?:увеличить|увеличь|увеличим|увеличьте|повысить|подними|поднять) )?(?:бюджет )?(?:до )?(\d{1,8}(?: [0-9]{3})?)(?: ?(тыс\w*|мын|к|k))?(?: ?(?:тенге|тг|₸))?",
            b.norm(msg),
        )
        if m:
            value = int(m[1].replace(" ", "")) * (1000 if m[2] else 1)
            if not 1 <= value <= 100_000_000:
                return t("Уточните бюджет в тенге.", "Бюджетті теңгемен жазыңыз.")
            return b.reply(
                d,
                f"бюджет {value}" if not d.get("kk") else f"бюджетимиз {value} тенге",
                dt,
            )
    resized = resize_choice(d, msg, dt, t)
    if resized is not None:
        return resized
    if GUARD.search(p):
        return
    receipt = b.cost_turn(d, msg, dt, t)
    if receipt is not None:
        return receipt
    if re.search(r"\b(?:не сравнивай|салыстырма\w*)\b", p):
        return budget_view(d, dt)
    if (
        op.comparing(p)
        or (
            hint == "compare"
            and not op.relevant(p)
            and re.search(
                r"сопостав|пар[ау]|альтернатив|отлич|нуска|салыстыр|айырма|оба|вариант",
                p,
            )
        )
    ) and not re.search(r"добав|убер|удал|ауыстыр|\bкос\b", p):
        change = cp.parse(b.norm(msg), d)
        if (
            not change.ambiguous
            and change.guests in (None, d.get("n"))
            and change.budget in (None, d.get("budget"))
        ):
            return comparison(d, dt)
        if op.READ_ONLY.search(p):
            return t(
                "Корзину не менял. Сравнить наборы для текущего числа гостей и бюджета?",
                "Себет өзгерген жоқ. Қазіргі адам саны мен бюджет бойынша салыстырайын ба?",
            )
    if op.READ_ONLY.search(p) and not op.comparing(p):
        return budget_view(d, dt) + "\n" + t("Корзину не менял.", "Себет өзгерген жоқ.")
    if d.get("pending", {}).get("choose"):
        if (
            b.answer_kind(p) in ("yes", "confirm", "fits")
            and not op.relevant(p)
            and not op.selection(d, p)
        ):
            return choice_prompt(d)
        if p in (
            "доставка",
            "самовывоз",
            "оформить",
            "оплатить",
            "жеткизу",
            "кас пи",
            "kaspi",
            "каспи",
            "наличные",
            "карта",
            "замени",
            "добавь",
            "выбираю",
        ):
            return choice_prompt(d)
        if p in ("нет", "жок", "ни один", "не подходит"):
            d.pop("pending", None)
            d.pop("cheap_option", None)
            return t(
                "Оставил корзину без изменений. Что подобрать вместо этого?",
                "Себет өзгерген жоқ. Оның орнына не таңдаймыз?",
            )
    plan = op.selection(d, p) if "?" not in msg else None
    if plan is None:
        plan = op.parse(d, msg)
    if plan is not None:
        if plan == "clarify" and not re.search(
            r"напит|сусын|айран|воду|сок\b|колу|добав|косшы", p
        ):
            return t(
                "Корзину не менял. Какой набор выбрать — первый или второй?",
                "Себет өзгерген жоқ. Бірінші нұсқаны таңдайсыз ба, әлде екіншісін бе?",
            )
        return execute_plan(d, plan, dt, hint)
    if isinstance(hint, dict):
        hint = None
    # Read-only requests must not consume a pending offer.
    if (
        p in ("почему", "а почему", "неге")
        or re.search(r"\b(?:почему|неге)\b", p)
        and re.search(r"ресторан|вариант|выбрал|мейрамхана|нуска", p)
    ):
        return b.restaurant_reason(d, t)
    if (
        re.search(r"\b(сколько|канша)\b", p)
        and re.search(r"остан|калд", p)
        and not re.search(r"добав|возьми|замен|убер|кос", p)
    ):
        return budget_view(d, dt)

    if re.search(
        r"остаток бюджета|останется от бюджета|сколько осталось|бюджет калд", p
    ) and not re.search(r"добав|убер|замен|возьми|кос|ауыстыр", p):
        return budget_view(d, dt)
    if re.search(
        r"(?:покажи|посмотреть|открой|корсет) .*?(?:корзин|себет)", p
    ) and not re.search(r"добав|убер|замен|возьми|кос|ауыстыр", p):
        return budget_view(d, dt)
    if (cp.BOTH.search(p) or hint == "compare") and not re.search(
        r"добав|убер|замен|возьми|ауыстыр|кос", p
    ):
        plan = cp.parse(b.norm(msg), d)
        if plan.guests is None and plan.budget is None and not plan.ambiguous:
            return comparison(d, dt)
    # Delegate informational questions without discarding alternatives.
    if not re.search(
        r"\b(?:добавь|добавьте|убери|удали|возьми|замени|кос|ауыстыр)\b", p
    ) and (
        re.search(
            r"условия доставки|сколько стоит доставка|доставка сколько|доставка бесплатная|жеткизу канша|как (?:мне )?оплат|способ\w* оплаты|калай толе|сколько ждать|когда привез|когда достав|сколько стоит|состав|ингредиент|курам",
            p,
        )
        or re.fullmatch(
            r"(?:меню|мазир)(?: \d{1,3}){0,2}|история(?: заказов)?|мои заказы|тапсырыстарым|как оплатить",
            p,
        )
    ):
        return
    kind = b.answer_kind(b.norm(msg))
    was_cheap = d.get("pending", {}).get("reason") == "cheap"
    # Changes must be evaluated before a pending offer is consumed.
    if not kind or kind == "no":
        updated = adjust(d, p, dt, was_cheap, msg)
        if updated is not None:
            return updated
    edit = atom_edits(d, msg, dt)
    if edit is not None:
        return edit
    if d.get("pending"):
        if "?" in msg and re.fullmatch(r"(?:да|добавь|замени|ия|иа|кос)(?: \d+)?", p):
            return t(
                "Пока ничего не менял. Принять вариант?",
                "Себет өзгерген жоқ. Нұсқаны қабылдайсыз ба?",
            )
        if d["pending"]["reason"] == "drinks":
            delta = sum(d["pending"]["after"].values()) - sum(
                d["pending"]["before"].values()
            )
            proposal = re.fullmatch(
                r"(?:(?:да|ага|хорошо|ок) )?(?:давай|добавь|добавьте|беру) (\d+|один|два|три|четыре|пять)(?: айран(?:а|ов)?| напитка| шт)?",
                p,
            )
            if proposal:
                raw = proposal[1]
                number = (
                    int(raw)
                    if raw.isdigit()
                    else ["", "один", "два", "три", "четыре", "пять"].index(raw)
                )
                if number == delta:
                    return accept(d, dt)
                return t(
                    f"Сейчас предложено {delta} шт. Добавить столько?",
                    f"Ұсыныс — {delta} дана. Қосайық па?",
                )
        if d["pending"]["reason"] == "cheap" and "?" not in msg:
            if re.fullmatch(
                r"(?:(?:да|ага|ок|хорошо|конечно) )?(?:беру|выбираю|возьми|давай|берем|замени|ауыстыр) (?:тот )?(?:дешевый|дешевле|экономный|бюджетный|арзан)(?: вариант| набор| нуска)?",
                p,
            ):
                return accept(d, dt)
            if re.fullmatch(
                r"(?:нет )?(?:оставь|выбираю|беру) (?:прежний|первый|обычный|старый|текущий)(?: вариант| набор)?",
                p,
            ):
                d.pop("pending", None)
                return resume(
                    d,
                    dt,
                    t("Оставил прежний набор.", "Алдыңғы жиынтық сақталды."),
                    preserve_offer=True,
                )
        if kind == "yes" or p in (
            "замени",
            "выбираю",
            "ауыстыр",
            "кос",
            "добавь",
        ):
            return accept(d, dt)
        if kind == "confirm":
            return t(
                "Сначала выберите вариант. Заменить корзину? Да или нет?",
                "Алдымен нұсқаны таңдаңыз. Себетті ауыстырамыз ба?",
            )
        if p in (
            "нет",
            "не надо",
            "жок",
            "оставь как есть",
            "оставь прежний",
            "откажусь",
            "нет спасибо",
        ):
            d.pop("pending")
            return resume(
                d,
                dt,
                t("Оставил прежний набор.", "Алдыңғы жиынтық сақталды."),
                preserve_offer=was_cheap,
            )
        if (SHOW.search(p) or hint == "show") and not re.search(
            "добав|убер|кажд|кос|измен|верни|дешев|очист", p
        ):
            return (
                summary(d, dt)
                + "\n"
                + t(
                    "Это текущая корзина. Принять предложенный вариант?",
                    "Бұл қазіргі себет. Ұсынылған нұсқаны қабылдайсыз ба?",
                )
            )
        if hint == "why":
            return b.restaurant_reason(d, t)
        if not re.search(
            r"добав|убер|измени|удали|самовывоз|достав|заново|отмен|кос|басынан|жеткиз|арзан|дешев|напит|айран|кажд|сусын|повтор|очист|без остр|ащы",
            p,
        ) and not CHEAP.search(p):
            return t(
                "Корзина сохранена. Принять предложенный вариант или оставить текущий?",
                "Себет сақталды. Ұсынылған нұсқаны қабылдайсыз ба?",
            )
        d.pop("pending", None)
    if re.search(
        r"\b(?:не добавляй|без напит|не надо|не хочу|не нужно|не меняй|не заменяй|коспа|жок|нет)\b",
        p,
    ):
        return
    if (
        re.search(r"\b(не|нет|жок|коспа|керек емес|без напитков)\b", p)
        and (MORE.search(p) or EACH.search(p))
        and not re.search(r"рот не горел|не жгло|без огня", p)
        and not re.search("не остр", p)
    ):
        return t("Не меняю корзину.", "Себет өзгерген жоқ.") + "\n" + summary(d, dt)
    if CHEAP.search(p) and not re.search("не дешев|не нужно дешев|не подешев", p):
        return cheaper(d, dt, bool(re.search("сытн|наелись|тоиымды|тойымды", p)))
    if "столько же" in p and re.search("бюджет|денег", p):
        return
    each, more = bool(EACH.search(p)), bool(MORE.search(p))
    if (
        each and re.search("напит|айран|сусын|сок|воду|колу|чай", p) or more
    ) and not re.search(r"убери|удали|минус|сними|алып таста", p):
        explicit = bool(
            re.search(
                r"\b(добавь|добавьте|дай|давай|дайте|возьмем|возьму|беру|кос|косшы|косыныз|удвой|еще столько же)\b",
                p,
            )
        )
        return drinks(
            d,
            dt,
            p,
            each,
            more,
            not explicit
            or bool(
                re.search(
                    "а если|можно ли|что если|сколько будет если|если добавить", p
                )
            ),
        )
    if re.fullmatch(
        r"(а )?(сколько (теперь |всего )?(получится|выходит|вышло|выйдет|платить|стоит все)|итоговая сумма|итог|канша болды|барлыгы канша)",
        p,
    ):
        return summary(d, dt)
    if hint == "cheap":
        return cheaper(d, dt)
    if hint == "show":
        return budget_view(d, dt)
    if hint == "why":
        return b.restaurant_reason(d, t)
    if hint == "each":
        return drinks(d, dt, p, True, False, True)
    if hint == "more":
        return drinks(d, dt, p, False, True, True)
    if hint == "payment":
        return t(
            "Оплата тестовая. Наличные при получении, Kaspi или карта после принятия. Деньги не переводите.",
            "Төлем сынақ түрінде. Алғанда қолма-қол немесе қабылданған соң Kaspi не карта. Ақша аудармаңыз.",
        )
    if hint == "delivery":
        return t(
            "Минимум 60 минут. Бесплатно от 7 000 ₸ по городу и от 15 000 ₸ за городом.",
            "Кемінде 60 минут. Қала ішінде 7 000 ₸, қала сыртында 15 000 ₸ сомасынан бастап тегін.",
        )


def replace_item(d, msg, dt, hint, confirmed=None, *, draft=False):
    t = language(d)
    unchanged = t("Корзину не менял.", "Себет өзгерген жоқ.")
    plan = confirmed or swap.parse(d, msg)
    if not isinstance(plan, swap.Swap):
        answer = swap.messages(plan or "unclear", t) + " " + unchanged
        if plan == "source":
            return answer + "\n" + summary(d, dt)
        if plan == "target":
            # Only suggest a close title from this restaurant. Never pick the first row.
            from difflib import SequenceMatcher

            text = b.words(msg)
            pool = swap.catalog(d)
            matches = []
            for key, name in pool.items():
                if key in d["cart"]:
                    continue
                title = swap.canonical(name)
                if len(title) < 4:
                    continue
                words = swap.canonical(text).split()
                size = len(title.split())
                for start in range(len(words) - size + 1):
                    phrase = " ".join(words[start : start + size])
                    if abs(len(title) - len(phrase)) > 3:
                        continue
                    score = SequenceMatcher(None, title, phrase).ratio()
                    if score >= 0.88:
                        matches.append((score, key))
            if matches:
                answer += (
                    "\n"
                    + t("Возможно, вы имели в виду ", "Мүмкін, осы тағамды іздедіңіз ")
                    + detail({max(matches)[1]: 1})
                    + "?"
                )
            else:
                answer += "\n" + t(
                    "В меню есть список доступных позиций. Напишите «меню».",
                    "Қолжетімді тағамдарды көру үшін «мәзір» деп жазыңыз.",
                )
        if plan == "keep_count":
            answer += "\n" + summary(d, dt)
        return answer
    if plan.quantity is None:
        d["swap_count"] = dict(
            source=plan.source,
            target=plan.target,
            cart=dict(d["cart"]),
            prices=prices([plan.source, plan.target]),
            preview=plan.preview,
        )
        n = d["cart"][plan.source]
        return t(
            f"Сколько порций заменить из {n}? Напишите число или «все».",
            f"{n} порцияның нешеуін ауыстырайын? Санын немесе «барлығын» жазыңыз.",
        )
    if isinstance(hint, dict) and "swap" in hint:
        candidate = swap.Swap(**hint["swap"], preview=plan.preview)
        if candidate == plan:
            plan = candidate
    trial = deepcopy(d)
    cart = trial["cart"]
    cart[plan.source] -= plan.quantity
    if not cart[plan.source]:
        del cart[plan.source]
    cart[plan.target] = cart.get(plan.target, 0) + plan.quantity
    pool = swap.catalog(d)
    if len(cart) > 15 or not all(k in pool and 1 <= v <= 50 for k, v in cart.items()):
        return (
            t("Проверьте наличие и количество.", "Саны мен қолжетімділігін тексеріңіз.")
            + " "
            + unchanged
        )
    if not b.slot(
        d["r"], dt + timedelta(minutes=60), d.get("mode", "pickup")
    ) and not d.get("time"):
        return (
            t(
                "Сейчас кухня не успеет приготовить заказ. Попробуйте выбрать другое время.",
                "Асүй қазір тапсырысты дайындап үлгермейді. Басқа уақытты таңдаңыз.",
            )
            + " "
            + unchanged
        )
    receipt = budget_view(trial, dt)
    if amount(trial, cart, dt) > trial.get("budget", 10**9):
        note = ""
        previous = d.get("substitution", {})
        if (
            previous.get("cart") == d["cart"]
            and plan.source in previous["keys"]
            and re.search("почему|зачем", b.words(msg))
        ):
            note = t(
                f"Я предложил «{items[plan.source]['name']}», потому что исходный вариант превышал бюджет на {cash(previous['initial']-previous['limit'])}.\n",
                "Алғашқы нұсқа бюджеттен асып кетті.\n",
            )
        question = ""
        cost = amount(trial, cart, dt)
        if (
            not plan.preview
            and not d.get("ready")
            and not d.get("review_cart")
            and not d.get("pending")
            and not d.get("time")
        ):
            proposal = dict(d, budget=cost)
            propose(proposal, cart, dt, "swap_limit")
            d["swap_limit"] = dict(
                proposal["pending"], limit=d["budget"], step=d.get("step")
            )
            question = t(
                f"\nУвеличить бюджет до {cash(cost)} и применить замену? Да или нет?",
                f"\nБюджетті {cash(cost)}-ге дейін көтеріп, ауыстырайын ба?",
            )
        return (
            note
            + t("После замены получится:\n", "Ауыстырғаннан кейін:\n")
            + receipt
            + "\n"
            + unchanged
            + question
        )
    if plan.preview:
        return (
            t("Предварительный расчёт\n", "Алдын ала есеп\n")
            + receipt
            + "\n"
            + unchanged
        )
    for key in ("cheap_option", "offer_price", "exact", "want_compare"):
        trial.pop(key, None)
    prefix = t(
        f"Заменил {plan.quantity} шт. Остальные позиции сохранил.",
        f"{plan.quantity} дана ауыстырылды. Қалғаны өзгерген жоқ.",
    )
    text = prefix if draft else resume(trial, dt, prefix + "\n" + receipt)
    d.clear()
    d.update(trial)
    return text


def fresh_recommendation(d, msg, dt):
    """A fully specified new meal takes priority over a 'why' follow-up."""
    p = b.words(msg)
    draft = d.pop("party_size_pending", None)
    if draft and not d.get("blocked") and re.fullmatch(cp.N, p):
        n = cp.num(p)
        if not 1 <= n <= 50:
            d["party_size_pending"] = draft
            return language(d)(
                "Сколько гостей, от 1 до 50?", "Неше адам, 1-ден 50-ге дейін?"
            )
        cuisine = b.names[draft["route"]]
        msg = (
            f"Нас {n}, бюджет {draft['budget']} тенге. {cuisine}. Какие варианты посоветуешь?"
            + (" Хочется сытно." if draft["hearty"] else "")
            + (" Без острого." if draft["mild"] else "")
        )
        p = b.words(msg)
    if not re.search(
        r"посовет|предлож|подбер|подби|усын|тандап|хотим|хочется|жегимиз|нуска|какие варианты",
        p,
    ):
        return None
    if (
        d.get("blocked")
        or d.get("review_cart")
        or d.get("group_pending")
        or RISK.search(p)
        or GUARD.search(p)
        or swap.requested(p)
        or re.search(
            r"корзин|себет|уже|старый|прежн|добав|убер|оставь|если|егер|пересчитай|поменяй|не меняй|подтверж|отмен|оформ|қос|косшы",
            p,
        )
    ):
        return None
    n = b.number(p)
    budget = b.budget(p)
    if not n or not budget or not any(re.search(r, p) for r in b.routes):
        return None
    if not re.search(
        r"человек|гостей|людей|адам|киси|восьмером|впятером|вшестером|вчетвером|всемером|вдевятером|вдесятером|\bнас\b|\bбиз\b",
        p,
    ):
        return None
    if not re.search(r"денег|бюджет|лимит|тыс|тенге|тг|мын|\d[кk]\b|₸", b.norm(msg)):
        return None
    if re.search(
        r"\b(?:нас|человек|гостей|на|биз)\s+\d{1,2}\s*(?:[-–—]|или)\s*\d{1,2}\b|\b\d{1,2}\s*[-–—]\s*\d{1,2}\s*(?:чел|гост|адам)",
        b.norm(msg),
    ):
        d["party_size_pending"] = dict(
            route=next(i for i, r in enumerate(b.routes) if re.search(r, p)),
            budget=budget,
            hearty=bool(re.search("сытн|наелись|тойып", p)),
            mild=bool(re.search("без остр|неостр|ащы емес", p)),
        )
        return language(d)(
            "На сколько человек собрать набор?", "Неше адамға тағам таңдайын?"
        )
    trial = {k: deepcopy(d[k]) for k in ("last", "kk", "mild", "avoid") if k in d}
    result = b.reply(trial, msg, dt)
    if not trial.get("cart") or trial.get("blocked") or trial.get("ticket"):
        if trial.get("ticket"):
            return None
        return result
    if (
        trial.get("step") in ("offer", "mode")
        and not any(trial.get(k) for k in ("address", "pay", "time"))
        and (
            op.comparing(p)
            or re.search("какие варианты|какие есть варианты|кандай нуска", p)
        )
        and amount(trial, trial["cart"], dt) <= budget
    ):
        result = comparison(trial, dt, initial=True)
        i = trial["r"]
        result = (
            language(trial)(
                f"Выбрал {b.names[i]} — {b.why[i]}, по блюду на каждого в пределах {cash(budget)}.",
                f"{b.names[i]} — {b.whykk[i]}. Әр адамға бір тағамнан, бюджет — {cash(budget)}.",
            )
            + "\n"
            + result
        )
    if d.get("cart") and d["cart"] != trial["cart"]:
        result = (
            language(trial)(
                "Собрал новый набор. Вернуть старый — «Верни как было».",
                "Жаңа жиынтық таңдадым. Бұрынғысын қайтару үшін «Алдыңғы себетті қайтар» деп жазыңыз.",
            )
            + "\n"
            + result
        )
    d.clear()
    d.update(trial)
    return result


def resize_choice(d, msg, dt, t):
    """Reprice an explicit selection with updated party size before asking about extras."""
    p = b.words(msg)
    saved = d.get("pending", {})
    if not saved.get("choose") or not op.has(op.PICK, p):
        return
    first = op.has(op.FIRST, p)
    second = op.has(op.CHOICE, p)
    if (
        first == second
        or op.READ_ONLY.search(p)
        or re.search(
            r"\b(?:не беру|не выбираю|не меняй|не надо|не пересчитывай|если|егер|только покажи|не хочу|отмена|не трогай)\b",
            p,
        )
    ):
        return
    change = cp.parse(b.norm(msg), d)
    if change.guests is None and change.budget is None and not b.place(p):
        return
    if op.has(op.ADD, p) or re.search(
        "напит|айран|сусын|удали|убери|самовывоз|через|завтра|подтвер|вместо|без мяса|без мол|без лука|без свин|без сыр|оплач|кас[пб]и|kaspi",
        p,
    ):
        return
    n = change.guests if change.guests is not None else d["n"]
    limit = change.budget if change.budget is not None else d.get("budget")
    if (
        change.ambiguous
        or not 1 <= n <= 50
        or not limit
        or not 0 < limit <= 100_000_000
    ):
        return t(
            "Уточните число гостей и бюджет. Корзина сохранена.",
            "Адам санын және бюджетті нақтылаңыз. Себет сақталды.",
        )
    if not valid_option(d, saved, dt):
        return t(
            "Условия изменились. Сравните наборы заново.",
            "Шарттар өзгерді. Нұсқаларды қайта салыстырыңыз.",
        )
    trial = deepcopy(d)
    trial.update(n=n, budget=limit)
    if re.search("без остр|неостр|не едят остр|ащы емес|ащы жеме", p):
        trial.update(mild=True, hot=False)
    chosen = saved["before" if first else "after"]
    fixed = {k: q for k, q in chosen.items() if items[k]["kind"] != "main"}
    mains = {k: q for k, q in chosen.items() if k not in fixed}
    if sum(mains.values()) != d["n"] or any(not b.ok(items[k], trial) for k in chosen):
        return t(
            "Нужен новый подбор. Корзина сохранена.",
            "Қайта таңдау қажет. Себет сақталды.",
        )
    area = b.place(p)
    if area or re.search("за город|кала сырт|по городу|кала иш", p):
        suburb = area or re.search("за город|кала сырт", p)
        trial.update(mode="delivery", zone="suburb" if suburb else "city")
        if trial.get("area_name") != area or d.get("zone") != trial["zone"]:
            trial.pop("address", None)
        trial.pop("area_name", None)
        if area:
            trial["area_name"] = area
    elif re.search("достав|жеткиз", p):
        trial["mode"] = "delivery"
    if second:
        if len(mains) != 1:
            return
        new = {next(iter(mains)): n}
    else:
        # Retain the selected dishes when an even split fits.
        keys = list(mains)
        new = {
            k: n // len(keys) + int(j < n % len(keys)) for j, k in enumerate(keys[:n])
        }
        if n == d["n"]:
            new = mains.copy()
        if amount(trial, {**fixed, **new}, dt) > limit:
            new = b.choose(trial["r"], dict(trial, budget=limit - total(fixed)))
    if not new or sum(new.values()) != n:
        return t(
            "Не удалось подобрать набор. Корзина сохранена.",
            "Жиынтық табылмады. Себет сақталды.",
        )
    trial["cart"] = {**fixed, **new}
    bill = amount(trial, trial["cart"], dt)
    if bill > limit:
        return (
            budget_view(trial, dt)
            + "\n"
            + t(
                "Это расчёт. Бюджет превышен, корзину не менял. Подобрать дешевле?",
                "Бұл тек есеп. Бюджеттен артық, себет өзгерген жоқ. Арзанырақ нұсқа керек пе?",
            )
        )
    reset_checkout(trial)
    for key in ("cheap_option", "offer_price", "time", "ready_key"):
        trial.pop(key, None)
    message = (
        t(
            f"Набор {1 if first else 2} · {n} чел. · бюджет {cash(limit)}",
            f"{1 if first else 2}-нұсқа · {n} адам · бюджет {cash(limit)}",
        )
        + "\n"
    )
    if (
        trial.get("mode") == "delivery"
        and trial.get("zone")
        and not trial.get("address")
    ):
        message += b.names[trial["r"]] + "\n" + detail(trial["cart"]) + "\n"
        message += (
            t("Остаток с доставкой", "Жеткізуден кейінгі қалдық")
            + (" " if bill == total(trial["cart"]) else t(" не более ", " ең көбі "))
            + cash(limit - bill)
            + "\n"
        )
    else:
        message += budget_view(trial, dt) + "\n"
    result = b.checkout(trial, "", dt, t, message, False, False, False)
    d.clear()
    d.update(trial)
    return result
