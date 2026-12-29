"""Group preferences, read-only alternatives and ingredient review."""

import re
from datetime import timedelta
import bot as b
from context_plan import N, PERSON, num

MILD = r"(?:ащы(?:ны)? (?:жеме|жемей|жеуге болмай|калама)|не (?:едят|ест|ем|едим|любят|любит) остр|острое не (?:едят|ест|ем)|нельзя острое)"
MEAT = r"(?:(?<!\w)ет(?:ти)? жеме\w*|не (?:ест|ем|едят|едим) мяс\w*|мясо не (?:ест|ем|едят|едим)|без мяса|етсиз)"
FAKE = r"придум\w*|поставь цену|выдум\w*|назначь цену|ойдан шыгар"


def local(p):
    return bool(re.search(f"{MILD}|{MEAT}|{FAKE}", p))


def count(p, pattern):
    m = re.search(rf"\b({N}) (?:{PERSON} )?(?:из них )?{pattern}", p)
    return num(m[1]) if m else None


def size(p):
    match = re.search(rf"\b(?:нас|биз|бизге|на) ({N})\b(?! (?:тыс|мын|тенге))", p)
    if match:
        return num(match[1])
    clean = re.sub(rf"(?:{N} )?(?:{PERSON} )?(?:{MILD}\w*|{MEAT})", "", p)
    match = re.search(rf"\b({N}) {PERSON}", clean)
    return num(match[1]) if match else None


