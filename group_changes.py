"""Parse group changes from the original message and commit one validated cart."""

from copy import deepcopy
from dataclasses import dataclass
from datetime import timedelta
import re
import bot as b
import context_plan as cp
import order_plan as op

CHILD = r"(?:детей|дети|детям|ребенок|ребенка|ребят|балалар\w*|бала\w*)"
ADULT = r"(?:взросл\w*|ересек\w*)"
UNIT = r"(?:порц\w*|штук\w*|шт|дана|блюд\w*|дон[её]р\w*|д[её]н[её]р\w*|бургер\w*|пицц\w*|ролл\w*|суши|плов\w*|пилав\w*|айран\w*|напит\w*|сок\w*|кебаб\w*|шаурм\w*|сэндвич\w*|самс\w*|дур[ую]м\w*|суп\w*|лагман\w*|шашлык\w*|наггетс\w*|пиде|чизбургер\w*|рамен\w*|онигири|палау|сусын\w*)"
MILD = re.compile(
    r"не ?остр|без остр|не (?:едят|ест|любят) остр|остр\w* не (?:едят|ест)|ащы (?:жеме|емес|болмасын)|ащысыз"
)
EACH = re.compile(
    r"\b(?:только детям|только взросл\w*|балаларга|ересектерге|кажд\w*|всем|на человека|на гостя|аркайсы\w*|ар адам\w*|барлыгына|бирден|адам басына)\b"
)
CHANGE = re.compile(
    r"пересобер|пересчита|собери заново|кайта жина|кайта есепте|сохрани разнообразие"
)
NEG = re.compile(
    r"\b(?:не (?:нужно |надо )?(?:добав\w*|клади|бери|хочу|нуж\w*)|без напитков|без айрана|коспа\w*|керек емес)\b"
)
ADD = re.compile(
    r"\b(?:добав\w*|докин\w*|полож\w*|возьми|дай|давай|купи|закажи|кос(?:шы|ыныз|айык)?|алайык)\b"
)


def invalid_items(text):
    # Prices, serving sizes and times are distinct from quantities.
    raw = b.norm(text)
    for m in re.finditer(
        rf"(?<![\w.,/])((?:[−-]\s*)?\d+(?:[.,/]\d+)?)\s*(?:[xх×]\s*)?(?:{UNIT})\b", raw
    ):
        token = m[1]
        if re.search(r"(?:бюджет|лимит|сумма|до|цена|акша)\s*$", raw[: m.start()]):
            continue
        if len(token) > 3 or not token.isdecimal() or not 1 <= int(token) <= 50:
            return True
    if re.search(rf"\b{UNIT}\s*[−-]?\d+[.,/]\d+\s*(?:шт|порц|дана)", raw):
        return True
    return bool(
        re.search(rf"\b{UNIT}\s*(?:[xх×]|в количестве|по)\s*[−-]?\d+[.,/]\d+", raw)
    )


def children(p):
    m = re.search(rf"\b({cp.N})\s+{CHILD}\b", p)
    if m:
        return cp.num(m[1])
    m = re.search(rf"\b{CHILD}\s+({cp.N})\b(?!\s*(?:тыс|мын|тенге|лет))", p)
    if m:
        return cp.num(m[1])
    if re.search(r"без детей|бала(?:лар)?сыз|балалар жок", p):
        return 0


def initial_family(p):
    return children(p) is not None and bool(
        re.search(
            r"из них|включая|среди них|оның ішінде|онын ишинде|сонын ишинде|всего|семейн|отбас",
            p,
        )
        or re.search(rf"\b{cp.N}\s+(?:{ADULT}|человек|гост\w*|адам)", p)
        or re.search(rf"\b(?:нас|биз) {cp.N}\b", p)
    )


def family_line(d, t):
    n = d.get("children")
    if not n:
        return ""
    note = t(f"Детей — {n}.", f"Бала саны — {n}.")
    if all(
        b.items[k]["spiciness"] == "неострое" and not b.items[k]["spiciness_note"]
        for k in d["cart"]
        if b.items[k]["kind"] == "main"
    ):
        note += t(
            " По меню все блюда неострые.", " Мәзір бойынша барлық тағам ащы емес."
        )
    return note + "\n"


