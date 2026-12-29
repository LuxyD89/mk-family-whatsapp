"""Local guards and explicit order operations shared by channel adapters."""

import re
from datetime import timedelta
import bot as b
import service
import context_plan as cp
import dialogue

HEALTH = re.compile(
    r"allerg|anaphyla|intoleran|диабет|diabet|крапивниц|не перенош|лактоз|ал+и+рг|ал+ерг|анафил|неперенос|глютен|celiac|coeliac|gluten|peanut|tree nuts|ауыр[аы]|аллерг",
    re.I,
)
DENIAL = re.compile(r"\b(?:я )?не аллергик\b", re.I)
RESET = {
    "заново",
    "басынан",
    "отмена",
    "отменить",
    "стоп",
    "отмени все",
    "отменить все",
    "я передумал",
    "я передумала",
    "очисти корзину",
    "начать заново",
}
NEGATIVE = re.compile(r"(?:^|\s|[:=])(?:минус\s+|[-−–]\s*)\d+", re.I)
EXTRA = {
    "яйц|яиц|яич|омлет|майонез": r"яиц|яйц\w*|яич\w*",
    "гриб|шампиньон|вешенк": r"гриб\w*|шампиньон\w*",
    "лук|луков": r"лук[а]?",
}


def normalize(msg):
    msg = DENIAL.sub("", msg)
    msg = re.sub(r"\bдост\b", "доставка", msg, flags=re.I)
    msg = re.sub(r"\bзабудь про лук\b", "без лука", msg, flags=re.I)
    msg = re.sub(r"\bпалау\b", "плов", msg, flags=re.I)
    for i, w in enumerate(
        "екеуміз үшеуміз төртеуміз бесеуміз алтауымыз жетеуміз".split(), 2
    ):
        msg = re.sub(r"\b" + w + r"\b", str(i) + " адам", msg, flags=re.I)
    msg = re.sub(
        r"\b(\d+)\s*(?:people|guests|persons)\b", r"нас \1 человек", msg, flags=re.I
    )
    msg = re.sub(r"\bbudget\b", "бюджет", msg, flags=re.I)
    msg = re.sub(r"\bplov\b", "плов", msg, flags=re.I)
    for key, value in [
        ("chicken", "курицы"),
        ("beef", "говядины"),
        ("pork", "свинины"),
        ("eggs?", "яиц"),
        ("mushrooms?", "грибов"),
    ]:
        msg = re.sub(
            r"\b(?:no|without) " + key + r"\b", "без " + value, msg, flags=re.I
        )
    msg = re.sub(
        r"\bв (1[0-2]|[1-9]) (вечера|утра|дня)\b",
        lambda m: "в %02d:00"
        % (int(m[1]) % 12 + (0 if m[2].lower() == "утра" else 12)),
        msg,
        flags=re.I,
    )
    return re.sub(
        r"\bчерез (\d{1,2}) час(?:а|ов)?\b",
        lambda m: f"через {int(m[1])*60} минут",
        msg,
        flags=re.I,
    )


def cancel(c, sid, d, p, msg, dt):
    key = d.pop("cancel_target", None)
    if key and p in ("да", "ия", "подтверждаю") and "?" not in msg:
        return service.question(c, sid, d, "отмени заказ " + key, dt)
    if key and p in ("нет", "жок"):
        return "Заказ №" + key + " оставлен без изменений."
    if p in (
        "отмени мой заказ",
        "отменить мой заказ",
        "отмени заказ",
        "отменить заказ",
    ) or (
        not d.get("cart")
        and d.get("last")
        and p in ("отмена", "отмени все", "отменить")
    ):
        rows = service.sql(
            c,
            "SELECT code FROM operations WHERE sid=? AND state='new' ORDER BY created DESC LIMIT 2",
            (sid,),
        ).fetchall()
        if len(rows) > 1:
            return "Несколько заказов. Укажите номер в команде «Отмени заказ НОМЕР»."
        if rows:
            d["cancel_target"] = rows[0][0]
            return "Отменить заказ №" + rows[0][0] + "? Да или нет?"
        if not d.get("cart"):
            return "Нет заказов, доступных для отмены до принятия."
        return "Чтобы очистить корзину, напишите «заново»."


