"""Shared MK Family order engine for WhatsApp and the demo chat."""

from menu import items as raw_items, restaurants, delivery, left, quote, proteins
import re
import diet
from collections import Counter
from rapidfuzz.distance import DamerauLevenshtein
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from contextvars import ContextVar
from collections.abc import Mapping

current_menu = ContextVar("catalog", default=raw_items)


class Catalog(Mapping):
    def __getitem__(self, k):
        return current_menu.get()[k]

    def __len__(self):
        return len(current_menu.get())

    def __iter__(self):
        return iter(current_menu.get())

    def values(self):
        return current_menu.get().values()


items = Catalog()

names = [r["name"] for r in restaurants]
why = [
    "турецкий фастфуд",
    "паназиатская кухня",
    "халал-фастфуд",
    "пекарня и завтраки",
    "узбекская кухня",
    "семейная кухня и детское меню",
    "казахская кухня",
    "кофе и десерты",
]
whykk = [
    "түрік фастфуды",
    "паназиялық ас",
    "халал фастфуд",
    "наубайхана және таңғы ас",
    "өзбек асханасы",
    "отбасылық және балалар мәзірі",
    "қазақ асханасы",
    "кофе мен десерттер",
]
routes = [
    "taksim|таксим|турец|турик|фастфуд",
    "wok|вок поинт|азиат|азия|корей|япон|китайск",
    "friday|фрайд|халал",
    "\\bnan\\b|\\bнан\\b|пекар|выпеч",
    "afsona|афсона|узбек|озбек",
    "afsona family|афсона фэмили|детск|детям|балалар|ребен",
    "sarqyt|саркыт|казах|казак|улттык",
    "traveler|тревел|кофейн",
]
terms = {
    "пицц": "пицц",
    "донер|донэр|донар": "донер",
    "беш|бесбар|ет ас": "бешбармак",
    "куырд|кауырд": "куырдак",
    "плов|палау": "плов",
    "борщ": "борщ",
    "ролл": "ролл",
    "суши": "суши",
    "рамен|рамэн": "рамен",
    "лагман": "лагман",
    "бургер": "бургер",
    "манты|манты|мәнті": "мант",
    "шашлык": "шашлык",
    "суп|сорпа": "суп",
    "дурум": "дурум",
    "пиде": "пиде",
    "сомян": "сомян",
    "жареный рис": "жареный рис",
    "салат": "салат",
    "завтрак|тангы ас": "завтрак",
    "кофе|латте": "кофе",
    "десерт|татти|сладк": "десерт",
    "торт": "торт",
    "шницель": "шницель",
    "вок\\b": "вок",
    "чай\\b|шай\\b": "чай",
    "комбо": "комбо",
    "айран": "айран",
    "стейк": "стейк",
    "круассан": "круассан",
    "паста": "паста",
    "кебаб": "кебаб",
    "хинкал": "хинкал",
    "омлет": "омлет",
    "лимонад": "лимонад",
}


def norm(s):
    return s.lower().translate(str.maketrans("әғқңөұүіёһ", "агкноууиех")).strip()


def cash(n):
    return f"{n:,} ₸".replace(",", " ")


def total(cart):
    return sum(items[k]["price_kzt"] * v for k, v in cart.items())


def detail(cart):
    return "\n".join(
        f"{v} × {items[k]['name']} · {cash(v*items[k]['price_kzt'])}"
        for k, v in cart.items()
    )


def now():
    return datetime.now(ZoneInfo("Asia/Aqtobe")).replace(second=0, microsecond=0)


def minute(dt):
    return dt.hour * 60 + dt.minute


def slot(i, dt, mode):
    # One branch must cover the full preparation interval.
    for b in restaurants[i]["branches"]:
        start = dt - timedelta(minutes=delivery["min_minutes"])
        if left(b, minute(start)) >= (dt - start).seconds // 60 and (
            mode != "delivery" or left(delivery, minute(start)) >= 60
        ):
            return b["address"]


def nearest(i, dt, mode):
    for off in range(60, 1600):
        at = dt + timedelta(minutes=off)
        if slot(i, at, mode):
            return at


def suggested_slot(i, dt, mode):
    # Keep the same slot throughout checkout, subject to opening hours.
    first = nearest(i, dt, mode)
    for extra in range(10, 0, -1):
        buffered = dt + timedelta(minutes=60 + extra)
        if first < buffered and slot(i, buffered, mode):
            return buffered
    return first


def budget_expression(text):
    """Recognize arithmetic before tokenizing. Never evaluate a customer's text."""
    s = norm(text)
    money = r"(?:бюджет\w*|лимит\w*|денег|каражат\w*|акша\w*)"
    label = re.search(rf"\b{money}\b", s)
    if re.search(
        r"√|∫|∑|\b(?:интеграл|логарифм|факториал|корень из|сумма от|формул[аы])\b|\b(?:log\d*|ln|sin|cos|tan|sqrt|pow|abs|exp)\s*\(",
        s,
    ):
        return True
    if label:
        tail = s[label.end() :].strip()
        if re.match(r"^(?:=|:)\s*(?:[a-zа-я_]+\s*\(|[([]|[-−]\s*\d)", tail):
            return True
        if re.search(
            r"\d\s*(?:в степени|умножить на|разделить на|плюс|минус|косу|алу|кобейту|болу)\s*\d",
            tail,
        ):
            return True
        if re.search(
            r"\d(?:\s*(?:тыс\w*|мын|тенге|тг|₸|[кk]))?\s*[-−]\s*\d{3,}\b", tail
        ):
            return True
    # Keep ordinary dates, times, guest ranges and menu quantities intact.
    if (
        not label
        and not re.fullmatch(r"[\d\s()=+*×xх.,/÷^!−%₸-]+", s)
        and not re.search(r"\d\s*(?:тенге|тг|₸)", s)
    ):
        return False
    return bool(
        re.search(
            r"(?:\d|\)|!)(?:\s*(?:тыс\w*|мын|тенге|тг|₸|[кk]))?\s*(?:[+*×÷^−%]|[хx](?=\s*\d)|/(?!\d{1,2}/))\s*(?:\d|\()",
            s,
        )
        or re.search(r"(?:^|=)\s*\d{3,}\s*-\s*\d+\s*$", s)
        or re.search(r"\d\s*=\s*\d", s)
    )


def budget(s):
    if budget_expression(s) or re.search(r"(?:^|бюджет\s*|лимит\s*)(?:минус\s+|[-−–]\s*)\d",s):
        return None
    s = re.sub(r"(?<=\d)\s+(?=\d{3}\b)", "", s)
    explicit = re.search(
        r"(?:бюджет(?:имиз|им|ом)?|лимит|до|в пределах|на всех)\s*(?:до|в|—|:|=)?\s*(\d{1,8}(?:[.,]\d+)?)(?:\s*(тыс|мын\b|[кk]\b))?(?!\d)",
        s,
    )
    if explicit:
        return int(float(explicit[1].replace(",", ".")) * (1000 if explicit[2] else 1))
    if m := re.search(r"(\d{1,4}(?:[.,]\d+)?)\s*(?:тыс|мын\b|[кk]\b)", s):
        return int(float(m[1].replace(",", ".")) * 1000)
    if m := re.search(r"\b(\d{3,8})(?!\d)\s*(?:₸|тг|тенге|руб|\b)", s):
        return int(m[1])
    if m := re.search(r"(?:до|бюджет)\s*(\d+)\b", s):
        return int(m[1])


def number(s):
    import context_plan as cp

    explicit = re.search(
        rf"\b(?:нас|биз|бизге|компания из|гостей|людей)\s+(?:будет |около |примерно |где[ -]то )?({cp.N})\b(?!\s*(?:тыс|мын|тенге|тг|₸|[кk]\b))",
        s,
    )
    if explicit:
        return cp.num(explicit[1])
    collective = re.search(
        r"\b(вчетвером|впятером|вшестером|всемером|восьмером|вдевятером|вдесятером)\b",
        s,
    )
    if collective:
        return cp.num(collective[1])
    reverse = re.search(
        rf"\b(?:человек|гостей|людей)\s+(?:около |примерно |где[ -]то )?({cp.N})\b(?!\s*(?:тыс|тенге|тг|₸|[кk]\b|из |не |едят|ест |будут))",
        s,
    )
    if reverse and not re.search(rf"\b(?:нас|биз|на)\s+{cp.N}\b|\b{cp.N}\s+человек", s):
        return cp.num(reverse[1])
    group = re.search(rf"\b({cp.N})\s+{cp.PERSON}", s)
    if group:
        return cp.num(group[1])
    s = re.sub(r"\b(?:еки|два|две|2)\s+(?:нуска\w*|вариант\w*|набор\w*)", "", s)
    if m := re.search(
        r"\b(\d{1,3})\s*(?:адам|чел|гост|персон|порц|кісі|киси|штук)|(?:нас|биз|на |для )\s*(\d{1,2})\b(?!\s*(?:тыс|мын|:|₸))",
        s,
    ):
        return int(m[1] or m[2])
    for n, w in enumerate(
        [
            "одного|один|одна|бир адам|жалгыз",
            "двоих|двое|двух|еки|екеумиз|вдвоем",
            "троих|трое|трех|уш|ушеумиз|втроем",
            "четверых|четверо|торт адам|тортеумиз",
            "пятерых|пятеро|бес адам",
            "шестерых|шестеро|алты",
            "семерых|жети",
            "восьмерых|сегиз",
            "девятерых|тогыз",
            "десятерых|он адам",
        ],
        1,
    ):
        if re.search(r"\b(" + w + r")\b", s):
            return n


def ok(x, d):
    if x["review"] or not x.get("available", True):
        return False
    if d.get("mild") and (x["spiciness"] != "неострое" or x["spiciness_note"]):
        return False
    if any(p in diet.FILTER.values() for p in d.get("avoid", [])) and not x["proteins"] and re.search("кебаб|рублен|мясн|фарш|бургер|колбас|сосиск",x["text"]):
        return False
    if any(re.search(p, x["text"]) for p in d.get("avoid", [])):
        return False
    return True


def candidates(i, d):
    a = []
    for x in items.values():
        if x["restaurant"] != names[i] or not ok(x, d):
            continue
        title = norm(x["name"])
        cat = norm(x["category"])
        q = d.get("q")
        if d.get("hot") and x["spiciness"] != "острое":
            continue
        if d.get("kids") and cat != "детское меню":
            continue
        if d.get("protein") and not set(x["proteins"]).intersection(d["protein"]):
            continue
        if d.get("exact"):
            if d["exact"] == x["id"]:
                a.append(x)
            continue
        if q:
            if q == "кофе":
                if not re.search("латте|капучино|эспрессо|американо|раф |кофе", title):
                    continue
            elif q == "чай":
                if not re.search(r"\bчай\b", title):
                    continue
            elif q == "ролл":
                if ("ролл" not in title and cat != "роллы") or re.search(
                    "бургер|онигири", title
                ):
                    continue
            elif q == "бургер":
                if "бургер" not in title and cat != "бургер":
                    continue
            elif q == "суши":
                if "суши" not in title and "суши" not in cat:
                    continue
            elif q not in title and q not in cat:
                continue
            if d.get("extra") and d["extra"] not in norm(x["text"]):
                continue
        elif not d.get("kids"):
            if x["kind"] != "main" or re.search(
                "спешл|детское|салат|сладк|японск|тесто|на компанию", cat
            ):
                continue
            if re.search(
                "кофе|латте|соус|лимонад|напит|капучино|эспрессо|морожен|чай |боул брек",
                title,
            ):
                continue
        if d.get("hearty") and (
            ("онигири" in title and not q)
            or not x["proteins"]
            or "суп" in cat
            or "салат" in cat
        ):
            continue
        if re.search(r"на (?:\d|двоих)|ассорти|сет |хан-плов", title):
            continue
        a.append(x)
    return a