def zone(p):
    area = b.place(p)
    if area or re.search(r"пригород|за город|кала сырт|каладан тыс", p):
        return "suburb", area
    if re.search(r"по городу|в черте города|кала иш|калага|калада", p):
        return "city", None
    return None, None


def set_delivery(d, p):
    z, area = zone(p)
    if re.search(r"самовывоз|заберу сам|озим аламын", p):
        d["mode"] = "pickup"
        for k in ("zone", "area_name", "address"):
            d.pop(k, None)
    elif z or re.search("достав|привез|жеткиз", p):
        d["mode"] = "delivery"
        if z:
            if d.get("zone") != z or d.get("area_name") != area:
                d.pop("address", None)
            d["zone"] = z
            if area:
                d["area_name"] = area
            else:
                d.pop("area_name", None)


def quote_note(d, dt, t):
    z = d.get("zone")
    if d.get("mode") != "delivery" or not z:
        return ""
    q = b.quote(b.total(d["cart"]), z, b.minute(dt))
    name = d.get("area_name") or (
        t("За город", "Қала сырты") if z == "suburb" else t("По городу", "Қала ішінде")
    )
    line = (
        name
        + " · "
        + (
            t("доставка от ", "жеткізу кемінде ") + b.cash(q["fee"])
            if q["fee"]
            else t("бесплатная доставка", "жеткізу тегін")
        )
    )
    line += (
        t(
            " при заказе от " if not q["fee"] else ". Бесплатно от ",
            ". Тегін жеткізу шегі — ",
        )
        + b.cash(b.delivery["free_from_" + z + "_kzt"])
        + ".\n"
    )
    if q["fee"]:
        line += t("С доставкой от ", "Жеткізумен кемінде ") + b.cash(q["total"]) + ".\n"
    return line


@dataclass
class Changes:
    guests: int
    limit: int
    children: int
    drink: str | None
    quantity: int
    preview: bool
    mild: bool


def parse(d, raw):
    p = b.words(raw)
    change = cp.parse(b.norm(raw), d)
    child = children(p)
    each = EACH.search(p)
    drink_terms = [key for key, pattern in op.ALIASES.items() if op.has(pattern, p)]
    explicit = None
    if not each and len(drink_terms) == 1 and ADD.search(p):
        explicit = re.search(rf"\b({cp.N}) (?:{op.ALIASES[drink_terms[0]]})\b", p)
    wants = bool((each or explicit) and (drink_terms or re.search("напит|сусын", p)))
    delivery = bool(zone(p)[0] or re.search("достав|жеткиз|самовывоз", p))
    changed = change.guests is not None or change.budget is not None
    if not (
        (wants and (changed or delivery or child is not None or CHANGE.search(p)))
        or (
            changed
            and (delivery or child is not None or d.get("children"))
            and (CHANGE.search(p) or d.get("children"))
        )
    ):
        return None
    if op.relevant(p) and not wants:
        return None
    if not wants and drink_terms:
        return None
    if re.search(
        r"замени|убери|удали|вместо|время|через \d|завтра|подтверж|отмен|скидк|без (?:мол|лук|свин|сыр)|самовывоз или|\d{1,2}:\d{2}",
        b.norm(raw),
    ):
        return "complex"
    if change.ambiguous or len(drink_terms) > 1:
        return "complex"
    n = change.guests if change.guests is not None else d["n"]
    limit = change.budget if change.budget is not None else d.get("budget")
    if child is None:
        child = d.get("children", 0)
    if not 1 <= n <= 50 or not 0 <= child <= n:
        return "size"
    if limit is None or not 1 <= limit <= 100_000_000:
        return "budget"
    drink = None
    qty = 0
    if wants and not NEG.search(p):
        if not drink_terms:
            return "drink"
        drink = drink_terms[0]
        qty = cp.num(explicit[1]) if explicit else n
        if re.search(
            r"каждому взросл|всем взросл|только взросл|только для взросл|ересектерге", p
        ):
            qty = n - child
        elif re.search(r"каждому ребен|всем детям|только детям|балаларга", p):
            qty = child
        except_n = re.search(rf"\b(?:кроме|за исключением) ({cp.N})\b", p)
        if except_n:
            qty -= cp.num(except_n[1])
        elif re.search("кроме детей|детям не надо|балалардан баска", p):
            qty = n - child
        elif re.search(r"\bкроме\b", p):
            return "complex"
        factor = re.search(rf"\bпо ({cp.N})\b", p)
        if factor:
            qty *= cp.num(factor[1])
        if not 1 <= qty <= 50:
            return "size"
    # A fallback instruction at the end does not turn an explicit selection
    # into a hypothetical question. Keep earlier conditional clauses intact.
    condition = re.sub(
        r"\bесли (?:мы )?не (?:укладываемся|уложимся|вписываемся|хватит денег) (?:то )?предложи(?:те)? (?:замену|альтернативу|вариант подешевле)$",
        "",
        p,
    )
    preview = bool(
        (
            change.preview
            and (
                not re.search(r"\b(?:беру|выбираю|возьми|пересобери|добавь)\b", p)
                or cp.PREVIEW.search(condition)
            )
        )
        or op.READ_ONLY.search(p)
        or re.search(
            r"что будет|только посчитай|пока не|не меняй|не оформляй|сколько будет если|жай есепте",
            p,
        )
    )
    return Changes(
        n,
        limit,
        child,
        drink,
        qty,
        preview,
        bool(MILD.search(p) or b.diet.MILD.search(p) or d.get("mild")),
    )


