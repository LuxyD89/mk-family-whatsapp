"""Group quotes. Keep comparisons separate from the active basket."""

from datetime import timedelta
import re
import bot as b
import group_changes as changes
import group_order as groups
import order_plan as op
import dialogue
from context_plan import N, num

MINIMUM = re.compile(
    rf"\b(?:минимум |не менее |хотим |кеминде )?({N}) (?:разн\w*|различн\w*|турли|тур) (?:основн\w* )?(?:блюд\w*|позиц\w*|тагам\w*)\b"
)
CHOICE = re.compile(
    r"(?:(?:беру|выбираю|давай|хочу|мне|оставь) )?(?:вариант |набор |нуска )?"
    r"(1|2|первый|второй|разнообразный|экономный|экономичный|биринши|екинши|арзан)"
    r"(?: вариант| набор| нуска| нусканы| аламын)?"
)


def bill(state, cart, dt):
    zone = state.get("zone") if state.get("mode") == "delivery" else None
    return b.quote(b.total(cart), zone or "pickup", b.minute(dt))


def options(state, minimum, drink, qty, dt):
    """For each distinct count use the cheapest unique meals plus repeats.
    Also try upgrades crossing a delivery threshold when they reduce the bill.
    """
    n = state["n"]
    pool = []
    for i in range(len(b.names)):
        if state.get("route") not in (None, i) or not b.slot(
            i, dt + timedelta(minutes=60), state.get("mode", "pickup")
        ):
            continue
        drinks = [
            k
            for k, label in op.catalog(dict(state, r=i)).items()
            if (not drink or label == drink) and b.items[k]["price_kzt"] > 0
        ]
        if qty and not drinks:
            continue
        price = lambda k: b.items[k]["price_kzt"]
        extra = {min(drinks, key=price): qty} if qty else {}
        unique = {}
        for x in sorted(b.candidates(i, state), key=lambda v: v["price_kzt"]):
            if re.search(
                "завтрак|десерт|выпечка|сладк|суп|комбо", b.words(x["category"])
            ) or re.search(
                r"^(каша|блины|вафли|сырники|пудинг|омлет|яичница|онигири)\b",
                b.words(x["name"]),
            ):
                continue
            if x["kind"] == "drink" or x["price_kzt"] <= 0:
                continue
            if (
                state.get("avoid")
                and not x["proteins"]
                and not re.search("маргарита|два сыра", b.words(x["name"]))
            ):
                continue
            unique.setdefault(b.words(x["name"]), x["id"])
        keys = list(unique.values())
        for count in range(minimum, min(n, len(keys)) + 1):
            cart = dict.fromkeys(keys[:count], 1)
            cart[keys[0]] += n - count
            cart.update(extra)
            q = bill(state, cart, dt)
            if not q["available"] and state.get("mode") == "delivery":
                continue
            if q["fee"]:
                # Swap one portion only if the number of different meals stays fixed.
                for old in keys[:count]:
                    for new in keys:
                        if (cart[old] == 1) != (new not in cart):
                            continue
                        delta = price(new) - price(old)
                        if not q["gap"] <= delta < q["fee"]:
                            continue
                        trial = cart.copy()
                        trial[old] -= 1
                        if not trial[old]:
                            del trial[old]
                        trial[new] = trial.get(new, 0) + 1
                        quote = bill(state, trial, dt)
                        if quote["total"] < q["total"]:
                            cart, q = trial, quote
                            break
                    if not q["fee"]:
                        break
            pool.append(dict(r=i, cart=cart, count=count, **q))
    return pool