def clarify(d, p, dt, t):
    pending = d.get("clarify_item")
    if not pending:
        return
    keys = pending["keys"]
    if p in ("нет", "отмени добавление", "не надо"):
        d.pop("clarify_item")
        return "Добавление отменено. Корзину не менял."
    if p in ("корзина", "покажи корзину"):
        return b.detail(d["cart"]) + "\n" + pending["question"]
    choices = [
        k
        for k in keys
        if k in b.items
        and p
        and p in (b.words(b.items[k]["name"]), b.words(b.items[k]["name"]).split()[-1])
    ]
    if len(choices) != 1:
        return pending["question"]
    k = choices[0]
    d.pop("clarify_item")
    if not b.ok(b.items[k], d) or b.items[k]["price_kzt"] != pending["prices"][k]:
        return "Цена или наличие изменились. Повторите добавление."
    return b.basket(
        d,
        "добавь " + str(pending["qty"]) + " " + b.words(b.items[k]["name"]),
        dt,
        t,
        lambda: None,
        draft=bool(d.get("blocked")),
    )


# Restricted list grammar. Reject the entire edit when any line is unresolved.
KINDS = {
    "плов": r"плов[ау]?",
    "лагман": r"лагман(?:а|ов)?",
    "донер": r"донер(?:а|ов)?",
    "пицца": r"пицц[аыу]?",
    "кола": r"(?:кока )?кол[аыу]",
    "айран": r"айран(?:а|ов|у)?",
    "бургер": r"бургер(?:а|ов)?",
    "рамен": r"рамен(?:а|ов)?",
}
PART = re.compile(r"(?:(\d+) )?(" + "|".join(KINDS.values()) + r")(?: (каждому|всем))?")


def build_list(d, p, dt):
    if d.get("cart") or d.get("party_quotes") or d.get("quote_cart") or d.get("avoid"):
        return
    # Normalize only within this grammar. Never turn polite prose into consent.
    p = " ".join(re.sub(
        r"\b(?:пожалуйста|здравствуйте|привет|добрый день|спасибо)\b", " ", p
    ).split())
    p = re.sub(
        rf"\b({cp.N}) (?:порци\w* )?(?=(?:{'|'.join(KINDS.values())})\b)",
        lambda m: str(cp.num(m[1])) + " ", p,
    )
    p = re.sub(r"^(?:можно|нам|хотим|закажите|давайте) ", "", p)
    single = re.fullmatch(
        rf"(?:(?:нас|на) \d+ (?:человек )?)?(?:(?:хочу|закажи|дайте) )?"
        rf"\d+ (?:{'|'.join(KINDS.values())})(?: бюджет \d+(?: тг| тенге)?)?", p
    )
    if not single and " и " not in p and len(PART.findall(p)) < 2:
        return
    if not re.match(
        r"^(?:(?:нас|на) \d+ (?:человек )?)?(?:хочу |закажи |дайте )?(?:\d+ )?(?:плов|лагман|донер|пицц|кола|айран|бургер|рамен)",
        p,
    ):
        return
    if b.restaurant_ids(p) or re.search(
        "без |не |кроме|достав|остр|замени|предложи|вариант|сравни|хотим", p
    ):
        return
    size = re.match(r"(?:нас|на) (\d+)(?: человек)? ", p)
    guests = int(size[1]) if size else d.get("n")
    body = p[size.end() :] if size else p
    body = re.sub(r"^(?:хочу|закажи|дайте) ", "", body)
    budget = b.budget(p) if "бюджет" in p else d.get("budget")
    body = re.sub(r" бюджет \d+(?: \d{3})?(?: (?:тысяч|тыс|тг|тенге))?$", "", body)
    parts = list(PART.finditer(body))
    if not single and len(parts) < 2:
        if re.search(r" и \d+ [а-я]+", body) and re.match(r"\d+ ", body):
            return "Не распознал все позиции. Уточните названия. Корзину не менял."
        return
    residue = PART.sub("", body).split()
    if any(w != "и" for w in residue) or len(residue) >= len(parts):
        return "Не распознал весь список. Укажите количество и название каждой позиции. Корзину не менял."
    if any(m[1] and m[3] for m in parts):
        return "Уточните общее количество каждой позиции. Корзину не менял."
    if any(m[3] for m in parts) and not guests:
        d["list_request"] = p
        return "На сколько человек собрать заказ?"
    lines = []
    for m in parts:
        name = next(k for k, pattern in KINDS.items() if re.fullmatch(pattern, m[2]))
        qty = (
            int(m[1])
            if m[1]
            else guests if m[3] or (guests and any(x[3] for x in parts)) else 1
        )
        if not 1 <= qty <= 50:
            return "Количество должно быть от 1 до 50."
        lines.append((name, qty))
    plans = []
    for i in ([d["route"]] if d.get("route") is not None else range(len(b.names))):
        if not b.slot(i, dt + timedelta(minutes=60), "pickup"):
            continue
        cart = {}
        for name, qty in lines:
            choices = [
                x
                for x in b.items.values()
                if x["restaurant"] == b.names[i]
                and b.ok(x, d)
                and x["price_kzt"] > 0
                and re.match(r"^(?:кока )?" + name + r"\b", b.words(x["name"]))
                and not re.search("комбо|наггет|на двоих", b.words(x["name"]))
            ]
            if not choices:
                break
            k = min(choices, key=lambda x: x["price_kzt"])["id"]
            cart[k] = cart.get(k, 0) + qty
        else:
            if max(cart.values()) <= 50:
                plans.append((b.total(cart), i, cart))
    if not plans:
        return "В одном ресторане не нашёл весь набор. Корзину не менял."
    cost, i, cart = min(plans, key=lambda v: v[0])
    if budget and cost > budget:
        return (
            "Сумма "
            + b.cash(cost)
            + " выше бюджета на "
            + b.cash(cost - budget)
            + ". Корзину не менял."
        )
    d.update(
        r=i,
        cart=cart,
        n=guests or sum(q for k, q in lines if k not in ("кола", "айран")) or 1,
        step="mode",
        offered=True,
    )
    if budget:
        d["budget"] = budget
    return (
        b.names[i]
        + "\n"
        + b.detail(cart)
        + "\nИтого "
        + b.cash(cost)
        + " без доставки. Самовывоз или доставка?"
    )