def alternatives(p, dt, t):
    n = size(p)
    budget = b.budget(p)
    if not n or n > 50 or not budget or not re.search("бюджет|лимит|каражат", p):
        return None
    unknown = re.search(r"ресторан[ае]? ([a-z]+(?: [a-z]+)?)\b", p)
    missing = unknown and not any(
        b.words(name) in p or unknown[1] in b.words(name) for name in b.names
    )
    msg = t("Цены беру из меню. ", "Бағаларды мәзірден аламын. ")
    if missing:
        msg += t("Такого ресторана в сети нет. ", "Бізде мұндай мейрамхана жоқ. ")
    if "суши бургер" in p and not any(
        "суши бургер" in b.words(x["name"]) for x in b.items.values()
    ):
        msg += t("Суши-бургера в меню нет. ", "Мәзірде суши-бургер жоқ. ")
    pool = [
        x
        for i in range(len(b.names))
        if b.slot(i, dt + timedelta(minutes=60), "pickup")
        for x in b.candidates(i, {"mild": True, "hearty": True})
        if x["price_kzt"] > 0
    ]
    if not pool:
        return msg + t(
            "Сейчас не нашёл доступных блюд. Попробуем другое время?",
            "Қазір қолжетімді тағам жоқ. Басқа уақытты қараймыз ба?",
        )
    x = min(pool, key=lambda x: x["price_kzt"])
    unit = x["price_kzt"]
    qty = min(n, budget // unit)
    msg += (
        t("Бюджет ", "Бюджет ")
        + b.cash(budget)
        + t(f" на {n} чел.", f" · {n} адам.")
        + "\n"
        + x["restaurant"]
        + " · "
        + x["name"]
        + " — "
        + b.cash(unit)
        + ".\n"
    )
    if qty < n:
        msg += t(
            f"По этой цене хватит на {qty} из {n} порций. ",
            f"Осы бағамен {n} порцияның {qty} порциясына жетеді. ",
        )
    return (
        msg
        + t(f"{n} × {b.cash(unit)} = ", f"{n} порция — ")
        + b.cash(n * unit)
        + t(
            " без доставки. Подобрать другой вариант?",
            " (жеткізусіз). Басқа нұсқа іздейін бе?",
        )
    )


def spice(d, t):
    mild = []
    other = []
    for k in d.get("cart", {}):
        x = b.items.get(k)
        if x and x["kind"] == "main":
            (
                mild
                if x["spiciness"] == "неострое" and not x["spiciness_note"]
                else other
            ).append(x["name"])
    return (
        t("По меню неострые — ", "Мәзір бойынша ащы емес тағамдар — ")
        + ", ".join(mild)
        + ".\n"
        if mild
        else ""
    ) + (
        t("Не могу отнести к неострым — ", "Ащы емес деп растай алмаймын — ")
        + ", ".join(other)
        + ".\n"
        if other
        else ""
    )


def review(d, p, dt, t):
    # A description can suggest a candidate, never certify its ingredients.
    prev = d.get("group_pending", {})
    n = size(p) or prev.get("n") or d.get("n")
    limit = b.budget(p) or prev.get("budget") or d.get("budget")
    veg = count(p, MEAT) or prev.get("veg")
    if not veg and n and re.search(r"без мяса|етсиз|не едим мясо|мясо не едим", p):
        veg = n
    if veg is None and re.search(r"\b(?:я не ем|мен ет|ет жемеймин)", p):
        veg = 1
    area = b.place(p) or prev.get("area") or d.get("area_name")
    mode = (
        "delivery"
        if area or re.search("достав|жеткиз", p)
        else prev.get("mode") or d.get("mode")
    )
    zone = (
        "suburb"
        if area or re.search("за город|кала сырт", p)
        else (
            "city"
            if re.search("по городу|кала иш", p)
            else prev.get("zone") or d.get("zone")
        )
    )
    asian = bool(re.search("азиат|азия|паназия|wok point", p) or prev.get("asian"))
    pending = dict(
        n=n, budget=limit, veg=veg, area=area, mode=mode, zone=zone, asian=asian
    )
    d["group_pending"] = pending
    if not veg:
        pending["ask"] = "veg"
        return t(
            "Скольким гостям нужно блюдо без мяса?", "Неше адамға етсіз тағам керек?"
        )
    if not n or not 1 <= veg <= n <= 50 or (count(p, MILD) or 0) > n:
        pending["ask"] = "n"
        return t("Сколько всего гостей?", "Барлығы неше адам?")
    if not limit:
        pending["ask"] = "budget"
        return t("Какой бюджет на всех?", "Жалпы бюджет қанша?")
    d.pop("group_pending", None)
    region = {"mode": mode} if mode else {}
    if mode == "delivery" and zone:
        region.update(zone=zone)
    if area:
        region.update(area_name=area)
    avoid = list(
        set(d.get("avoid", [])) | {b.diet.FILTER[k] for k in b.diet.excluded(p)}
    )
    options = []
    for i, name in enumerate(b.names):
        if asian and i != 1:
            continue
        if not b.slot(i, dt + timedelta(minutes=60), mode):
            continue
        for x in b.items.values():
            if (
                x["restaurant"] != name
                or x["tag"] != "unknown"
                or not x["description"]
                or not b.ok(x, {"mild": True, "avoid": avoid})
            ):
                continue
            if not re.search(
                "маргарита|омлет с (?:сыром|грибами)|грибной суп|овощи на мангале|пиде с сыром",
                b.norm(x["name"]),
            ):
                continue
            if re.search("мяс|ветчин|говяж|бекон|фарш|колбас|курин|салями", x["text"]):
                continue
            left = limit - veg * x["price_kzt"]
            if left < 0:
                continue
            rest = (
                b.choose(
                    i, dict(n=n - veg, budget=left, mild=True, hearty=True, avoid=avoid)
                )
                if n > veg
                else {}
            )
            if rest is None:
                continue
            cart = {x["id"]: veg, **rest}
            cost = b.total(cart)
            if mode == "delivery" and zone:
                cost = b.quote(cost, zone, b.minute(dt))["total"]
            if cost <= limit:
                options.append((i, cart, x, cost))
    if not options:
        d.update(
            ticket="check",
            blocked=True,
            reason=[f"Без мяса для {veg} из {n}. Проверить подходящие варианты."],
        )
        return t(
            "Не нашёл подходящий набор в бюджете. Корзину не менял. Оформление приостановлено. Запрос передан оператору.",
            "Бюджетке сай жиынтық табылмады. Себет өзгерген жоқ. Тапсырыс тоқтатылды. Сұрақ операторға жіберілді.",
        )
    i, cart, x, cost = options[0]
    for k in list(d):
        if k not in ("last", "kk"):
            d.pop(k)
    d.update(
        cart=cart,
        avoid=avoid,
        n=n,
        budget=limit,
        r=i,
        mild=True,
        blocked=True,
        ticket="check",
        reason=[f"Без мяса · {veg} × " + x["name"], "Проверить состав, соусы и бульон"],
        step="edit",
        **region,
    )
    msg = (
        b.names[i]
        + t(
            f" · {n} чел. Все блюда по меню неострые.",
            f" · {n} адам. Мәзір бойынша барлық тағам ащы емес.",
        )
        + "\n"
        + b.detail(cart)
        + "\n"
    )
    msg += (
        b.delivery_bill(d, dt, t)
        if mode == "delivery"
        else t("Итого ", "Барлығы ") + b.cash(cost)
    )
    return (
        msg
        + "\n"
        + t(
            f"Для гостей без мяса предлагаю проверить {veg} × "
            + x["name"]
            + ". Полного состава нет. Оформление приостановлено до проверки оператором. Затем напишите «продолжить».",
            f"Ет жемейтін қонақтарға {veg} × "
            + x["name"]
            + " тағамын қарастырайық. Толық құрамы белгісіз. Оператор тексергенше тапсырыс тоқтатылды. Содан кейін «жалғастыру» деп жазыңыз.",
        )
    )


def followup(d, p, dt, t):
    pending = d.get("group_pending")
    if not pending:
        return None
    ask = pending["ask"]
    if ask == "budget":
        value = b.budget(p)
    else:
        match = re.fullmatch(rf"({N})(?: {PERSON})?", p)
        value = num(match[1]) if match else None
    if value:
        pending[ask] = value
        return review(d, "", dt, t)
    if p in (
        "заново",
        "басынан",
        "отмена",
        "отменить",
        "стоп",
        "сброс",
        "новый заказ",
        "кайтадан",
    ):
        d.pop("group_pending", None)
        return None
    if not re.search(MEAT, p):
        return t(
            (
                "Уточните бюджет в тенге."
                if ask == "budget"
                else "Укажите количество числом."
            ),
            "Бюджетті теңгемен жазыңыз." if ask == "budget" else "Санын жазыңыз.",
        )