def choose(d, saved, idx, dt, t, edit=None):
    if idx >= len(saved["plans"]):
        return t("Есть только первый вариант.", "Тек бірінші нұсқа бар.")
    plan = saved["plans"][idx]
    state = saved["state"]
    cart = plan["cart"]
    if (
        any(
            k not in b.items
            or not b.ok(b.items[k], state)
            or b.items[k]["restaurant"] != b.names[plan["r"]]
            or b.items[k]["price_kzt"] != saved["prices"][k]
            for k in cart
        )
        or not b.slot(
            plan["r"], dt + timedelta(minutes=60), state.get("mode", "pickup")
        )
        or bill(state, cart, dt)["total"] != plan["total"]
    ):
        d.pop("party_quotes", None)
        return t(
            "Условия изменились. Повторите подбор. Корзину не менял.",
            "Шарттар өзгерді. Қайта таңдаңыз. Себет өзгерген жоқ.",
        )
    if edit:
        cart = dialogue.edit_draft(dict(state, cart=cart, r=plan["r"]), edit, dt)
        if not cart:
            return t(
                "Уточните изменение отдельным сообщением. Корзину не менял.",
                "Өзгерісті бөлек нақтылаңыз. Себет өзгерген жоқ.",
            )
    d.pop("party_quotes")
    last = d.get("last")
    d.clear()
    if last:
        d["last"] = last
    d.update(state, cart=cart, r=plan["r"], offered=True, step="mode")
    result = b.names[d["r"]] + "\n" + b.detail(cart) + "\n"
    if d.get("mode") == "delivery":
        result += b.delivery_bill(d, dt, t)
        d["step"] = "address"
    else:
        result += t("Итого ", "Барлығы ") + b.cash(bill(state, cart, dt)["total"])
    if state.get("avoid"):
        d.update(
            blocked=True,
            ticket="check",
            step="edit",
            reason=["Проверить состав. Исключения: " + ", ".join(saved["excluded"])],
        )
        return result + t(
            "\nОформление приостановлено до проверки состава оператором.",
            "\nОператор құрамын тексергенше тапсырыс тоқтатылды.",
        )
    return result + "\n" + b.prompt(d, t)


def combined_choice(d, msg, dt, t):
    saved = d.get("party_quotes")
    option = d.get("cheap_option")
    if not saved and not (option and d.get("pending", {}).get("choose")):
        return
    p = b.words(msg.replace("+", " плюс "))
    match = re.fullmatch(CHOICE.pattern + rf" (?:и )?({dialogue.DRAFT_EDIT} .+)", p)
    if not match:
        return
    idx = int(match[1] not in ("1", "первый", "разнообразный", "биринши"))
    failure = t("Уточните изменение отдельным сообщением. Корзину не менял.",
                "Өзгерісті бөлек нақтылаңыз. Себет өзгерген жоқ.")
    if re.search(r"[-−–]\s*\d|\d[.,/]\d|❌|👎", msg):
        return failure
    # Keep the richer comparison parser for per-person quantities and previews.
    if not saved and isinstance(op.parse(d, msg), op.Plan):
        return
    if "?" in msg:
        return failure
    if saved:
        return choose(d, saved, idx, dt, t, match[2])
    if not dialogue.valid_option(d, option, dt):
        return failure
    base = option["after" if idx else "before"]
    cart = dialogue.edit_draft(dict(d, cart=base), match[2], dt)
    if not cart:
        return failure
    d.pop("cheap_option")
    d["cart"] = cart
    return dialogue.resume(d, dt, dialogue.budget_view(d, dt))