def dispatch(core, c, sid, d, msg, dt, action):
    """Handle unresolved operations before the ordinary dialogue state machine."""
    text = DENIAL.sub("", msg)
    risk = HEALTH.search(text)
    # Scan the entire input for medical risks before enforcing local limits.
    if not risk and (len(msg) > 12000 or re.search(r"\d{20,}", msg)):
        return "Слишком длинное сообщение или число. Корзину не менял."
    p = b.words(msg)
    t = lambda ru, kk: kk if d.get("kk") else ru
    if risk:
        d.pop("cancel_target", None)
        d.pop("clarify_item", None)
        d.pop("party_quotes", None)
        d.pop("ready", None)
        d["food_alert"] = True
        d.pop("review_cart", None)
        d.pop("review_code", None)
        d.pop("swap_limit", None)
        if d.get("blocked") or len(msg) > 600 or re.search(
            r"allerg|anaphyla|intoleran|диабет|diabet|крапивниц|не перенош|лактоз|ал+и+рг|celiac|gluten|peanut|tree nuts",
            text,
            re.I,
        ):
            terms = [
                name
                for name, pattern in [
                    ("орех", "орех|nuts?"),
                    ("арахис", "арахис|peanut"),
                    ("молоко", "молок|milk"),
                    ("лактоза", "лактоз|lactose"),
                    ("яйцо", "яйц|яиц|egg"),
                    ("глютен", "глютен|gluten"),
                    ("кунжут", "кунжут|sesame"),
                ]
                if re.search(pattern, text, re.I)
            ]
            d.update(
                ticket="allergy",
                blocked=True,
                reason=list(dict.fromkeys(
                    d.get("reason", []) + (terms or ["Уточнить ограничение у клиента"])
                )),
            )
            return t(
                "Оформление остановлено. Нужна проверка состава оператором.",
                "Тапсырыс тоқтатылды. Құрамды оператор тексереді.",
            )
    if p == "отмена" and (d.get("swap_count") or d.get("swap_limit")):
        return core(c, sid, d, msg, dt, action)
    if p in RESET and "?" in msg:
        return "Корзину не менял. Для сброса напишите «заново»."
    if (
        not risk
        and p in RESET
        and "?" not in msg
        and not (
            p in ("отмена", "отменить", "отмени все")
            and d.get("last")
            and not d.get("cart")
        )
    ):
        alert = d.get("food_alert")
        reasons = d.get("reason", [])
        result = b.reply(d, "басынан" if d.get("kk") else "заново", dt)
        if alert:
            d.update(food_alert=True, blocked=True, reason=reasons)
            return t(
                "Корзина очищена. Ограничение сохранено. Для проверки состава обратитесь к оператору.",
                "Себет тазартылды. Шектеу сақталды. Операторға хабарласыңыз.",
            )
        return result
    normalized = normalize(msg)
    normalized_words = b.words(normalized)
    extra = [
        key for key, pat in EXTRA.items()
        if re.search(r"(?:без |исключи |не ем |без яиц и |без грибов и |забудь про )(?:" + pat + r")\b",
                     normalized_words)
    ]
    if extra and not risk:
        d.pop("clarify_item", None)
        d.pop("review_cart", None)
        d["avoid"] = sorted(set(d.get("avoid", []) + extra))
        d.update(ticket="check", blocked=True, reason=sorted(set(d.get("reason", []) + extra)))
        return "Оформление остановлено. Состав проверит оператор."
    if (
        d.get("blocked")
        and not d.get("cart")
        and not risk
        and re.search(r"плов|палау|донер|пицц|суп|лагман|хотим|хочу|нас |биз ", p)
    ):
        # Only build a draft. The operator must verify the exact basket.
        trial = {"kk": d.get("kk", False), "avoid": d.get("avoid", [])}
        if (NEGATIVE.search(msg) or re.search(r"\d[.,/]\d", msg)
                or b.invalid_guests(msg) or b.budget_expression(msg)):
            return "Уточните количество и бюджет. Оформление приостановлено."
        if not build_list(trial, normalized_words, dt):
            b.reply(trial, normalized, dt)
        if trial.get("cart") and not trial.get("event"):
            for k in (
                "r",
                "cart",
                "n",
                "budget",
                "mild",
                "children",
                "zone",
                "mode",
                "area_name",
            ):
                if k in trial:
                    d[k] = trial[k]
            d.update(ticket="check", blocked=True, step="edit")
            return (
                t(
                    "Черновик для проверки оператором. Оформление остановлено.",
                    "Оператор тексеретін нұсқа. Тапсырыс тоқтатылды.",
                )
                + "\n"
                + b.detail(d["cart"])
            )
    if d.get("blocked") and d.get("cart") and not risk and d.get("clarify_item"):
        before = d["cart"].copy()
        answer = clarify(d, p, dt, t)
        if d["cart"] != before:
            return dialogue.recheck(d, dt)
        return answer
    if d.get("blocked") or risk:
        answer = core(c, sid, d, msg, dt, action)
        if risk and not d.get("blocked"):
            d.pop("event", None)
            d.update(
                blocked=True, ticket="allergy", reason=["Уточнить состав и ограничение"]
            )
            return "Нужна проверка оператора. Оформление остановлено."
        return answer
    if NEGATIVE.search(msg) and (
        re.search("бюджет|тенге|тг|budget|₸|лимит", msg, re.I)
        or re.fullmatch(r"\s*[-−–]\s*\d+\s*", msg)
    ):
        return "Укажите положительную сумму бюджета в тенге. Корзину не менял."
    msg = normalized
    p = normalized_words
    pending = (
        cancel(c, sid, d, p, msg, dt)
        if (d.get("cancel_target") or p.startswith("отмен"))
        else None
    )
    if pending:
        return pending
    if d.get("clarify_item"):
        return clarify(d, p, dt, t)
    msg = re.sub(r"\bборщ на (\d+)\b", r"борщ на \1 человек", msg, flags=re.I)
    if re.search(r"\bборщ\w*\b", p) and not any(
        "борщ" in x["name"].lower() for x in b.items.values()
    ):
        return "Борщ в меню не найден. Корзину не менял. Показать другие супы?"
    if p in ("на завтра", "завтра") and d.get("cart"):
        if not d.get("time") and not d.get("requested_clock"):
            d["tomorrow_pending"] = True
            return "На завтра. Укажите время, например 19:00."
        msg = "завтра в " + (d.get("time", "")[11:16] or d["requested_clock"])
    elif d.get("tomorrow_pending") and re.search(r"\d{1,2}:\d\d", msg):
        d.pop("tomorrow_pending", None)
        msg = "завтра " + msg
    if d.get("list_request"):
        n = re.fullmatch(r"(?:нас |на )?(\d{1,2})(?: человек)?", p)
        if n and 1 <= int(n[1]) <= 50:
            p = "нас " + n[1] + " " + d.pop("list_request")
        else:
            d.pop("list_request", None)
    if len(PART.findall(p)) >= 2 and (
        NEGATIVE.search(msg) or re.search(r"\d[.,/]\d", msg)
    ):
        return (
            "Укажите положительное целое количество каждой позиции. Корзину не менял."
        )
    if (
        not b.invalid_guests(msg)
        and not b.budget_expression(msg)
        and not NEGATIVE.search(msg)
        and not re.search(r"\d[.,/]\d", msg)
    ):
        result = build_list(d, p, dt)
        if result:
            return result
    result = core(c, sid, d, msg, dt, action)
    if (
        d.get("time")
        and d.get("cart")
        and re.search(r"через \d+ мин|\d+:\d+", msg)
        and d["time"][11:16] not in result
    ):
        from datetime import datetime

        result = (
            t("Желаемое время ", "Қалаған уақыт ")
            + datetime.fromisoformat(d["time"]).strftime("%d.%m %H:%M")
            + "\n"
            + result
        )
    return result