def apply(d, msg, dt, t, dialogue):
    """Validate the entire update on a snapshot. On failure the original is untouched."""
    p = b.words(msg)
    if d.get("blocked") or d.get("review_cart") or not d.get("cart") or not d.get("n"):
        return
    plan = parse(d, msg)
    if plan is None:
        return
    unchanged = t(" Корзину не менял.", " Себет өзгерген жоқ.")

    def error(key):
        return {
            "size": t(
                "Уточните число гостей, детей и порций. Всего может быть от 1 до 50 гостей.",
                "Қонақ, бала және порция санын нақтылаңыз. Жалпы саны 1–50 адам.",
            ),
            "drink": t(
                "Какой напиток из меню добавить?", "Мәзірден қандай сусын қосайын?"
            ),
            "complex": t(
                "Уточните, какие позиции оставить и сколько порций нужно.",
                "Қандай тағам қалсын және неше порция керек?",
            ),
            "budget": t("Какой бюджет на всех?", "Жалпы бюджет қанша?"),
            "menu": t(
                "Нет подходящей замены в этом ресторане. Подобрать другой?",
                "Бұл мейрамханада сәйкес тағам жоқ. Басқасын қараймыз ба?",
            ),
        }[key] + unchanged

    if isinstance(plan, str):
        return error(plan)
    trial = deepcopy(d)
    trial.update(
        n=plan.guests, budget=plan.limit, children=plan.children, mild=plan.mild
    )
    if plan.mild:
        trial["hot"] = False
    set_delivery(trial, p)
    i = d["r"]
    if not b.slot(i, dt + timedelta(minutes=60), trial.get("mode")):
        nxt = b.nearest(i, dt, trial.get("mode"))
        return (
            t(
                "Кухня или доставка недоступна. Ближайшее время — ",
                "Асхана немесе жеткізу қызметі жабық. Ең жақын уақыт — ",
            )
            + nxt.strftime("%d.%m %H:%M")
            + unchanged
        )
    chosen = d["cart"]
    economy = False
    if d.get("pending", {}).get("choose"):
        first = op.has(op.FIRST, p)
        economy = op.has(op.CHOICE, p)
        if first == economy:
            return dialogue.choice_prompt(d)
        if not dialogue.valid_option(d, d["pending"], dt):
            return error("menu")
        if economy:
            chosen = d["pending"]["after"]
    elif op.has(op.CHOICE, p) and op.has(op.PICK, p):
        return error("complex")
    fixed = {k: v for k, v in chosen.items() if b.items[k]["kind"] != "main"}
    mains = {k: v for k, v in chosen.items() if k not in fixed}
    if not mains or sum(mains.values()) != d["n"]:
        return error("complex")
    if not all(b.ok(b.items[k], trial) for k in fixed):
        return error("menu")
    if plan.drink:
        candidates = [
            k for k, title in op.catalog(trial).items() if title == plan.drink
        ]
        if len(candidates) != 1:
            others = [
                b.items[k]["name"] + " · " + b.cash(b.items[k]["price_kzt"])
                for k in op.catalog(trial)
            ][:2]
            return (
                t("Не нашёл этот напиток в меню. ", "Мәзірден бұл сусынды таппадым. ")
                + ", ".join(others)
                + unchanged
            )
        key = candidates[0]
        if re.search(r"\bеще\b|тагы", p):
            fixed[key] = fixed.get(key, 0) + plan.quantity
        else:
            fixed[key] = plan.quantity
        if fixed[key] > 50:
            return error("size")
    n = plan.guests
    # Keep the mix when possible, distribute the remainder in menu order.
    if n != d["n"]:
        mains = {
            k: n // len(mains) + int(j < n % len(mains))
            for j, k in enumerate(list(mains)[:n])
        }
    new = {**mains, **fixed}
    original_cost = dialogue.amount(trial, new, dt)
    initial_mains = mains.copy()
    if not all(b.ok(b.items[k], trial) for k in mains) or (
        not economy
        and dialogue.amount(trial, new, dt) > plan.limit
        and (CHANGE.search(p) or n != d["n"])
    ):
        if economy:
            return error("menu")
        mains = b.choose(i, dict(trial, budget=plan.limit - b.total(fixed)))
        if not mains:
            return error("menu")
        new = {**mains, **fixed}
    if sum(mains.values()) != n or any(
        not b.ok(b.items[k], trial) or b.items[k]["restaurant"] != b.names[i]
        for k in new
    ):
        return error("menu")
    trial["cart"] = new
    cost = dialogue.amount(trial, new, dt)
    title = (
        b.names[i]
        + t(f" · {n} чел. · бюджет ", f" · {n} адам · бюджет ")
        + b.cash(plan.limit)
        + "\n"
        + family_line(trial, t)
    )
    if cost > plan.limit or plan.preview:
        return (
            family_line(trial, t)
            + dialogue.budget_view(trial, dt)
            + "\n"
            + quote_note(trial, dt, t)
            + t("Предварительный расчёт.", "Алдын ала есеп.")
            + unchanged
        )
    dialogue.reset_checkout(trial)
    for k in ("cheap_option", "swap_count", "offer_price", "ready_key", "time"):
        trial.pop(k, None)
    left = plan.limit - cost
    preview_bill = (
        trial.get("mode") == "delivery"
        and trial.get("zone")
        and not trial.get("address")
    )
    message = title
    trial.pop("substitution", None)
    added = [k for k in mains if k not in initial_mains]
    if original_cost > plan.limit and added:
        changed = ", ".join(b.items[k]["name"] for k in added)
        message += t(
            f"Исходный состав стоил бы {b.cash(original_cost)}, на {b.cash(original_cost-plan.limit)} выше бюджета. Чтобы уложиться, включил в корзину «{changed}».\n",
            f"Бастапқы нұсқа {b.cash(original_cost)}, бюджеттен {b.cash(original_cost-plan.limit)} артық. Сондықтан себетке «{changed}» қостым.\n",
        )
        trial["substitution"] = dict(
            keys=added, cart=new.copy(), limit=plan.limit, initial=original_cost
        )
    message += b.detail(new) + "\n"
    if not preview_bill:
        message += (
            quote_note(trial, dt, t) + t("Итого ", "Барлығы ") + b.cash(cost) + "\n"
        )
    message += (
        t("Остаток бюджета", "Бюджет қалдығы")
        + (" — " if cost == b.total(new) else t(" до ", " ең көбі "))
        + b.cash(left)
        + "\n"
    )
    result = b.checkout(trial, "", dt, t, message, False, False, False)
    d.clear()
    d.update(trial)
    return result