def route(d, msg, dt):
    p = b.words(msg)
    kk = b.language(msg, d.get("kk", False))

    def t(ru, kz):
        return kz if kk else ru

    combined = combined_choice(d, msg, dt, t)
    if combined is not None:
        return combined
    saved = d.get("party_quotes")
    if saved:
        match = CHOICE.fullmatch(p)
        if match and "?" not in msg and not op.READ_ONLY.search(p):
            return choose(
                d,
                saved,
                int(match[1] not in ("1", "первый", "разнообразный", "биринши")),
                dt,
                t,
            )
        if CHOICE.match(p) and not re.search(r"заново|отмен|басынан|оператор", p):
            return t(
                "Уточните выбор отдельным сообщением «1» или «2». Затем можно изменить набор. Корзину не менял.",
                "Алдымен «1» немесе «2» деп таңдаңыз. Себет өзгерген жоқ.",
            )
        if re.fullmatch(r"(?:покажи )?(?:текущую )?(?:корзин[ау]|себет)", p):
            return t("Корзина пуста. Выберите вариант.", "Себет бос. Нұсқаны таңдаңыз.")
        if re.fullmatch(r"да|нет|повтори|покажи оба варианта|ия|жок", p):
            return saved["text"]
        d.pop("party_quotes", None)
    if d.get("cart") or d.get("quote_cart") or re.search(groups.MEAT, p):
        return
    match = MINIMUM.search(p)
    aliases = [key for key, pattern in op.ALIASES.items() if op.has(pattern, p)]
    each = changes.EACH.search(p) and (aliases or re.search("напит|сусын", p))
    if not match and not (each and op.comparing(p)):
        return
    if len(b.restaurant_ids(msg)) > 1 or re.search(r"без напит|не добавляй напит", p):
        return
    trial = {k: d[k] for k in ("kk", "avoid", "mild", "n", "budget") if k in d}
    food_request = (
        re.sub(r"\b" + op.ALIASES[aliases[0]] + r"\b", "напитку", p) if aliases else msg
    )
    b.reply(trial, food_request, dt)
    if trial.get("blocked") or trial.get("ticket"):
        return
    n, budget = trial.get("n"), trial.get("budget")
    if not n or not budget:
        return t(
            "Укажите число гостей и общий бюджет.",
            "Адам санын және жалпы бюджетті жазыңыз.",
        )
    minimum = num(match[1]) if match else 1
    if trial.get("children", 0) > n:
        return t(
            "Детей больше, чем гостей. Уточните состав группы.",
            "Бала саны адам санынан көп. Нақтылаңыз.",
        )
    if not 1 <= minimum <= n <= 50:
        return t(
            f"На {n} гостей по одной порции невозможно собрать {minimum} разных блюд. Уточните количество.",
            f"{n} адамға бір-бір порциядан {minimum} түрлі тағам таңдау мүмкін емес.",
        )
    if (not each and (aliases or re.search("напит|сусын", p))) or len(aliases) > 1:
        return t(
            "Уточните напиток и количество на каждого.",
            "Сусын түрі мен санын нақтылаңыз.",
        )
    qty = n if each else 0
    exception = re.search(op.EXCEPT, p)
    if each and exception:
        qty -= num(next(v for v in exception.groups() if v))
    if not 0 <= qty <= n:
        return t("Уточните количество напитков.", "Сусын санын нақтылаңыз.")
    keys = (
        "n",
        "budget",
        "route",
        "q",
        "protein",
        "avoid",
        "children",
        "mild",
        "hearty",
        "hot",
        "kids",
    )
    state = {k: trial[k] for k in keys if k in trial}
    state["kk"] = kk
    excluded = sorted(b.diet.excluded(b.norm(msg)))
    if excluded:
        state["avoid"] = sorted(
            set(state.get("avoid", [])) | {b.diet.FILTER[x] for x in excluded}
        )
    if changes.MILD.search(p) or re.search(groups.MILD, p):
        state.update(mild=True, hot=False)
    changes.set_delivery(state, p)
    ids = b.restaurant_ids(msg)
    if len(ids) == 1:
        state["route"] = ids[0]
    if state.get("mode") == "delivery" and not state.get("zone"):
        return t(
            "Для расчёта повторите запрос с районом доставки.",
            "Жеткізу ауданын қосып, сұрауды қайталаңыз.",
        )
    pool = options(state, minimum, aliases[0] if aliases else None, qty, dt)
    if not pool:
        return t(
            "Не нашёл полного набора по этим условиям. Корзину не менял.",
            "Шарттарға сай жиынтық табылмады. Себет өзгерген жоқ.",
        )
    cheap = min(pool, key=lambda x: (x["total"], x["count"]))
    if cheap["total"] > budget:
        return (
            t(
                "В бюджет не укладываемся. Лучший найденный вариант от ",
                "Бюджет жеткіліксіз. Табылған нұсқа кемінде ",
            )
            + b.cash(cheap["total"])
            + t(". Не хватает минимум ", ". Кемінде жетпейді ")
            + b.cash(cheap["total"] - budget)
        )
    varied = min(
        (x for x in pool if x["total"] <= budget),
        key=lambda x: (-x["count"], x["total"]),
    )
    plans = [varied] if varied == cheap else [varied, cheap]
    lines = [
        t(
            f"{n} гостей · напитков — {qty} · бюджет ",
            f"{n} адам · сусын саны — {qty} · бюджет ",
        )
        + b.cash(budget)
    ]
    lines.append(
        t(
            "В каждом наборе по порции на гостя. Рестораны сравнил по выбору основных блюд и цене набора.",
            "Әр қонаққа бір негізгі тағамнан есептеп, түрлері мен бағасын салыстырдым.",
        )
    )
    if state.get("children"):
        lines.append(t("Детей — ", "Балалар — ") + str(state["children"]))
    if state.get("mild"):
        lines.append(t("По меню блюда неострые.", "Мәзір бойынша тағамдар ащы емес."))
    if "beef" in excluded:
        lines.append(
            t(
                "Исключил блюда с пометкой «говядина» для всей группы.",
                "Сиыр еті көрсетілген тағамдарды қоспадым.",
            )
        )
    if state.get("avoid"):
        lines.append(
            t(
                "Полный состав должен проверить оператор.",
                "Барлығына ортақ шектеу қолдандым. Құрамды оператор тексереді.",
            )
        )
    for idx, plan in enumerate(plans):
        lines.append(
            t("\n2. Экономный", "\n2. Үнемді")
            if idx
            else t("\n1. Разнообразный", "\n1. Түрлі")
        )
        lines.append(
            b.names[plan["r"]]
            + t(" · разных блюд — ", " · тағам түрлері — ")
            + str(plan["count"])
        )
        lines.append(b.detail(plan["cart"]))
        if state.get("mode") == "delivery":
            lines.append(
                changes.quote_note(dict(state, cart=plan["cart"]), dt, t).strip()
            )
        lines.append(
            (t("Итого от ", "Кемінде ") if plan["fee"] else t("Итого ", "Барлығы "))
            + b.cash(plan["total"])
            + t(" · остаток ", " · қалдық ")
            + b.cash(budget - plan["total"])
        )
    if any(plan["fee"] for plan in plans):
        lines.append(
            t(
                "Доставка по минимальному тарифу. Остаток и экономия предварительные.",
                "Жеткізу ең төмен тарифпен есептелді. Қалдық пен үнем алдын ала көрсетілген.",
            )
        )
    if len(plans) > 1:
        lines.append(
            t(
                "Первый даёт больше видов блюд, второй дешевле при том же числе порций. Экономия по расчёту — ",
                "Біріншіде тағам түрі көбірек, екіншісінде үнем — ",
            )
            + b.cash(varied["total"] - cheap["total"])
        )
    else:
        lines.append(t("Оба критерия дали один набор.", "Екі нұсқа бірдей."))
    lines.append(
        t("Корзину не менял. Выберите ", "Себет өзгерген жоқ. Таңдаңыз ")
        + (
            "1 или 2."
            if len(plans) > 1 and not kk
            else "1 немесе 2." if len(plans) > 1 else "1."
        )
    )
    text = "\n".join(lines)
    d.update(
        kk=kk,
        party_quotes=dict(
            state=state,
            plans=plans,
            text=text,
            excluded=excluded,
            prices={k: b.items[k]["price_kzt"] for plan in plans for k in plan["cart"]},
        ),
    )
    return text