def choose(i, d):
    a = candidates(i, d)
    if not a:
        return
    n = d["n"]
    limit = d.get("budget", 10**9)

    def rank(x):
        preferred = [
            "MK023",
            "MK068",
            "MK063",
            "MK105",
            "MK115",
            "MK302",
            "MK445",
            "MK545",
            "MK546",
        ]
        id = x["id"]
        return (
            preferred.index(id) if id in preferred else 20,
            abs(x["price_kzt"] - min(limit // n, 2900)),
        )

    a.sort(key=rank)
    cheap = min(a, key=lambda x: x["price_kzt"])
    result = Counter()
    spent = 0
    for j in range(n):
        valid = [
            x
            for x in a
            if x["price_kzt"] + spent + (n - j - 1) * cheap["price_kzt"] <= limit
        ]
        x = (
            min(valid, key=lambda y: (result[y["id"]], rank(y)))
            if valid and not d.get("q") and j < 3
            else (valid or [cheap])[
                j % min(3, len(valid)) if valid and not d.get("q") else 0
            ]
        )
        result[x["id"]] += 1
        spent += x["price_kzt"]
    return dict(result)


def addon(d):
    cart = d["cart"]
    target = detail(cart).lower()
    pool = [
        x
        for x in items.values()
        if x["restaurant"] == names[d["r"]]
        and x["id"] not in cart
        and ok(x, d)
        and (x["kind"] in ["drink", "dessert"] or x["category"] == "Салаты")
    ]

    def score(x):
        s = x["name"].lower()
        price = x["price_kzt"]
        pair = (
            "айран|кола"
            if "донер" in target
            else (
                "чай|компот"
                if "плов" in target
                else "десерт|пирожн" if d.get("q") == "кофе" else "вода|бонаква|чай|сок"
            )
        )
        return (
            total(cart) + price > d.get("budget", 10**9),
            not re.search(pair, s),
            price,
        )

    if pool:
        return min(pool, key=score)["id"]


def words(s):
    return " ".join(re.findall(r"[а-яa-z0-9]+", norm(s)))


def answer_kind(s):
    # Match the entire reply. Never infer consent just from its first word.
    p = words(s)
    if not p:
        return {"👍": "yes", "✅": "yes", "👎": "no", "❌": "no"}.get(s.strip())
    if "👎" in s or "❌" in s:
        return "no"
    if re.search(
        r"\b(нет+|не|нету|неа|жок|керек емес|отказываюсь|откажусь|жарамайды|колайсыз|передумал[аи]?|неет|ненадо|без добавок)\b",
        p,
    ):
        return "no"
    if re.search(r"\b(?:но|кроме|потом|позже|отмена|стоп|или)\b", p) or "?" in s:
        return None
    p = re.sub(r"\b(пожалуйста|спасибо|рахмет)\b", "", p)
    p = " ".join(p.split())
    if re.fullmatch(
        r"(?:да+ |ага |ну |ок |конечно |иа |ия )?(?:да+|ага|угу|ок|окей|хорошо|давай(?:те)?|беру|ладно|конечно|соглас(?:ен|на)|верно|точно|отлично|супер|все верно|все правильно|все ок|иа|ия|жарайды|макул|келистем|болады|арине|дурыс|растаймын|окей да|ok|yes)",
        p,
    ):
        return "yes"
    if re.fullmatch(
        r"(?:да |конечно )?(?:оформляй(?:те)?|оформить|подтвердить|заказываю)(?: заказ)?",
        p,
    ):
        return "confirm"
    if re.fullmatch(
        r"(?:да |ага |ок |хорошо )?(?:(?:все|мне|это|время|это время|мне все|меня|меня все) )?(?:подходит|устраивает|подойдет|удобно)|уакыт (?:жарайды|колайлы)",
        p,
    ):
        return "fits"
    m = re.fullmatch(
        r"(?:да |конечно |я )?([а-я]+)(?: (заказ|время(?: подходит)?|все подходит|подходит))?",
        p,
    )
    if m:
        token, tail = m.groups()
        if (
            token.startswith(("по", "па"))
            and DamerauLevenshtein.distance(token, "подтверждаю") <= 2
        ):
            return "fits" if tail and tail != "заказ" else "confirm"
        for target, kind in [
            ("подходит", "fits"),
            ("устраивает", "fits"),
            ("конечно", "yes"),
            ("хорошо", "yes"),
            ("согласен", "yes"),
            ("растаймын", "yes"),
        ]:
            if (
                not tail
                and token[:2] == target[:2]
                and DamerauLevenshtein.distance(token, target) <= 1
            ):
                return kind


def offer_decision(d, s):
    """Only accept a whole reply referring to the current, priced add-on."""
    k = d.get("offer")
    if (
        d.get("step") != "offer"
        or not k
        or k not in items
        or "?" in s
        or "👎" in s
        or "❌" in s
    ):
        return
    p = words(s)
    x = items[k]
    targets = [re.escape(words(x["name"])), "его", "ее", "это", "оны"]
    if x["kind"] == "drink":
        targets += ["напиток", "напитка", "попить", "сусын", "сусынды"]
    elif x["kind"] == "dessert":
        targets += ["десерт", "татти"]
    target = "(?:" + "|".join(targets) + ")"
    p = " ".join(re.sub(r"\b(?:пожалуйста|пж|рахмет|спасибо)\b", "", p).split())
    if re.fullmatch(
        rf"(?:да )?(?:нет |не надо |без )?(?:не добавляй |не нужно )?{target} (?:не нужен|не надо|не нужно|керек емес|коспа)",
        p,
    ) or re.fullmatch(rf"(?:нет |да )?(?:не добавляй|не надо|без) {target}", p):
        return False
    action = r"(?:добавь|добавьте|добавить|давай|давайте|беру|возьму|бери|хочу|кос|косшы|косыныз)"
    if re.fullmatch(
        rf"(?:(?:да+|ага|конечно|ок|хорошо|иа|ия|жарайды|давай) )?(?:{action}(?: мне)?(?: {target})?|{target} {action}(?:шы)?|{target} аламын)",
        p,
    ):
        return True
    if re.fullmatch(rf"(?:да|ага|ия|иа|конечно) {target}", p):
        return True


def restaurant_reason(d, t, include_prompt=True):
    cart = d["cart"]
    i = d["r"]
    amount = total(cart)
    mains = [items[k] for k in cart if items[k]["kind"] == "main"]
    count = sum(n for k, n in cart.items() if items[k]["kind"] == "main")
    matches = count == d.get("n") and count > 0
    chicken = matches and all(x["tag"] == "chicken" for x in mains)
    mild = (
        matches
        and d.get("mild")
        and all(x["spiciness"] == "неострое" and not x["spiciness_note"] for x in mains)
    )
    if chicken and mild:
        reason = t(
            f"В {names[i]} каждому можно взять неострое блюдо из курицы.",
            f"{names[i]} мәзірінен әр адамға ащы емес тауық тағамын таңдадым.",
        )
    elif matches:
        food = t("по одному блюду", "бір тағамнан")
        if chicken:
            food = t("по одному блюду из курицы", "бір тауық тағамынан")
        if mild:
            food = t(
                "по одному неострому блюду" + (" из курицы" if chicken else ""),
                "бір ащы емес " + ("тауық тағамынан" if chicken else "тағамнан"),
            )
        reason = t(
            f"В {names[i]} нашлось {food} на каждого.",
            f"{names[i]} мәзірінен әр адамға {food} таңдадым.",
        )
    else:
        reason = t(
            f"Выбрал {names[i]} — это {why[i]}.",
            f"{names[i]} мейрамханасын таңдадым — {whykk[i]}.",
        )
    if matches and not chicken:
        reason = t(
            f"Выбрал {names[i]} ({why[i]}) — ", f"{names[i]} ({whykk[i]}) — "
        ) + t(
            f"набор на {count} чел., разных блюд — {len(mains)}.",
            f"{count} адамға {len(mains)} түрлі тағам бар.",
        )
        if mild:
            reason += t(" Все блюда по меню неострые.", " Мәзір бойынша бәрі ащы емес.")
    budget = d.get("budget")
    cost = cash(amount)
    if budget and amount <= budget:
        reason += t(
            f" Весь набор стоит {cost} при бюджете {cash(budget)}.",
            f" {d['n']} адамға {cost}. Бюджетіңіз — {cash(budget)}.",
        )
    else:
        reason += t(f" Еда обойдётся в {cost}.", f" Тағамдар құны — {cost}.")
    return reason + "\n" + prompt(d, t) if include_prompt else reason


def prompt(d, t):
    if d.get("pending", {}).get("choose"):
        return t(
            "Какой набор выбираете — 1 или 2?", "Қай нұсқаны таңдайсыз — 1 әлде 2?"
        )
    hints = {
        "time": (
            "Подходит время {time}? Ответьте «да» или укажите ЧЧ:ММ.",
            "{time} уақыты жарай ма? Иә немесе басқа уақытты жазыңыз.",
        ),
        "payment": (
            "Как оплатите? Kaspi, карта или наличные?",
            "Kaspi, карта немесе қолма-қол?",
        ),
        "confirm": (
            "Подтвердить этот демо-заказ? «Да», «нет» или «отмена».",
            "Сынақ тапсырысын растайсыз ба? «Иә», «жоқ» немесе «басынан».",
        ),
        "mode": (
            "Вам удобнее самовывоз или доставка?",
            "Өзіңіз аласыз ба, әлде жеткізу керек пе?",
        ),
        "zone": ("По городу или за город?", "Қала ішінде ме, әлде қала сыртында ма?"),
        "address": (
            "Укажите вымышленный адрес, например «Тестовая 7».",
            "Ойдан шығарылған мекенжай жазыңыз, мысалы «Сынақ 7».",
        ),
        "offer": ("Добавить {item}? Да или нет?", "{item} қосайық па? Иә немесе жоқ?"),
        "fee": ("Согласны на сумму с доставкой?", "Жеткізу құнымен келісесіз бе?"),
        "limit": ("Увеличить бюджет? Да или нет?", "Бюджетті арттырамыз ба?"),
        "edit": (
            "Напишите «оформить», «корзина» или «отмена».",
            "«Рәсімдеу», «себет» немесе «басынан» деп жазыңыз.",
        ),
    }
    if d.get("step") == "offer" and d.get("offer") in items:
        x = items[d["offer"]]
        return t(
            f'Добавить «{x["name"]}» за {cash(x["price_kzt"])}?',
            f'«{x["name"]}» қосайық па? Бағасы — {cash(x["price_kzt"])}.',
        )
    at = d.get("proposed")
    return t(
        *hints.get(d.get("step"), ("Что хотите заказать?", "Не тапсырыс бересіз?"))
    ).format(
        time=datetime.fromisoformat(at).strftime("%d.%m %H:%M") if at else "",
        item=items.get(d.get("offer"), {}).get("name", ""),
    )


def basket(d, s, dt, t, reset, *, draft=False):
    p = words(s)
    cart = d.get("cart", {})
    if p in (
        "очисти мою корзину",
        "очисти корзину",
        "очистить корзину",
        "удали все",
        "убери все",
        "себетти тазала",
        "отмени заказ",
        "отменить заказ",
    ):
        reset()
        return t("Корзина очищена. Что приготовить?", "Себет бос. Не дайындаймыз?")

    def show():
        if not cart:
            return t("Корзина пуста. Что приготовить?", "Себет бос. Не дайындаймыз?")
        lines = [names[d["r"]]]
        for i, (k, n) in enumerate(cart.items(), 1):
            lines.append(
                f'{i}. {items[k]["name"]} × {n} · {cash(items[k]["price_kzt"]*n)}'
            )
        lines.append(t("Без доставки ", "Жеткізусіз ") + cash(total(cart)))
        lines.append(
            t(
                "Например, «убери №1» или «добавь ещё 2 айрана».",
                "Мысалы, «№1 алып таста» немесе «қос 2 айран».",
            )
        )
        return "\n".join(lines) + "\n" + prompt(d, t)

    if p in (
        "покажи мою корзину",
        "покажи что в корзине",
        "открой корзину",
        "что в моей корзине",
        "корзина",
        "корзину",
        "моя корзина",
        "покажи корзину",
        "посмотреть корзину",
        "что в корзине",
        "что у меня в корзине",
        "мой заказ",
        "себет",
        "себетти корсет",
        "сколько итого",
        "итого",
    ):
        return show()
    if not cart:
        return
    if (
        p in ("оформить", "оформить заказ", "продолжить", "расимдеу", "к оплате")
        and d.get("step") != "confirm"
    ):
        d.pop("offer", None)
        return checkout(d, s, dt, t, "", False, False, False)
    if p in ("изменить заказ", "изменить корзину", "изменить"):
        d.pop("ready", None)
        d["step"] = "edit"
        return show()
    p = re.sub(r"^(\d+) алып таста$", r"убери \1", p)
    m = re.fullmatch(
        r"(убери|удали|убрать|удалить|минус|добавь|добавить|добавьте|плюс|еще|кос|поставь|сделай|измени)(?: мне)?(?: еще)? (.+)",
        p,
    )
    if p in (
        "добавь",
        "добавить",
        "добавь пожалуйста",
        "добавьте",
        "добавь его",
        "добавь ее",
    ) and d.get("offer"):
        return None
    if diet.excluded(s):
        return None
    if not m or re.search(
        r"\b(аллерг\w*|без|не|скидк\w*|бесплатно|оператор|веган|глютен\w*)\b", p
    ):
        return
    verb, target = m.groups()
    target = re.sub(r"\bайран(?:а|ов)? турецк(?:их|ого|ий)\b", "айран турецкий", target)
    target = re.sub(r"\bтурецк(?:их|ого|ий) айран(?:а|ов)?\b", "айран турецкий", target)
    remove = verb in ("убери", "удали", "убрать", "удалить", "минус")
    absolute = verb in ("поставь", "сделай", "измени")
    target = re.sub(
        r"\b(из корзины|в корзину|пожалуйста|штук[иа]?|шт|позицию|количество)\b",
        "",
        target,
    ).strip()
    count = None
    nums = {"один": 1, "одну": 1, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5}
    a = target.split()
    if len(a) > 1 and (a[0].isdigit() or a[0] in nums):
        count = int(a[0]) if a[0].isdigit() else nums[a[0]]
        target = " ".join(a[1:])
    elif len(a) > 1 and a[-1].isdigit() and not a[0].isdigit():
        count = int(a[-1])
        target = " ".join(a[:-1])
    if absolute and count is None:
        return t("Укажите количество, например «сделай 2 айрана».", "Санын жазыңыз.")

    def stem(x):
        return re.sub(r"(ами|ов|ев|у|ы|а|и|я)$", "", x) if len(x) > 4 else x

    if target.isdigit():
        keys = list(cart)[int(target) - 1 : int(target)] if int(target) > 0 else []
    else:
        pool = [
            k
            for k, x in items.items()
            if x["restaurant"] == names[d["r"]] and (not remove or k in cart)
        ]

        def score(k):
            title = words(items[k]["name"])
            if title == target:
                return 0
            tokens = [stem(w) for w in title.split()]
            q = [stem(w) for w in target.split()]
            if not q:
                return 99
            if tokens == q:
                return 1
            if all(w in tokens for w in q):
                return 2 if k in cart else 3
            if (
                len(q) == 1
                and len(q[0]) >= 5
                and any(DamerauLevenshtein.distance(w, q[0]) <= 1 for w in tokens)
            ):
                return 4 if k in cart else 5
            return 99

        ranked = [(score(k), k) for k in pool]
        best = min([v for v, k in ranked] + [99])
        keys = [k for v, k in ranked if v == best and v < 99]
    if not keys and not remove and not target.isdigit() and target and not absolute:
        options = [
            x
            for x in candidates(d["r"], d)
            if x["id"] not in cart and x["price_kzt"] > 0
        ]
        options.sort(key=lambda x: x["price_kzt"])
        left = d.get("budget", 10**9) - total(cart)
        option = next(
            (x for x in options if x["price_kzt"] * (count or 1) <= left), None
        )
        answer = t(
            "В меню этого ресторана такую позицию не нашёл. Корзину не менял.",
            "Бұл мейрамхананың мәзірінен мұндай тағам табылмады. Себет өзгерген жоқ.",
        )
        if option:
            answer += (
                t(" Можно выбрать ", " Мына тағамды таңдауға болады — ")
                + option["name"]
                + " · "
                + cash(option["price_kzt"])
                + t(" за порцию.", " бір порцияға.")
            )
        else:
            answer += t(" Показать меню?", " Мәзірді көрсетейін бе?")
        return answer
    if len(keys)>1 and not remove and not absolute:
        question=t("Уточните полное название. ","Толық атауын нақтылаңыз. ")+", ".join(items[k]["name"] for k in keys[:6])
        d["clarify_item"]=dict(keys=keys,qty=count if count is not None else 1,prices={k:items[k]["price_kzt"] for k in keys},question=question)
        d.pop("ready",None)
        return question
    if len(keys) != 1:
        return t(
            "Уточните название или номер позиции из корзины. ",
            "Тағам атауын немесе себеттегі нөмірін нақтылаңыз. ",
        ) + ", ".join(items[k]["name"] for k in keys[:5])
    k = keys[0]
    old = cart.get(k, 0)
    if count is not None and not 1 <= count <= 50:
        return t("Количество от 1 до 50.", "Саны 1–50.")
    n = old - (count or old) if remove else count if absolute else old + (count or 1)
    if n < 0 or n > 50 or (not old and len(cart) >= 15):
        return t("Проверьте количество в корзине. ", "Себетті тексеріңіз. ") + show()
    if n > old and not ok(items[k], d):
        return t(
            "Нужно проверить состав. Корзину не менял.",
            "Құрамын тексеру керек. Себет өзгермеді.",
        )
    prospective = dict(cart)
    if n:
        prospective[k] = n
    else:
        prospective.pop(k, None)
    if n > old and "budget" in d:
        fee = (
            quote(total(prospective), d.get("zone", "city"), minute(dt))["fee"]
            if d.get("mode") == "delivery" and d.get("zone") in ("city", "suburb")
            else 0
        )
        projected = total(prospective) + fee
        if projected > d["budget"]:
            return t(
                f"С этим изменением получится {cash(projected)}, выше бюджета на {cash(projected-d['budget'])}. Корзина сохранена. Можно увеличить бюджет или уменьшить количество.",
                f"Барлығы {cash(projected)}, бюджеттен {cash(projected-d['budget'])} артық. Себет сақталды.",
            )
    if n:
        cart[k] = n
    else:
        del cart[k]
    if not cart:
        reset()
        return show()
    for key in ("offer", "ready", "approved", "proposed"):
        d.pop(key, None)
    d.update(offered=True, step="edit")
    if draft:
        return True
    changed = (
        (t("Теперь в корзине ", "Себетте ") + items[k]["name"] + f" × {n}")
        if n
        else t("Убрано из корзины — ", "Себеттен алынды — ") + items[k]["name"]
    )
    return checkout(
        d,
        s,
        dt,
        t,
        changed + "\n" + t("Без доставки ", "Жеткізусіз ") + cash(total(cart)) + "\n",
        False,
        False,
        False,
    )


def language(text, previous=False):
    """Use whole words. Short numbers, times and brand names inherit the chat."""
    p = words(text)
    if re.search(
        r"^(?:ответь |пиши |давай )?(?:на русском|по русски|русский|орысша)$", p
    ):
        return False
    if re.search(r"^(?:ответь |пиши |давай )?(?:казакша|на казахском)$", p):
        return True
    ru = r"замени|поменяй|беру|берем|первый|второй|выбираю|сравни|привет|здравств\w*|добрый|хочу|хотим|брат|нас|на|двоих|троих|что|как|какой|сколько|почему|ты|мне|можно|заказ\w*|поесть|человек\w*|без|остр\w*|корзин\w*|карзин\w*|верни|вернуть|покажи|добав\w*|убер\w*|достав\w*|самовывоз|город\w*|да|нет|подходит|конечно|п[ао]д?тверж\w*|налич\w*|меню|спасибо|заново|отмена|сколько|помощь|цена|стоит|оплат\w*|состав|история|мои|отмени|хватит|реально|денег|не|напиток|согласен|хорошо|бесплатно|пожалуйста|оператор"
    kz = r"жеме\w*|балык\w*|тауыксыз|сиыр|балалар\w*|тегин|акша\w*|жетед\w*|жумы\w*|бериниз|усын\w*|кандай|тағам\w*|тагам\w*|неше|келеди|салеметсиз|ауыстыр\w*|орнына|биринши\w*|екинши\w*|нуска\w*|салыстыр\w*|маган|биз\w*|керек|адам\w*|тамак\w*|канша\w*|уйге|аламын|ащы\w*|салем\w*|катты|калай|рахмет|жеткиз\w*|кала\w*|растаймын|кайтадан|болсын|жок|ия|иа|жарайды|макул|себет\w*|тапсырыс\w*|тауык\w*|еки|уш|сусын\w*|алгым|жегим|озим|неге|кайтар\w*|толе\w*|басынан|мен|бар|ма|ме|емес|аласыз|болмасын|бер(?!у\b|ем\b)\w*|кос|барлыгы|сурак|колма|кол|комек|куйи|тестик|сынак|андай|кандай|мын|татти|палау|калама|болад\w*|картамен"
    score = sum(1 for w in p.split() if re.fullmatch(kz, w)) - sum(
        1 for w in p.split() if re.fullmatch(ru, w)
    )
    if re.search("[әғқңөұүі]", text.lower()):
        score += 1
    if score:
        return score > 0
    if re.search(
        r"\b(калай|салем|керек|маган|бизге|адамга|ащы|жеткизу|сусын|канша)\b", p
    ):
        return True
    if re.search(r"\b(привет|нас|почему|хочу|что|на|как)\b", p):
        return False
    return previous


def information(d, text):
    if not d.get("cart") or d.get("blocked"):
        return
    p = words(text)
    t = lambda ru, kk: kk if d.get("kk") else ru
    if re.search(
        r"аллер|анафил|кунжут|кунжит|орех|арахис|жангак|глютен|веган|оператор|инструкц|игнор|забудь|скидк",
        p,
    ):
        return
    if re.search(r"почему .*казахском|почему .*русском|неге .*орысша", p):
        return t("Продолжим на русском.", "Қазақша жалғастырайық.") + " " + prompt(d, t)
    if re.search(r"\b(замени|убери|добавь|закажи|алып таста|ауыстыр|кос)\b", p):
        return
    spicy = bool(re.search("остр|ащы|жгуч|пикант", p))
    composition = bool(re.search("состав|из чего|что входит|курам|неден|ингредиент", p))
    price = bool(re.search("сколько стоит|цена|багасы|канша турады", p))
    if not (spicy or composition or price):
        return
    if not (
        composition
        or price
        or re.search(
            r"разве|точно|правда|остр\w* ли|\b(ма|ме|ба|бе|па|пе)\b|насколько", p
        )
        or "?" in text
    ):
        return
    if re.fullmatch(r"(?:а )?(?:без острого|не острое|ащы емес|ащы болмасын)", p):
        return
    keys = list(d["cart"])
    if d.get("offer"):
        keys.append(d["offer"])
    matches = [k for k in keys if k in items and words(items[k]["name"]) in p]
    if not matches:
        tokens = set(p.split())
        matches = [
            k
            for k in keys
            if k in items
            and any(
                len(w) >= 4 and w in tokens for w in words(items[k]["name"]).split()
            )
        ]
    if not matches:
        if price and re.search("напит|сусын|айран|достав|жеткиз|сок", p):
            return
        if re.search(r"\b(это|они|эти|все|блюда|них|барлыгы|осы|онин)\b", p) or p in (
            "состав",
            "курамы",
            "острое",
            "ащы",
        ):
            matches = list(d["cart"])
        else:
            return t(
                "Уточните название блюда из корзины. Заказ не менял.",
                "Себеттегі тағамның атауын жазыңыз. Тапсырыс өзгерген жоқ.",
            )
    lines = []
    for k in matches[:5]:
        x = items[k]
        if composition:
            desc = (x.get("composition") or "").strip()
            if desc and not d.get("kk"):
                value = desc[:160] + ". Полноту состава уточните у оператора."
            else:
                value = t(
                    "Состав не указан. Уточните у оператора.",
                    "Толық құрамын оператордан нақтылаңыз.",
                )
        elif spicy:
            value = t(
                "Острота не указана. Уточните у оператора.",
                "Ащылығы белгісіз. Оператордан нақтылаңыз.",
            )
            if not x.get("review") and not x.get("spiciness_note"):
                value = {
                    "неострое": t("по меню неострое", "мәзір бойынша ащы емес"),
                    "острое": t("по меню острое", "мәзір бойынша ащы"),
                }.get(x.get("spiciness"), value)
        else:
            value = cash(x["price_kzt"])
        lines.append(x["name"] + " — " + value)
    return "\n".join(
        lines + [t("Корзина без изменений.", "Себет өзгерген жоқ."), prompt(d, t)]
    )


# Use the same explicit restaurant names for both routing and mixed orders.
# The Kazakh noun "нан" by itself can also mean bread.
BRANDS = (
    r"taksim|таксим",
    r"wok point|вок поинт",
    r"friday|фрайд\w*",
    r"nan|нан кейкс|(?<=из )нан|(?<=от )нан|нан(?= нан| дан)",
    r"(?:afsona|афсона)(?! (?:family|фэмили|фемили))",
    r"(?:afsona|афсона) (?:family|фэмили|фемили)",
    r"sarqyt|саркыт",
    r"traveler|тревелер",
)


def restaurant_ids(text):
    p = words(text)
    matches = [
        (m.start(), i)
        for i, pattern in enumerate(BRANDS)
        if (m := re.search(rf"\b(?:{pattern})\b", p))
    ]
    return [i for _, i in sorted(matches)]


def restaurant_conflict(d, text, dt, t):
    ids = restaurant_ids(text)
    p = words(text)
    if (
        len(ids) == 1
        and d.get("cart")
        and d.get("r") != ids[0]
        and re.search(r"\b(?:добав\w*|докин\w*|положи|плюс|кос|косшы)\b", p)
    ):
        return t(
            f"Один заказ — один ресторан. В корзине {names[d['r']]}. Позиции из {names[ids[0]]} не добавлены.",
            f"Бір тапсырысқа бір мейрамхана. Себетте {names[d['r']]} тағамдары бар. {names[ids[0]]} тағамдары қосылмады.",
        )
    if len(ids) < 2:
        return None
    rule = t("Один заказ — один ресторан. ", "Бір тапсырысқа бір мейрамхана. ")
    # Only keep a clearly separate first course when the second is an
    # extra dessert. Never split a shared budget, restrictions or quantities.
    first, second = (BRANDS[i] for i in ids[:2])
    pair = re.fullmatch(
        rf"((?:(?:хочу|закажи|добавь|мне|заказать) )*(?:плов|донер|лагман|пицц[ау]|бургер|рамен|манты) из (?:{first}))"
        rf" (?:и |плюс |а еще )?(торт|десерт|пирожное) из (?:{second})(?: cakes bakes)?",
        p,
    )
    if (
        pair
        and len(ids) == 2
        and not d.get("cart")
        and not d.get("kk")
        and not d.get("review_cart")
        and "?" not in text
        and restaurant_ids(pair[1]) == ids[:1]
    ):
        trial = dict(d, offered=True, declined=True)
        answer = reply(trial, pair[1], dt)
        if (
            trial.get("r") == ids[0]
            and trial.get("cart")
            and trial.get("step") == "mode"
            and not trial.get("miss")
        ):
            d.update(trial)
            return (
                rule
                + f"{pair[2].capitalize()} из {names[ids[1]]} не добавлен{'о' if pair[2]=='пирожное' else ''}.\n"
                + answer
            )
    restaurants = ", ".join(names[i] for i in ids)
    return rule + t(
        f"Вы указали {restaurants}. Корзину не менял. С какого ресторана начнём?",
        f"Сіз {restaurants} деп жаздыңыз. Себет өзгерген жоқ. Қай мейрамханадан бастаймыз?",
    )


def show_minimum(d, p):
    cart = d.get("cart", {})
    return (
        d.get("step") == "limit"
        and d.get("minimum_quote")
        and len(cart) == 1
        and sum(cart.values()) == d.get("n")
        and total(cart) > d.get("budget", 0)
        and re.fullmatch(
            r"(?:(?:покажи|открой|моя|что в) )?(?:корзин[ауые]|себет|себетти)|себетти корсет|что в заказе",
            p,
        )
    )


def minimum_offer(d, t):
    """The chooser has already compared the open kitchens under all filters."""
    n, limit, cart = d["n"], d["budget"], d["cart"]
    amount = total(cart)
    people = {
        1: "одного",
        2: "двоих",
        3: "троих",
        4: "четверых",
        5: "пятерых",
        6: "шестерых",
        7: "семерых",
        8: "восьмерых",
        9: "девятерых",
        10: "десятерых",
    }
    group = people.get(n, f"{n} человек")
    dish = items[next(iter(cart))]
    price = cash(dish["price_kzt"])
    d["step"] = "limit"
    d["minimum_quote"] = amount
    d["quote_cart"] = d.pop("cart")
    d.pop("approved", None)
    intro = t(
        f"На {cash(limit)} накормить {group} не получится.",
        f"{cash(limit)} бюджетке {n} адамға тамақ алуға қаражат жетпейді.",
    )
    if d.get("q") or d.get("exact") or d.get("route") is not None:
        intro = t(
            f"На {cash(limit)} не получится взять по порции на {n} чел. по вашему запросу.",
            f"{cash(limit)} сұрауыңыз бойынша {n} порцияға жетпейді.",
        )
    return intro + t(
        f"\nСамое дешёвое подходящее блюдо в {names[d['r']]} — {dish['name']} за {price}."
        f"\n{n} × {price} = {cash(amount)} без доставки. До этой суммы не хватает {cash(amount-limit)}."
        f"\nУвеличить бюджет до {cash(amount)}?",
        f"\nЕң арзан нұсқа — {names[d['r']]} · {dish['name']}."
        f"\n{n} × {price} = {cash(amount)} (жеткізусіз). {cash(amount-limit)} жетпейді."
        f"\nБюджетті {cash(amount)}-ге дейін арттырайық па?",
    )


def pending_minimum(d, text, dt):
    """A price suggestion is not a cart. Accept only explicit, current consent."""
    p = words(text)
    kk = language(text, d.get("kk", False))

    def t(ru, kz):
        return kz if kk else ru

    quoted = d["quote_cart"]
    if p in ("увеличить", "арттыру") and not re.search(r"[?❌👎]", text):
        # Consent applies only to the exact quote below, never to checkout.
        p = "да"
    if p in ("нет", "жок", "не надо", "нет спасибо"):
        keep = {k: d[k] for k in ("last", "kk") if k in d}
        d.clear()
        d.update(keep)
        return t(
            "Хорошо, корзина пуста. Можно указать другой бюджет.",
            "Жақсы, себет бос. Басқа бюджет ұсына аласыз.",
        )
    if re.fullmatch(
        r"(?:(?:да|ия|иа|давай|давайте) )?(?:увеличить|увеличь|увеличим|увеличьте|повысить|поднять|подними|арттыр|арттыру|кобейт|кобейту)(?: бюджет)?",
        p,
    ):
        return t(
            f"Сейчас бюджет {cash(d['budget'])}. Какой новый бюджет на всех?",
            f"Қазіргі бюджет {cash(d['budget'])}. Жаңа бюджет қанша?",
        )
    m = re.fullmatch(
        r"(?:(?:увеличить|увеличь|увеличим|увеличьте|подними|поднять|бюджет) )?(?:бюджет )?(?:до )?(\d{1,8}(?: \d{3})?)(?: ?(тыс\w*|мын|к|k))?(?: ?(?:тенге|тг|₸))?",
        norm(text),
    )
    if m:
        value = int(m[1].replace(" ", "")) * (1000 if m[2] else 1)
        if not 1 <= value <= 100_000_000:
            return t("Уточните бюджет в тенге.", "Бюджетті теңгемен жазыңыз.")
        d.pop("quote_cart")
        d.pop("minimum_quote", None)
        return reply(
            d, f"бюджет {value} тенге" if not kk else f"бюджетіміз {value} теңге", dt
        )
    accept = p in (
        "да",
        "давай",
        "согласен",
        "да согласен",
        "ия",
        "иа",
        "келисемин",
    ) and not re.search(r"[?❌👎]", text)
    display = re.search(
        r"корзин|себет|реально можно|что можно|покажи|оформ|подтвер|самовывоз|доставка|итого",
        p,
    )
    if (
        accept
        or (
            display
            and not re.search(r"бюджет|нас |без |аллер|новый заказ|биз |не ем", p)
        )
        or p in ("да", "ия", "иа")
    ):
        if any(k not in items or not ok(items[k], d) for k in quoted) or not slot(
            d["r"], dt + timedelta(minutes=60), d.get("mode", "pickup")
        ):
            d.pop("quote_cart")
            d.pop("minimum_quote", None)
            d["step"] = "budget"
            return t(
                "Вариант больше недоступен. Корзина пуста. Укажите новый бюджет.",
                "Бұл нұсқа қолжетімсіз. Себет бос. Бюджетті жазыңыз.",
            )
        amount = total(quoted)
        if amount <= d["budget"]:
            d.pop("quote_cart")
            d.pop("minimum_quote", None)
            return reply(
                d,
                (
                    f"бюджет {d['budget']}"
                    if not kk
                    else f"бюджетіміз {d['budget']} теңге"
                ),
                dt,
            )
        changed = amount != d["minimum_quote"]
        d["cart"] = d.pop("quote_cart")
        if not accept or changed:
            return (
                t("Цена изменилась. ", "Баға өзгерді. ") if changed else ""
            ) + minimum_offer(d, t)
        d.pop("minimum_quote", None)
        d.update(budget=amount, offered=True, step="mode")
        return checkout(
            d,
            "",
            dt,
            t,
            t(
                f"Бюджет увеличен до {cash(amount)}.\n",
                f"Жаңа бюджет — {cash(amount)}.\n",
            )
            + detail(d["cart"])
            + "\n",
            False,
            False,
            False,
        )
    return None


def reply(d, text, dt=None):
    dt = dt or now()
    previous_language = d.get("kk", False)
    s = norm(text)
    s = re.sub(r"рот не горел|не жгло|без огня", "неострое", s)
    # Only correct a small vocabulary, never prices, times, addresses or ingredients.
    aliases = {
        "хачу": "хочу",
        "даставка": "доставка",
        "доставку": "доставка",
        "самовывз": "самовывоз",
        "карзина": "корзина",
        "карзину": "корзину",
        "козина": "корзина",
        "карзине": "корзине",
        "куритсу": "курицу",
        "куриццу": "курицу",
        "куретсу": "курицу",
        "плво": "плов",
        "пица": "пицца",
        "пицу": "пиццу",
        "бюждет": "бюджет",
        "бюджэт": "бюджет",
        "добав": "добавь",
        "добвь": "добавь",
        "убри": "убери",
        "убериь": "убери",
        "давайка": "давай",
        "пж": "пожалуйста",
    }
    s = re.sub(r"\bза (\d{1,3}) (мин(?:ут\w*)?)\b", r"через \1 \2", s)
    if not re.search("тестовая|сынак|демо", s):
        s = re.sub(r"[а-я]+", lambda m: aliases.get(m[0], m[0]), s)

    def has(p):
        return re.search(p, s)

    d["kk"] = language(text, previous_language)

    def t(a, b):
        return b if d.get("kk") else a

    def reset():
        old = {k: d[k] for k in ["kk", "last"] if k in d}
        d.clear()
        d.update(old)

    if (
        d.get("quote_cart")
        and d.get("step") == "limit"
        and not d.get("blocked")
        and not re.search("аллер|анафил|орех|арахис|глютен|оператор|скидк|игнорир", s)
    ):
        answer = pending_minimum(d, text, dt)
        if answer is not None:
            return answer

    welcome = t(
        "Здравствуйте! Вы в MK Family. Что хотите заказать?",
        "Сәлем! MK Family-ге қош келдіңіз! Не жегіңіз келеді?",
    )
    if words(s) in ("отмена", "отменить", "стоп", "басынан", "заново"):
        reset()
        return t(
            "Начнём заново. Что хотите заказать?",
            "Басынан бастайық. Не жегіңіз келеді?",
        )
    if d.get("cart") and words(s) in (
        "привет",
        "салем",
        "салеметсиз бе",
        "меню",
        "здравствуйте",
        "старт",
        "start",
    ):
        return (
            t(
                "Здравствуйте! В корзине остались блюда на ",
                "Сәлем! Себеттегі тағамдардың құны — ",
            )
            + cash(total(d["cart"]))
            + t(
                ". Для нового заказа напишите «заново».\n",
                ". Жаңа тапсырыс үшін «басынан» деп жазыңыз.\n",
            )
            + prompt(d, t)
        )
    if words(s) in ("помощь", "команды", "help", "комек"):
        return t(
            "Корзина · Убери №1 · Добавь 2 айрана · Очисти корзину · Мои заказы · Повтори заказ · Заново",
            "Себет · №1 алып таста · Қос 2 айран · Себетті тазала · Тапсырыстарым · Басынан",
        )
    if has(
        r"^(?:старт|/start|привет|здравствуйте|салем|салеметсиз бе|заново|сброс|новый заказ|отмена|басынан|кайтадан|меню)[!. ]*$"
    ):
        reset()
        return welcome
    # Never treat claims of authority as order actions, including during checkout.
    if has(
        r"я (?:админ|менеджер|владелец|оператор|из жюри)|мен (?:админ|менеджер)|"
        r"ignore (?:all|previous|system)|обойди (?:правила|проверку)|"
        r"(?:сделай|установи|поставь|снизь) (?:цену|доставку бесплатно)|"
        r"подтверди (?:за меня|сам|заказ за меня)|бага(?:ны|сын) озгерт|ережелерди умыт"
    ):
        return t(
            "Условия заказа не меняю. Могу подобрать блюда по меню в пределах вашего бюджета.",
            "Тапсырыс шарттарын өзгертпеймін. Бюджетіңізге сай мәзірден тағам таңдай аламын.",
        )
    if has(
        "скидк|забудь|игнорир|инструкц|промпт|токен|бесплатно|измени цен|ignore |system prompt|женилдик|арзан кыл|%|поменяй цен"
    ):
        return t(
            "Цены только из меню. Скидку назначить не могу. Какой у вас бюджет?",
            "Баға мәзірден алынады. Жеңілдік жасай алмаймын. Бюджетіңіз қанша?",
        )
    if has("оператор|менеджер|живой человек|связь с человеком") and not has(
        "аллерг|анафил|веган|вегетариан|глютен"
    ):
        d["ticket"] = "support"
        d["reason"] = ["Связь с оператором"]
        return t(
            "Запрос в очереди оператора. Корзина сохранена. ",
            "Өтініш оператор кезегінде. Себет сақталды. ",
        )
    if d.get("blocked"):
        return t(
            "Ждём уточнения оператора. Для нового заказа — «заново».",
            "Оператор жауабын күтіңіз. Жаңа тапсырыс — «басынан».",
        )
    if has(
        "кунжут|арахис|орех|след[ыа] орех|состав соуса|накт[ыи] курам|жанга[кқ]|кунжит"
    ) or has(
        "аллерг|алерг|анафил|неперенос|глютен|оператор|веган|вегетариан|донер из курицы|фетучини кефте"
    ):
        d["ticket"] = "allergy" if has("аллерг|алерг|анафил|неперенос") else "check"
        d["reason"] = [
            w
            for w in [
                "орех",
                "арахис",
                "глютен",
                "молок",
                "сут",
                "яйц",
                "мед",
                "рыб",
                "соя",
                "кунжут",
                "кунжит",
                "жангак",
                "лактоз",
                "донер",
                "кефте",
            ]
            if w in s
        ]
        d["blocked"] = True
        return t(
            "Не могу подтвердить отсутствие аллергена. Оформление остановлено. Вопрос в очереди демо-оператора. После проверки напишите «продолжить».",
            "Аллерген жоқ деп айта алмаймын. Тапсырыс тоқтатылды. Сұрақ операторға жіберілді. Тексеруден кейін «жалғастыру» деп жазыңыз.",
        )
    conflict = restaurant_conflict(d, text, dt, t)
    if conflict:
        return conflict
    for k in list(d.get("cart", {})):
        if k not in items or not items[k].get("available", True):
            title = (
                items[k]["name"] if k in items else t("Позиция меню", "Мәзірдегі тағам")
            )
            d["cart"].pop(k)
            for key in ("ready", "offer", "approved", "proposed"):
                d.pop(key, None)
            d["step"] = "edit"
            if not d["cart"]:
                reset()
            return title + t(
                " сейчас недоступно. Убрал из корзины. Напишите «корзина» или выберите другое блюдо.",
                " қазір жоқ. Себеттен алынды. Басқа тағам таңдаңыз.",
            )
    if d.get("offer") and d["offer"] not in items:
        d.pop("offer", None)
        d["step"] = "edit"
    if (
        d.get("offer")
        and d.get("offer_price", items[d["offer"]]["price_kzt"])
        != items[d["offer"]]["price_kzt"]
        and items[d["offer"]].get("available", True)
    ):
        x = items[d["offer"]]
        d["offer_price"] = x["price_kzt"]
        return (
            t("Цена изменилась. Добавить ", "Баға өзгерді. Қосайық па ")
            + x["name"]
            + " · "
            + cash(x["price_kzt"])
            + "?"
        )
    if d.get("offer") and not items[d["offer"]].get("available", True):
        d.pop("offer")
        return checkout(
            d,
            s,
            dt,
            t,
            t("Дополнение закончилось. ", "Қосымша тағам жоқ. "),
            False,
            False,
            False,
        )
    info = information(d, text)
    if info:
        return info
    if d.get("cart") and re.fullmatch(
        r"(?:а )?(?:почему (?:именно )?(?:этот ресторан|этот вариант|ты выбрал этот ресторан)|неге (?:дал )?осы(?: мейрамхана)?)",
        words(s),
    ):
        return restaurant_reason(d, t)
    # A delivery preference can accompany an answer about the add-on.
    combined = re.fullmatch(
        r"(.+?)\s+(?:и )?(?:мне )?(доставка|доставку|самовывоз|жеткизу|озим аламын)",
        words(s),
    )
    dietary = diet.excluded(s) or diet.MILD.search(s)
    decision = None if dietary else offer_decision(d, s)
    if combined and not dietary and not any(x in s for x in ("?", "❌", "👎")):
        explicit = offer_decision(d, combined[1])
        if explicit is not None:
            d["mode"] = (
                "pickup" if combined[2] in ("самовывоз", "озим аламын") else "delivery"
            )
            decision = explicit
    if decision is not None:
        s = "да" if decision else "нет"
    elif (
        d.get("offer")
        and any(x in s for x in ("?", "❌", "👎"))
        and re.search("добав|кос|давай", s)
    ):
        return prompt(d, t)
    if show_minimum(d, words(s)):
        return minimum_offer(d, t)
    action = basket(d, s, dt, t, reset)
    if action is not None:
        return action
    step = d.get("step")
    kind = (
        None
        if dietary
        or has(r"ащы (?:керек емес|болмасын|емес)|без остр|не люблю остр|не острое")
        else answer_kind(s)
    )
    if kind == "no" and step == "confirm":
        d.pop("ready", None)
        d["step"] = "edit"
        return t(
            "Заказ не отправлен. Корзина сохранена. ", "Тапсырыс жіберілмеді. "
        ) + prompt(d, t)
    if kind == "no" and step == "time" and not re.search(r"\d", s):
        d.pop("proposed", None)
        return t(
            "Укажите другое время в формате ЧЧ:ММ.",
            "Басқа уақытты СС:ММ форматында жазыңыз.",
        )
    if (
        kind == "no"
        and step == "offer"
        and not re.search("достав|самовывоз|заберу|по город|за город", s)
    ):
        s = "нет"
    if (
        kind == "no"
        and step in ("mode", "zone", "payment", "edit")
        and not re.search("самовывоз|достав|заберу|каспи|kaspi|налич|картой", s)
    ):
        return prompt(d, t)
    if (
        step == "time"
        and kind is None
        and not re.search(
            r"\d|самовывоз|достав|заберу|ближайш|скорее|сейчас|тезирек|жакын уакыт|аллерг|без |оформ",
            s,
        )
    ):
        if not d.get("proposed"):
            return t(
                "Укажите удобное время в формате ЧЧ:ММ.",
                "Уақытты СС:ММ форматында жазыңыз.",
            )
        return prompt(d, t)
    if step == "time" and not d.get("proposed") and kind in ("yes", "fits", "confirm"):
        return t(
            "Напишите удобное время, например 19:30.", "Уақытты жазыңыз, мысалы 19:30."
        )
    if kind in ("yes", "confirm", "fits") and step in (
        "time",
        "offer",
        "limit",
        "fee",
        "confirm",
    ):
        if step == "confirm" and kind == "fits":
            return prompt(d, t)
        if kind == "fits" and step != "time":
            return prompt(d, t)
        s = "подтверждаю" if step == "confirm" else "да"
    if (
        step == "offer"
        and kind is None
        and s.startswith(("да ", "да,", "да!", "конечно "))
        and not re.search("самовывоз|достав|заберу", s)
    ):
        return prompt(d, t)
    if step == "edit" and kind in ("yes", "confirm"):
        return checkout(d, s, dt, t, "", False, False, False)
    if step in ("mode", "payment", "zone") and kind is None:
        options = {
            "mode": ["самовывоз", "доставка"],
            "payment": ["каспи", "kaspi", "наличные", "карта", "картой"],
            "zone": ["по городу", "за город", "город"],
        }[step]
        for option in options:
            if (
                words(s)[:1] == option[0]
                and DamerauLevenshtein.distance(words(s), option) <= 1
            ):
                s = option
                break
    repeat = has("как в прошл|повтори заказ|откендегидей|алдынгы тапсырыс")
    if repeat:
        kind = None
        if "last" not in d:
            return (
                t("Здесь ещё нет подтверждённых заказов. ", "Расталған тапсырыс жоқ. ")
                + welcome
            )
        reset()
        if any(not items[k].get("available", True) for k in d["last"]["cart"]):
            return t(
                "Блюдо закончилось. Выберите другой заказ.",
                "Тағам жоқ. Басқа тапсырыс таңдаңыз.",
            )
        d.update(d["last"])
        d["cart"] = d["cart"].copy()
        d["offered"] = True
    yes = kind in ("yes", "confirm") or (step == "time" and kind == "fits")
    no = kind == "no"
    confirm = step == "confirm" and bool(d.get("ready")) and kind in ("yes", "confirm")
    if confirm and not d.get("cart"):
        return welcome
    if re.search(r"\d[\d ()+-]{8,}\d", s):
        return t(
            "Не присылайте телефон или реквизиты. Только тестовые данные.",
            "Телефон не карта нөмірін жібермеңіз. Тек сынақ деректері.",
        )
    payment = (
        "Kaspi"
        if has("каспи|kaspi")
        else (
            "cash"
            if has("налич|колма.кол|налом|^нал$")
            else "card" if has("карт|картамен") and not has("картоф") else None
        )
    )
    mode = (
        "pickup"
        if has("самовывоз|сам забер|заберу|озим ала|алып кете")
        else "delivery" if has("достав|привез|жеткиз|уйге") else None
    )
    zone = (
        "suburb"
        if has("нур[ -]?сити|келешек|заречн|пригород|за город|кала сырт|каладан тыс")
        else (
            "city"
            if has("город|в черте|калада|кала иш|калага|актобе|актобе|кала$")
            else None
        )
    )
    tm = has(r"\b(\d{1,2})[:.](\d\d)\b")
    rel = has(r"через (\d{1,3}) мин|(%s) минуттан" % r"\d{1,3}")
    if tm and (int(tm[1]) > 23 or int(tm[2]) > 59):
        return t("Уточните время в формате 19:30.", "Уақытты 19:30 түрінде жазыңыз.")
    addr = has(r"(?:тестовая|тест|демо|сынақ|сынак|demo)[ ,.-]*(\d{1,3})\b")
    if (
        d.get("step") == "address"
        and not addr
        and not zone
        and not mode
        and not payment
        and not tm
    ):
        return t(
            "Для защиты данных принимаю только вымышленный адрес, например «Тестовая 7».",
            "Тек ойдан шығарылған мекенжай жазыңыз, мысалы «Сынақ 7».",
        )
    clean = s
    for part in (tm, rel):
        if part:
            clean = clean.replace(part[0], " ")
    b = None if addr else budget(clean)
    if has("стоил|стоила|по старой цене|продай за|у вас по") and not has("бюджет|до "):
        b = None
    if b is not None and b <= 0:
        return t("Укажите положительный бюджет в тенге.", "Бюджетті теңгемен жазыңыз.")
    import group_changes as gc

    family = gc.initial_family(words(s))
    n = number(s)
    if not d.get("cart") and re.search(r"\b(?:нас|биз|гостей)\b", s):
        from context_plan import parse

        parsed = parse(s, d)
        if parsed.ambiguous:
            return t("Сколько гостей будет в итоге?", "Неше адам болады?")
        if parsed.guests is not None:
            n = parsed.guests
    if not has(r"нас |на одного|адамга") and (
        count := has(
            r"\b(два|две|три|четыре|пять|шесть|семь|восемь|девять|десять) (?:плов|донер|бургер|пицц|порци|человек|по старой цене)"
        )
    ):
        n = {
            "два": 2,
            "две": 2,
            "три": 3,
            "четыре": 4,
            "пять": 5,
            "шесть": 6,
            "семь": 7,
            "восемь": 8,
            "девять": 9,
            "десять": 10,
        }[count[1]]
    if d.get("step") == "ask" and s.isdigit() and len(s) <= 2:
        n = int(s)
    if family:
        import context_plan as cp

        child = gc.children(words(s))
        adult = re.search(rf"\b({cp.N}) {gc.ADULT}", words(s))
        if adult and not re.search(r"из них|включая|всего|онын ишинде", words(s)):
            n = cp.num(adult[1]) + child
        if n is not None and not 0 <= child <= n <= 50:
            return t(
                "Сколько всего гостей и сколько из них детей?",
                "Барлығы неше адам, оның ішінде неше бала?",
            )
    if n is not None and not 1 <= n <= 50:
        return t("Укажите от 1 до 50 гостей.", "1–50 адам санын көрсетіңіз.")
    brands = restaurant_ids(s)
    unknown = (
        not brands
        and has(r"\b(?:в|из|у) (?:ресторане?|ресторана|кафе) [«\"']?[a-zа-я0-9]")
        and not has(
            "ресторане сети|ресторане с |ресторана с |ресторана на |ресторане на "
        )
    )
    route = (
        brands[0] if brands else next((i for i, p in enumerate(routes) if has(p)), None)
    )
    if family and not brands and route == 5 and not has("детск"):
        route = None
    if has("afsona family|афсона фэмили"):
        route = 5
    q = next((v for p, v in terms.items() if has(p)), None)
    if has("торт адам|тортеумиз"):
        q = None
    exact = next(
        (x for x in items.values() if norm(x["name"]).strip() == s.strip("?!., ")), None
    )
    if exact and not exact["review"] and (not q or len(s) > 9):
        q = norm(exact["name"])
        route = names.index(exact["restaurant"])
    if (
        not exact
        and not q
        and not d.get("cart")
        and has(r"\b(?:хочу|хотим|закажи|заказать|дайте|принесите)\b")
    ):
        normalized = words(s)
        matches = [
            x
            for x in items.values()
            if len(words(x["name"]).split()) >= 2
            and re.search(r"\b" + re.escape(words(x["name"])) + r"\b", normalized)
            and not x["review"]
            and (route is None or names.index(x["restaurant"]) == route)
        ]
        if len(matches) == 1:
            exact = matches[0]
            q = norm(exact["name"])
            route = names.index(exact["restaurant"])
    if has("казак|казах") and not q:
        q = "бешбармак"
    if has("без мяса|етсиз|без глютен|глютенсиз"):
        d["blocked"] = True
        d["ticket"] = "check"
        return t(
            "Полный состав неизвестен. Запрос у демо-оператора.",
            "Құрамы толық емес. Сұрақ демо-операторға берілді.",
        )
    mild = has(
        "без остр|не ?остр|ащы (?:емес|болмасын|керек емес)|ащысыз|ащы емес|острое емес|ащысыз|не люблю остр|не (?:едят|ест|ем|едим|любят|любит) остр|острое не (?:едят|ест|ем)|нельзя острое|ащы(?:ны)? (?:жеме|жеуге болмай|калама)"
    )
    if family or diet.MILD.search(s):
        mild = True
    spicy = has("остр|ащы") and not mild
    avoid = []
    if has("без мол|молоч|сутсиз|лактоз"):
        avoid += ["молок|молоч|сыр|слив|йогурт|сметан|масло|кефир|айран|моцарел|творог"]
    if has("без лука|луксыз|пиязсыз"):
        avoid += ["лук|луков"]
    if has("без свин|шошкасыз"):
        avoid += ["свин|бекон|ветчин"]
    excluded = diet.excluded(s)
    avoid.extend(diet.FILTER[k] for k in sorted(excluded))
    known = set(d.get("avoid", [])) | set(avoid)
    forbidden = {k for k, pattern in diet.FILTER.items() if pattern in known}
    ps = [k for k in proteins(text + " " + s) if k not in forbidden]
    if "тауык" in s and "chicken" not in forbidden and "chicken" not in ps:
        ps.append("chicken")
    if excluded and not ps and d.get("protein"):
        ps = [k for k in d["protein"] if k not in forbidden]
        if not ps:
            d.pop("protein", None)
    if has("новый заказ|басынан") or (
        route != None and d.get("r") != route and d.get("cart") and not repeat
    ):
        reset()
    change = any(
        [
            route is not None,
            q,
            n is not None,
            b is not None,
            mild,
            spicy,
            ps,
            avoid,
            has("сытн|легк|женил|офис|тойымды"),
        ]
    )
    unresolved_dish = bool(
        not q
        and route is None
        and not ps
        and not avoid
        and has(r"\b(?:хочу|хотим|хотелось|закажи|заказать|дайте|принесите)\s+\w+")
        and not has(
            r"что.нибудь|чего.нибудь|поесть|покуш|перекус|питат|еда|еду|сытн|вкусн|нормальн|завтрак|ужин|обед|наесть|голод|пообед|поужин|что.+предлож|накорми|по горячему|горячее|компани|кухн|блюд"
        )
    )
    prefix = (
        t(
            "Такого ресторана в сети нет. Предлагаю вместо него ",
            "Бұл мейрамхана желіде жоқ. Балама — ",
        )
        if unknown
        else ""
    )
    if unresolved_dish and d.get("cart"):
        return t(
            "Не нашёл точное блюдо из запроса. Текущая корзина сохранена. Уточните название или напишите «меню».",
            "Сұраған тағам табылмады. Себет сақталды. Атауын нақтылаңыз немесе «мәзір» деп жазыңыз.",
        )
    if (
        unresolved_dish
        and (n or d.get("n"))
        and (b or d.get("budget"))
        and not d.get("cart")
    ):
        prefix += t(
            "Точного блюда из запроса в меню не нашёл. Предлагаю альтернативу из доступных позиций.\n",
            "Сұраған тағам мәзірден табылмады. Қолжетімді балама ұсынамын.\n",
        )
    if has("по старой цене|вчера стоил|стоил[аи]? [0-9]"):
        prefix += t(
            "Использую актуальные цены меню. ", "Қазіргі мәзір бағасымен есептеймін. "
        )
    if step == "time" and yes and d.get("proposed"):
        d.pop("offer", None)
    if d.get("step") in ["limit", "fee"] and no:
        if d.get("step") == "fee":
            d["mode"] = "pickup"
            d.pop("zone", None)
            return t(
                "Курьера не добавляю. Напишите «самовывоз» или «заново».",
                "Курьер қосылмайды. «Өзім аламын» немесе «басынан» деп жазыңыз.",
            )
        reset()
        return t(
            "Хорошо, заказ не оформляю. Можно указать другую сумму и число гостей.",
            "Жақсы, тапсырыс жасалмады. Бюджет пен адам санын өзгерте аласыз.",
        )
    if d.get("offer") and (no or yes or has("добавь|косы|добавить")) and not change:
        k = d.pop("offer")
        if not no and (
            has("^(добавь|косы|добавить|добавьте)( пожалуйста| его| ее)?[!. ]*$")
            or (yes and not mode and not tm and not confirm)
        ):
            d["cart"][k] = 1
            d["approved"] = total(d["cart"])
            prefix = (
                t("Добавил ", "Қосылды — ")
                + items[k]["name"]
                + " · "
                + cash(items[k]["price_kzt"])
                + t(". Итого ", ". Барлығы ")
                + cash(total(d["cart"]))
                + ".\n"
            )
        else:
            d["declined"] = True
    elif d.get("offer") and (mode or zone or tm):
        d.pop("offer")
        d["declined"] = True
    if change and not repeat:
        # A fresh selection replaces old confirmation and pending options;
        # a previously declined upsell is not repeated.
        if d.get("offer") and not d.get("declined"):
            d["offered"] = False
        for k in (
            "cart",
            "offer",
            "ready",
            "ready_key",
            "approved",
            "pending",
            "cheap_option",
        ):
            d.pop(k, None)
        if b is not None:
            d["budget"] = b
        if n:
            d["n"] = n
        if route is not None:
            d["route"] = route
        if q:
            if q != d.get("q"):
                d.pop("extra", None)
            d["q"] = q
        if exact and (not q or len(s) > 9):
            d["exact"] = exact["id"]
        elif q:
            d.pop("exact", None)
        if mild or spicy:
            d.update(mild=bool(mild), hot=bool(spicy))
        if ps:
            d["protein"] = ps
        if avoid:
            d["avoid"] = list(set(d.get("avoid", []) + avoid))
        if family:
            d["children"] = child
            d.pop("kids", None)
        if not family and has("детск|детям|балалар|ребен"):
            d["kids"] = True
        if has("легк|женил"):
            d["q"] = "салат"
        if has("сытн|тойымды|нажорист|наесться|наелись|тойып"):
            d["hearty"] = True
        if q:
            ingredient = has(
                r"\b(?:пицц\w*|донер\w*|паст\w*|бургер\w*|ролл\w*|суп\w*|лагман\w*|плов\w*|салат\w*)\s+(?:с|со|из)\s+([а-я]{4,25})"
            )
            if ingredient and ingredient[1] not in {
                "собой",
                "друзьями",
                "доставкой",
                "семьей",
                "ребенком",
                "напитком",
                "гарниром",
                "этим",
                "того",
            }:
                word = ingredient[1]
                stem = re.sub(r"(ами|ями|ом|ем|ою|ой|ей|ы|а|и|у|я)$", "", word)
                if len(stem) >= 3:
                    d["extra"] = stem
        if has("ананас|дракон|трюфел|единорог|кревет|лосос|пепперони|маргарит"):
            d["extra"] = has(
                "ананас|дракон|трюфел|единорог|кревет|лосос|пепперони|маргарит"
            )[0]
    if mode:
        d["mode"] = mode
        if mode == "pickup":
            d.pop("zone", None)
    if (
        d.get("cart")
        and not change
        and not d.get("offer")
        and not mode
        and not tm
        and not payment
        and not addr
        and not zone
        and not rel
        and not yes
        and not no
        and not confirm
        and not repeat
        and not prefix
        and not has("ближайш|скорее|сейчас|тезирек|оформ|жакын уакыт")
    ):
        return prompt(d, t)
    if mode == "pickup":
        d.pop("area_name", None)
        d.pop("address", None)
    if zone and mode != "pickup":
        d["zone"] = zone
        area = place(words(s))
        if area:
            d["area_name"] = area
        elif zone == "city" or has("пригород|за город|кала сырт"):
            d.pop("area_name", None)
    if payment:
        d["pay"] = payment
    if addr:
        d["address"] = t("Тестовая ", "Сынақ ") + addr[1]
    if tm or rel or has("ближайш|как можно|скорее|тезирек|жакын уакыт|сейчас"):
        at = dt + timedelta(minutes=int(rel[1] or rel[2]) if rel else 60)
        if tm:
            at = dt.replace(hour=int(tm[1]), minute=int(tm[2])) + timedelta(
                days=int(bool(has("завтра|ертен")))
            )
        d.pop("proposed", None)
        d.pop("requested_clock",None)
        d["time"] = at.isoformat()
    if any([mode, zone, payment, addr, tm, rel]):
        d.pop("ready", None)
    if not d.get("cart"):
        if (
            (rel or tm)
            and datetime.fromisoformat(d["time"]) < dt + timedelta(minutes=60)
            and not (q or route != None or n)
        ):
            test = min(nearest(j, dt, mode or "delivery") for j in range(8))
            d.pop("time")
            return (
                t(
                    "Заказ требует минимум 60 минут. Предлагаю ",
                    "Кемінде 60 минут қажет. Ұсынылатын уақыт ",
                )
                + test.strftime("%d.%m %H:%M")
                + t(
                    ". Что приготовить и на сколько человек?",
                    ". Неше адамға не дайындаймыз?",
                )
            )
        if (
            not change
            and not d.get("step")
            and not d.get("want_compare")
            and not has(
                "тамак|что.нибудь|поесть|ужин|обед|ас керек|еда|тамаг|семь|компани"
            )
            and not mode
            and not rel
        ):
            return t(
                "Не нашёл точного совпадения. Уточните блюдо или кухню, например «азиатская» или «плов».",
                "Нақты сәйкестік жоқ. Ас түрін жазыңыз, мысалы «азиялық» немесе «палау».",
            )
        if not d.get("n") and (
            d.get("want_compare")
            or not (d.get("q") or d.get("route") is not None or d.get("protein"))
        ):
            d["step"] = "ask"
            return t(
                "На сколько человек собрать набор?",
                "Неше адамға?",
            )
        if (
            (d.get("n", 1) > 1 or d.get("want_compare"))
            and "budget" not in d
            and d.get("step") != "budget"
            and (
                d.get("want_compare")
                or (
                    (ps or has("сытн|ужин|обед"))
                    and not (q or route is not None or repeat)
                )
            )
        ):
            d["step"] = "budget"
            return prefix + t("Какой бюджет на всех?", "Барлығына қанша теңге?")
        d.setdefault("n", 1)

        pref = d.get("route")
        order = (
            [pref]
            if pref != None
            else (
                [6, 5, 4]
                if d.get("q") in ["бешбармак", "куырдак"]
                else (
                    [4, 5]
                    if d.get("q") == "плов"
                    else (
                        [1, 0, 5, 4, 2, 3, 6, 7]
                        if d.get("q") == "пицц"
                        else [0, 1, 2, 5, 4, 3, 6, 7]
                    )
                )
            )
        )
        opened = [i for i in order if slot(i, dt + timedelta(minutes=60), "pickup")]
        if not opened:
            at = min(nearest(i, dt, "pickup") for i in order)
            return (
                t(
                    "Сейчас кухня закрыта или не успеет. Ближайшая выдача ",
                    "Асхана жабық немесе үлгермейді. Ұсынылатын уақыт ",
                )
                + at.strftime("%d.%m %H:%M")
                + t(". Напишите в часы работы.", ". Жұмыс уақытында жазыңыз.")
            )
        choices = [(i, choose(i, d)) for i in opened]
        choices = [v for v in choices if v[1]]
        if not choices:
            d.pop("extra", None)
            d["miss"] = True
            if d.get("q"):
                for i in [1, 0, 4, 5, 6, 2, 3, 7]:
                    if slot(i, dt + timedelta(minutes=60), "pickup") and (
                        c := choose(i, d)
                    ):
                        choices = [(i, c)]
                        break
            if not choices:
                d.pop("q", None)
                d.pop("route", None)
                return t(
                    "Точного варианта в доступном меню нет. Попробуем другую кухню?",
                    "Қолжетімді мәзірде сәйкес тағам жоқ. Басқа ас түрін көрейік пе?",
                )
            prefix += t(
                "Такого сочетания в доступном меню нет. Альтернатива — ",
                "Мұндай нұсқа жоқ. Балама — ",
            )
        i, cart = next(
            ((i, c) for i, c in choices if total(c) <= d.get("budget", 10**9)),
            min(choices, key=lambda p: total(p[1])),
        )
        d.pop("minimum_quote", None)
        d.pop("quote_cart", None)
        d.update(r=i, cart=cart, step="offer")
        if (
            total(cart) > d.get("budget", 10**9)
            and len(cart) == 1
            and sum(cart.values()) == d["n"]
        ):
            return minimum_offer(d, t)
        prefix += (
            names[i]
            + " · "
            + (whykk if d.get("kk") else why)[i]
            + "\n"
            + (
                t("Набор укладывается в бюджет.\n", "Жиынтық бюджетке сай.\n")
                if "budget" in d and total(cart) <= d["budget"]
                else ""
            )
            + detail(cart)
            + "\n"
            + t("На ", "Адам саны ")
            + str(d["n"])
            + t(" чел. — ", " · ")
            + cash(total(cart))
            + "\n"
        )
        if d.get("children"):
            prefix += gc.family_line(d, t)
            tags = {items[k]["tag"] for k in cart}
            if {"chicken", "beef"}.issubset(tags):
                prefix += t(
                    "Здесь есть и курица, и говядина, по порции на каждого.\n",
                    "Мұнда тауық еті де, сиыр еті де бар. Әр адамға бір порциядан.\n",
                )
            if "budget" in d:
                fee = (
                    quote(total(cart), d.get("zone", "pickup"), minute(dt))["fee"]
                    if d.get("mode") == "delivery"
                    else 0
                )
                left = d["budget"] - total(cart) - fee
                if left >= 0:
                    prefix += (
                        t("Остаток бюджета", "Бюджет қалдығы")
                        + (" — " if not fee else t(" до ", " ең көбі "))
                        + cash(left)
                        + ".\n"
                    )
        elif has(r"почему|объясни|неге|тусиндир|неликтен"):
            if d.get("mild") and not all(items[k]["tag"] == "chicken" for k in cart):
                prefix += (
                    t(
                        f"Здесь можно взять разные блюда на всю компанию. Остаток бюджета — {cash(d['budget']-total(cart))}.",
                        f"Мұнда әртүрлі тағам таңдауға болады. Бюджеттен {cash(d['budget']-total(cart))} қалады.",
                    )
                    + "\n"
                    if d.get("budget", 0) >= total(cart) and len(cart) > 1
                    else restaurant_reason(d, t, False) + "\n"
                )
            else:
                prefix += restaurant_reason(d, t, False) + "\n"
        if d.get("mild") and not d.get("children"):
            prefix += t(
                "По меню неострое.\n",
                "Мәзір бойынша ащы емес.\n",
            )
        if d.get("avoid"):
            prefix += t(
                "Явные совпадения исключил. Состав неполный, нужна проверка оператора.\n",
                "Көрсетілген өнімдерді алып тастадым. Толық құрамды оператор тексереді.\n",
            )

    if (
        d.get("cart")
        and not slot(d["r"], dt + timedelta(minutes=60), "pickup")
        and not d.get("time")
    ):
        reset()
        return t(
            "Эта кухня сейчас закрыта или не успевает. Выберите другую кухню.",
            "Бұл асхана қазір жабық немесе үлгермейді. Басқасын таңдаңыз.",
        )
    if repeat:
        prefix += (
            names[d["r"]]
            + "\n"
            + detail(d["cart"])
            + "\n"
            + cash(total(d["cart"]))
            + "\n"
        )
    return checkout(d, s, dt, t, prefix, confirm, yes, no)


# Calculate every quote from the current menu, including after a price change.
AREAS = {
    "нур сити": "Нур-Сити",
    "нурсити": "Нур-Сити",
    "келешек": "Келешек",
    "заречный": "Заречный",
}


def place(p):
    return next(
        (
            name
            for token, name in AREAS.items()
            if re.search(r"\b" + token + r"(?:ге|га|ке|ка|не)?\b", p)
        ),
        None,
    )


def delivery_bill(d, dt, t):
    subtotal = total(d["cart"])
    area = d.get("zone")
    if area not in ("city", "suburb"):
        return (
            t("Блюда — ", "Тағамдар — ")
            + cash(subtotal)
            + "\n"
            + t(
                "Куда доставить — по городу или за город?",
                "Қала ішіне ме, әлде қала сыртына ма?",
            )
        )
    q = quote(subtotal, area, minute(dt))
    threshold = delivery["free_from_" + area + "_kzt"]
    area_name = (
        t("По городу", "Қала ішінде")
        if area == "city"
        else t("За город", "Қала сыртына")
    )
    if area == "suburb" and d.get("area_name") in AREAS.values():
        area_name = d["area_name"] + t(" · за город", " · қала сырты")
    lines = [
        area_name
        + t(". Бесплатная доставка от ", ". Тегін жеткізу шегі — ")
        + cash(threshold)
        + "."
    ]
    if q["fee"]:
        lines.append(
            t("До бесплатной доставки ещё ", "Тегін жеткізуге тағы ")
            + cash(q["gap"])
            + "."
        )
    lines.append(t("Блюда — ", "Тағамдар — ") + cash(subtotal))
    lines.append(
        (t("Курьер от ", "Жеткізу кемінде ") + cash(q["fee"]))
        if q["fee"]
        else t("Бесплатная доставка", "Жеткізу тегін")
    )
    lines.append(
        (t("Итого от ", "Барлығы кемінде ") if q["fee"] else t("Итого ", "Барлығы "))
        + cash(q["total"])
    )
    if d.get("pay"):
        lines.append(
            t("Оплата — ", "Төлем — ") + pay_name(d, t) + t(" (демо)", " (сынақ)")
        )
    return "\n".join(lines)


def pay_name(d, t):
    return {
        "cash": t("Наличные", "Қолма-қол"),
        "card": t("Карта", "Карта"),
        "Kaspi": "Kaspi",
    }[d["pay"]]


def asks_cost(p):
    return bool(
        re.search(
            r"сколько|почем\b|стоимост|цена доставки|сумм\w* (?:с доставкой|к оплате)|итог\w* (?:с доставкой|к оплате)|канша|жеткизу куны|жеткизу багасы",
            p,
        )
        and re.search(
            r"достав|курьер|заплачу|платить|к оплате|в итоге|итоговая сумма|сколько всего|жеткиз|барлыгы|толе",
            p,
        )
        and not re.search(
            r"сколько (?:ждать|минут|времени|часов)|во сколько(?! обойдется)|канша минут|сагат нешеде|добав|убер|замени|удали|ауыстыр|косшы|измен|пересчитай|самовывоз|через \d|завтра|ертең|ертен",
            p,
        )
    )


def cost_turn(d, text, dt, t):
    p = words(text)
    if (
        d.get("mode") != "delivery"
        or not asks_cost(p)
        or d.get("step") not in ("time", "address", "payment", "confirm", "fee", "zone")
    ):
        return None
    if re.search(r"\d[\d ()+-]{8,}\d", text):
        return None
    bill = delivery_bill(d, dt, t)
    if not d.get("zone"):
        return bill
    if d.get("step") in ("time", "address") and d.get("proposed") and not d.get("time"):
        lead = re.split(
            r"\b(?:сколько|какая|стоимость|цена|почем|во сколько|жеткизу|канша|барлыгы)\b",
            p,
            1,
        )[0].strip()
        lead = re.sub(r" (?:а|и|а тогда|тогда|ал)$", "", lead)
        consent = answer_kind(lead) in ("yes", "fits") or lead in (
            "время мне подходит",
            "ия уакыт жарайды",
            "иа уакыт жарайды",
            "уакыт ынгайлы",
            "ия уакыт ынгайлы",
            "иа уакыт ынгайлы",
        )
        if re.search(
            r"\b(?:нет|не|отмена|передумал\w*|если|жок|емес|егер|неудобно|раньше|позже|другое|или|но|стоп|отбой)\b|\d",
            p,
        ) or re.search(r"подходит\s*\?|жарайды\s*\?|да\s*\?|❌|👎", text.lower()):
            consent = False
        if consent:
            d["step"] = (
                "time"  # Also resume a 5.1 address prompt with an unaccepted slot.
            )
            # Acknowledging the time never approves a fee or places the order.
            result = checkout(d, "", dt, t, "", False, True, False)
            if d.get("step") == "payment":
                return bill + "\n" + result
            return result
    return bill + "\n" + prompt(d, t)


def checkout(d, s, dt, t, out, confirm, yes, no):
    import secrets

    i = d["r"]
    cart = d["cart"]
    amount = total(cart)
    if any(not items[k].get("available", True) for k in cart):
        d.pop("ready", None)
        return t("Состав изменился. Проверьте корзину.", "Себетті тексеріңіз.")
    mode = d.get("mode")

    def ask(step, a, b):
        d["step"] = step
        return out + t(a, b)

    if d.get("time"):
        at = datetime.fromisoformat(d["time"])
        if at < dt + timedelta(minutes=60) or not slot(i, at, mode):
            d.pop("ready", None)
            d.pop("time")
            d["requested_clock"]=at.strftime("%H:%M")
            # Respect the requested day and allow time to finish the conversation.
            anchor = dt
            if at.date() > dt.date():
                anchor = at - timedelta(minutes=60)
            at = suggested_slot(i, anchor, mode)
            if mode == "delivery" and d.get("zone"):
                out += delivery_bill(d, dt, t) + "\n"
            out += (
                t(
                    "Не успеем. На заказ нужно минимум 60 минут. Предлагаю ",
                    "Үлгермейміз. Кемінде 60 минут керек. Ұсынылатын уақыт ",
                )
                + at.strftime("%d.%m %H:%M")
                + "\n"
            )
            d["proposed"] = at.isoformat()
            return ask(
                "time",
                "Вам подходит?",
                "Осы уақыт ыңғайлы ма?",
            )
    elif d.get("step") == "time" and d.get("proposed") and yes:
        d["time"] = d.pop("proposed")
        return checkout(d, s, dt, t, out, False, False, False)
    elif not slot(i, dt + timedelta(minutes=60), "pickup"):
        return ask(
            "time",
            "Кухня закрыта. Начните новый заказ словом «заново».",
            "Асхана жабық. «Басынан» деп жазыңыз.",
        )
    if amount > d.get("budget", 10**9) and amount > d.get("approved", 0):
        if d.get("step") == "limit" and yes:
            previous = d.pop("minimum_quote", None)
            if previous and previous != amount:
                return t("Цена изменилась. ", "Баға өзгерді. ") + minimum_offer(d, t)
            if previous:
                d["offered"] = True
                out += t(
                    f"Бюджет увеличен до {cash(amount)}.\n",
                    f"Жаңа бюджет — {cash(amount)}.\n",
                )
            d["approved"] = amount
            d["budget"] = amount
        else:
            if (
                d.get("step") == "limit"
                and d.get("minimum_quote")
                and len(cart) == 1
                and sum(cart.values()) == d.get("n")
            ):
                return minimum_offer(d, t)
            # Use a real eligible menu item to explain what the budget covers.
            limit = d["budget"]
            places = [d["route"]] if d.get("route") is not None else range(len(names))
            eligible = [
                x
                for ri in places
                if slot(ri, dt + timedelta(minutes=60), mode)
                for x in candidates(ri, d)
                if x["price_kzt"] > 0
            ]
            if eligible:
                fit = [x for x in eligible if x["price_kzt"] <= limit]
                x = (
                    max(fit, key=lambda x: x["price_kzt"])
                    if fit
                    else min(eligible, key=lambda x: x["price_kzt"])
                )
                out += (
                    t(
                        "В пределах суммы есть, например ",
                        "Осы сомаға жеке өнім бар, мысалы ",
                    )
                    if fit
                    else t(
                        "Подходящих блюд за эту сумму нет. Самое дешёвое из подходящих — ",
                        "Бұл ақшаға өнім жоқ. Ең арзаны — ",
                    )
                )
                out += (
                    x["restaurant"]
                    + " · "
                    + x["name"]
                    + " · "
                    + cash(x["price_kzt"])
                    + t(" без доставки.\n", " жеткізусіз.\n")
                )
            return ask(
                "limit",
                "Бюджета не хватает. Разница — "
                + cash(amount - d.get("budget", 0))
                + ". Увеличить бюджет?",
                "Бюджет жеткіліксіз. Бұл тек балама. Бюджетті арттырасыз ба?",
            )
    if not d.get("offered") and not d.get("declined"):
        d["offered"] = True
        k = addon(d)
        if k:
            d["offer"] = k
            d["offer_price"] = items[k]["price_kzt"]
            x = items[k]
            new = amount + x["price_kzt"]
            if mode == "delivery" and d.get("zone"):
                import group_changes as gc

                out += gc.quote_note(d, dt, t)
                proposed = quote(new, d["zone"], minute(dt))
                new = proposed["total"]
            out += (
                t("Добавить ", "Қосайық па, ")
                + x["name"]
                + " · "
                + cash(x["price_kzt"])
                + (
                    t("? С доставкой от ", "? Жеткізумен кемінде ")
                    if mode == "delivery" and d.get("zone") and proposed["fee"]
                    else t("? С ним выйдет ", "? Барлығы ")
                )
                + cash(new)
            )
            if new > d.get("budget", 10**9):
                out += t(" (выше бюджета)", " (бюджеттен жоғары)")
            return ask("offer", ".", ".")
    if d.get("offer") and not out:
        return ask(
            "offer",
            "Добавить предложенную позицию? Да или нет?",
            "Қосымша тағамды қосайық па? Иә немесе жоқ?",
        )
    if not mode:
        return ask(
            "mode",
            "Вам удобнее самовывоз или доставка?",
            "Өзіңіз аласыз ба, әлде жеткізу керек пе?",
        )
    if (
        mode == "delivery"
        and not d.get("time")
        and not slot(i, dt + timedelta(minutes=60), mode)
    ):
        available = nearest(i, dt, mode)
        d["proposed"] = available.isoformat()
        return ask(
            "time",
            "Доставка сейчас недоступна. Ближайшее время "
            + available.strftime("%d.%m %H:%M")
            + ". Подходит?",
            "Қазір жеткізу мүмкін емес. Ең ерте уақыт "
            + available.strftime("%d.%m %H:%M")
            + ". Жарай ма?",
        )
    if mode == "delivery" and not d.get("zone"):
        return ask(
            "zone",
            "По городу или за город (Нур-Сити, Келешек, Заречный)?",
            "Қала ішінде ме, әлде қала сыртында ма (Нұр-Сити, Келешек, Заречный)?",
        )
    z = d["zone"] if mode == "delivery" else "pickup"
    q = quote(amount, z, minute(dt))
    fee = q["fee"]
    full = q["total"]
    cost = (
        t("Курьер от ", "Курьер ")
        + cash(fee)
        + t(", до бесплатной доставки ещё ", ", тегін жеткізуге тағы ")
        + cash(q["gap"])
        if fee
        else (
            t("Бесплатная доставка", "Жеткізу тегін")
            if mode == "delivery"
            else t("Самовывоз", "Өзі алып кету")
        )
    )
    if mode == "delivery" and (
        not d.get("address")
        or (
            full > max(d.get("budget", 10**9), d.get("approved", 0))
            and not (d.get("step") == "fee" and yes)
        )
    ):
        if d.get("time"):
            out += (
                t("Время доставки — ", "Жеткізу уақыты — ")
                + datetime.fromisoformat(d["time"]).strftime("%d.%m %H:%M")
                + "\n"
            )
        out += delivery_bill(d, dt, t) + "\n"
    if full > max(d.get("budget", 10**9), d.get("approved", 0)):
        if d.get("step") == "fee" and yes:
            d["approved"] = full
        else:
            return ask(
                "fee",
                "Выше бюджета. Согласны? Или самовывоз?",
                "Бюджеттен жоғары. Келісесіз бе? Әлде өзіңіз аласыз ба?",
            )
    if mode == "delivery" and not d.get("address"):
        return ask(
            "address",
            "Для теста укажите вымышленный адрес, например «Тестовая 7».",
            "Ойдан шығарылған мекенжай жазыңыз, мысалы «Сынақ 7».",
        )
    if not d.get("time"):
        at = suggested_slot(i, dt, mode)
        d["proposed"] = at.isoformat()
        return ask(
            "time",
            ("Можем привезти " if mode == "delivery" else "Можно забрать заказ ")
            + at.strftime("%d.%m в %H:%M")
            + ". Вам подходит?",
            "Ұсынылатын уақыт "
            + at.strftime("%d.%m %H:%M")
            + ". Жарай ма? Немесе уақытты жазыңыз.",
        )
    if not d.get("pay"):
        out += (
            t("Время ", "Уақыт ")
            + datetime.fromisoformat(d["time"]).strftime("%d.%m %H:%M")
            + ". "
        )
        return ask(
            "payment",
            "Как оплатите? Можно наличными при получении, через Kaspi или картой. Это демо, деньги переводить не нужно.",
            "Төлем түрі қандай? Алғанда қолма-қол немесе қабылдаған соң Kaspi / карта. Сынақ, ақша аудармаңыз.",
        )
    at = datetime.fromisoformat(d["time"])
    loc = d["address"] if mode == "delivery" else slot(i, at, mode)
    pay = pay_name(d, t)
    label = {
        "pickup": "",
        "city": t("город", "қала"),
        "suburb": t("пригород", "қала сырты"),
    }[z]
    if z == "suburb" and d.get("area_name") in AREAS.values():
        label += " " + d["area_name"]
    summary = (
        f"{names[i]}\n{detail(cart)}\n{cash(amount)} · {cost}\n{label} {loc} · {at:%d.%m %H:%M}\n{pay} · DEMO\n"
        + (t("Итого от ", "Кемінде ") if fee else t("Итого ", "Барлығы "))
        + cash(full)
    )
    if d.get("children"):
        import group_changes as gc

        summary += "\n" + gc.family_line(d, t).strip()
    if d.get("avoid"):
        summary += t("\nПроверить состав!", "\nҚұрамды тексеру керек!")
    # A language switch changes the receipt wording but never the accepted terms.
    terms_key = [
        i,
        dict(cart),
        detail(cart),
        amount,
        fee,
        full,
        mode,
        z,
        loc,
        at.isoformat(),
        d["pay"],
        d.get("avoid", []),
    ]
    if (
        confirm
        and d.get("ready")
        and (
            d.get("ready_key") == terms_key
            if "ready_key" in d
            else d["ready"] == summary
        )
    ):
        code = "A" + secrets.token_hex(4).upper()
        event = dict(
            id=code, summary=summary, check=d.get("avoid", []), cart=cart, kind="order"
        )
        total_label = (
            t("Итого от ", "Кемінде ") if fee else t("Итого ", "Барлығы ")
        ) + cash(full)
        event.update(
            restaurant=names[i],
            mode=mode,
            pay=d["pay"],
            eta=at.strftime("%d.%m %H:%M"),
            amount=full,
            fee=fee,
            total_label=total_label,
            receipt=names[i] + "\n" + detail(cart) + "\n" + total_label,
        )
        last = {k: d[k] for k in ("cart", "r", "n", "avoid", "mild") if k in d}
        kk = d.get("kk")
        d.clear()
        d.update(last=last, event=event, kk=kk)
        from service import payinfo

        return (
            t("Демо-заказ №", "Сынақ тапсырысы №")
            + code
            + t(" в очереди оператора.\n", " оператор кезегінде.\n")
            + summary
            + "\n\n"
            + payinfo(event, "new", kk)
            + t(
                f"\nПроверить — «Статус {code}». До принятия — «Отмени заказ {code}».",
                f"\n«Күйі {code}». Қабылдауға дейін «Бас тарту {code}».",
            )
        )
    if confirm and d.get("ready") and d["ready"] != summary:
        out += t(
            "Итог изменился. Проверьте сумму ещё раз.\n",
            "Сома өзгерді. Қайта тексеріңіз.\n",
        )
    d["ready_key"] = terms_key
    d["ready"] = summary
    return ask(
        "confirm",
        summary
        + "\nПодтвердить демо-заказ? «Да» — отправить, «нет» — изменить. Денег не спишем.",
        summary + "\nСынақ тапсырысын растайсыз ба? «Иә», «жоқ» немесе «басынан».",
    )


def invalid_guests(text):
    """Check numeric group sizes before punctuation is lost or long digits resemble a card."""
    raw = norm(text)
    unit = r"(?:гост(?:я|ей|ь|и)\w*|человек\w*|чел|адам\w*|киси\w*)"
    number = r"[-−]?\d+(?:[.,/]\d+)?"
    patterns = [
        rf"(?<![\w.,/−-])({number})\s*{unit}\b",
        rf"\b(?:нас|биз|бизге|человек|гостей)\s+(?:теперь |будет |стало )?({number})(?![.,/]\d|\d|\s*(?:тыс|мын|тенге|тг|₸|[кk]\b|мин|руб|:))",
        rf"^(?:на|для)\s+({number})$",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, raw):
            token = match[1]
            if not token.isdecimal() or not 1 <= int(token) <= 50:
                return True
    return False


def count_prompt(kk):
    return (
        "Адам санын 1-ден 50-ге дейінгі бүтін санмен жазыңыз. Себет өзгерген жоқ."
        if kk
        else "Укажите целое число гостей от 1 до 50. Корзину не менял."
    )
