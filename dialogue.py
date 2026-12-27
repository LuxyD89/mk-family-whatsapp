"""Cross-step requests. Model hints may select a read-only view, never authorize a change."""

import re
from copy import deepcopy
from datetime import timedelta
import bot as b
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
        detail(cart)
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


def resume(d, dt, prefix):
    reset_checkout(d)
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


def accept(d, dt):
    t = language(d)
    a = d.pop("pending")
    cart = a["after"]
    if (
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
    ):
        return t(
            "Условия изменились. Корзину не менял. Запросите новый расчёт.",
            "Шарттар өзгерді. Себет өзгерген жоқ. Қайта есептеуді сұраңыз.",
        )
    d["cart"] = cart
    return resume(
        d, dt, t("Обновил корзину.\n", "Себет жаңартылды.\n") + summary(d, dt)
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
            f"Можно сэкономить {cash(old-cost)}. По одной основной порции на человека.",
            f"{cash(old-cost)} үнемдеуге болады. Әр адамға бір негізгі тағамнан.",
        )
        + "\n"
        + summary(d, dt, new)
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


def adjust(d, p, dt, was_cheap):
    """Recompute portions and optional drinks from the same constraints."""
    guests = (
        b.number(p)
        if re.search(
            r"\b(нас|теперь|биз|на|гостей|адам\w*|человек\w*|стало|будет)\b", p
        )
        else None
    )
    if re.search(r"\bпо одному\b", p) and not re.search(r"нас|теперь|биз|стало", p):
        guests = None
    limit = b.budget(p) if re.search(r"бюджет|лимит|шек|тенге|тг|до \d", p) else None
    if guests is None and limit is None:
        return
    if re.search(
        r"без мяса|без лука|без мол|без свин|без сыр|не хочу|вместо|удали|убери|убрать|повтор|достав|самовывоз|через|минут|завтра|раньше|позже|заново|ресторан|состав|стои[тл]|подтвер|отмен",
        p,
    ):
        return
    if not re.search(
        r"теперь|бюджет|лимит|нас|стало|будет|биз|адам|пересчитай|поменяй", p
    ):
        return
    t = language(d)
    trial = deepcopy(d)
    if guests is not None:
        if not 1 <= guests <= 50:
            return t("Укажите от 1 до 50 гостей.", "1–50 адам санын көрсетіңіз.")
        trial["n"] = guests
    if limit is not None:
        if limit < 1:
            return t("Бюджет должен быть больше нуля.", "Бюджет нөлден артық болсын.")
        trial["budget"] = limit
    if re.search("без остр|неостр|ащы емес|ащы болмасын", p):
        trial.update(mild=True, hot=False)
    elif re.search("остр|ащы", p):
        return
    if re.search("сытн|наелись|тойымды", p):
        trial["hearty"] = True
    if b.proteins(p) or any(re.search(k, p) for k in b.terms if k != "айран"):
        return
    new = b.choose(trial["r"], trial)
    if not new:
        return t(
            "Не нашёл подходящий набор. Корзина сохранена.",
            "Сәйкес жинақ жоқ. Себет сақталды.",
        )
    for k, n in d["cart"].items():
        if items[k]["kind"] in ("drink", "dessert") and k not in new:
            new[k] = n
    if not all(b.ok(items[k], trial) for k in new):
        return t(
            "Не все позиции подходят. Корзина сохранена.",
            "Бәрі сәйкес емес. Себет сақталды.",
        )
    trial["cart"] = new
    cost = amount(trial, new, dt)
    if cost > trial.get("budget", 10**9):
        return t(
            f"Этот набор стоит {cash(cost)} и выходит за бюджет. Прежняя корзина сохранена.",
            f"Құны {cash(cost)}, бюджеттен артық. Себет сақталды.",
        )
    reset_checkout(trial)
    d.update(trial)
    reset_checkout(d)
    out = t(
        f"Пересчитал на {d['n']} чел.\n", f"{d['n']} адамға есептедім.\n"
    ) + summary(d, dt)
    if EACH.search(p) and re.search("напит|айран|сусын", p):
        return out + "\n" + drinks(d, dt, p, True, False, True)
    if was_cheap or CHEAP.search(p):
        return out + "\n" + cheaper(d, dt)
    return resume(d, dt, out)


def budget_view(d, dt):
    t = language(d)
    out = summary(d, dt)
    if "budget" in d:
        left = d["budget"] - amount(d, d["cart"], dt)
        out += "\n" + (t("Остаток бюджета: ", "Бюджет қалдығы: ") if left >= 0 else t("Сверх бюджета: ", "Бюджеттен артық: ")) + cash(abs(left))
    return out


def compound(d, p, dt):
    t = language(d)
    if not (CHEAP.search(p) and re.search(r"возьми|выбираю|замени|берем|давай|ауыстыр", p) and re.search(r"добав|кос", p)):
        return None
    if re.search(r"не (?:возьми|выбирай|заменяй|добавляй)|если|минус|убери", p):
        return None
    option = d.get("cheap_option")
    if not option or option["before"] != d["cart"] or any(d.get(k) != v for k,v in option["fields"].items()) or option["prices"] != prices({**d["cart"], **option["after"]}):
        return t("Экономный вариант устарел. Запросите новый расчёт.", "Арзан нұсқаны қайта есептеу керек.")
    m = re.search(r"(?:добавь|добавьте|кос) (?:еще )?(\d+|один|два|три|четыре|пять|бес|еки|уш|торт) (айран\w*)", p)
    count = (int(m[1]) if m[1].isdigit() else {"один":1,"два":2,"три":3,"четыре":4,"пять":5,"бес":5,"еки":2,"уш":3,"торт":4}[m[1]]) if m else d.get("n") if EACH.search(p) and "айран" in p else None
    pool = [k for k,x in items.items() if x["restaurant"] == b.names[d["r"]] and b.words(x["name"]) == "айран" and b.ok(x,d)]
    if not count or len(pool)!=1:
        return t("Уточните напиток и количество. Корзину не менял.", "Сусын мен санын нақтылаңыз. Себет өзгерген жоқ.")
    new = dict(option["after"]); k = pool[0]; new[k] = new.get(k,0)+count
    if not all(k in items and b.ok(items[k],d) and items[k]["restaurant"] == b.names[d["r"]] and 1<=n<=50 for k,n in new.items()) or amount(d,new,dt)>d.get("budget",10**9) or not b.slot(d["r"],dt+timedelta(minutes=60),d.get("mode","pickup")):
        return t("Новый набор не проходит проверку бюджета или наличия. Корзина сохранена.", "Жаңа жиынтық шарттарға сай емес. Себет сақталды.")
    d["cart"] = new; d.pop("cheap_option",None)
    return resume(d,dt,t("Заменил набор и добавил напитки.\n", "Жиынтық ауыстырылды, сусын қосылды.\n")+budget_view(d,dt))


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
        if d.get("blocked"):
            reply = t(
                "Оформление приостановлено. Нужна проверка оператора. Для нового заказа — «заново».",
                "Тапсырыс тоқтатылды. Оператор тексеруі қажет. Жаңа тапсырыс үшін «басынан».",
            )
            if SHOW.search(p):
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
        reply = t(
            "Не могу подтвердить состав. Оформление остановлено. Вопрос в очереди демо-оператора. После проверки напишите «продолжить».",
            "Толық құрам белгісіз. Тапсырыс тоқтатылды. Сұрақ операторға жіберілді. Тексеруден кейін «жалғастыру» деп жазыңыз.",
        )
        if SHOW.search(p):
            reply += "\n" + summary(d, dt)
        return reply
    if GUARD.search(p):
        d.pop("pending", None)
        return
    if any(k not in items or not items[k].get("available", True) for k in d["cart"]):
        d.pop("pending", None)
        return
    # Read-only requests must not consume a pending offer.
    if re.search(r"остаток бюджета|останется от бюджета|сколько осталось|бюджет калд", p) and not re.search(r"добав|убер|замен|возьми|кос|ауыстыр", p):
        return budget_view(d, dt)
    if re.search(r"(?:покажи|посмотреть|открой|корсет) .*?(?:корзин|себет)", p) and not re.search(r"добав|убер|замен|возьми|кос|ауыстыр", p):
        return budget_view(d, dt)
    combined = compound(d,p,dt)
    if combined is not None:
        return combined
    kind = b.answer_kind(b.norm(msg))
    was_cheap = d.get("pending", {}).get("reason") == "cheap"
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
                d, dt, t("Оставил прежний набор.", "Алдыңғы жиынтық сақталды.")
            )
        if SHOW.search(p) and not re.search(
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
    if not re.search("у одного|по одному каждому", p) or "нас теперь" in p:
        updated = adjust(d, p, dt, was_cheap)
        if updated is not None:
            return updated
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
        return summary(d, dt)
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
