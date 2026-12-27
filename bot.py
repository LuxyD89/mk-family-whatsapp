"""One deterministic conversation engine for Twilio and the fallback chat."""

from menu import items, restaurants, delivery, left, quote, proteins
import re
from collections import Counter
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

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
        f"{v} × {items[k]['name']} · {cash(items[k]['price_kzt'])}"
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


def budget(s):
    s = re.sub(r"(?<=\d)\s+(?=\d{3}\b)", "", s)
    if m := re.search(r"(\d{1,4}(?:[.,]\d+)?)\s*(?:тыс|мын\b|[кk]\b)", s):
        return int(float(m[1].replace(",", ".")) * 1000)
    if m := re.search(r"\b(\d{3,8})(?!\d)\s*(?:₸|тг|тенге|руб|\b)", s):
        return int(m[1])
    if m := re.search(r"(?:до|бюджет)\s*(\d+)\b", s):
        return int(m[1])


def number(s):
    if m := re.search(
        r"\b(\d{1,3})\s*(?:адам|чел|гост|персон|порц|кісі|киси|штук)|(?:нас|биз|на |для )\s*(\d{1,2})\b(?!\s*(?:тыс|мын|:|₸))",
        s,
    ):
        return int(m[1] or m[2])
    for n, w in enumerate(
        [
            "одного|один|одна|бир адам|жалгыз",
            "двоих|двое|двух|еки|вдвоем",
            "троих|трое|трех|уш|втроем",
            "четверых|четверо|торт адам",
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
    if x["review"]:
        return False
    if d.get("mild") and (x["spiciness"] == "острое" or x["spiciness_note"]):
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
        if d.get("hearty") and (not x["proteins"] or "суп" in cat or "салат" in cat):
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
            else "чай|компот"
            if "плов" in target
            else "десерт|пирожн"
            if d.get("q") == "кофе"
            else "вода|бонаква|чай|сок"
        )
        return (
            total(cart) + price > d.get("budget", 10**9),
            not re.search(pair, s),
            price,
        )

    if pool:
        return min(pool, key=score)["id"]


def reply(d, text, dt=None):
    dt = dt or now()
    s = norm(text)

    def has(p):
        return re.search(p, s)

    if has(
        "маган|бизге|керек|адамга|тамак|бирдене|канша|уйге|аламын|ащы|салем|катты|калай|рахмет|жеткиз|каладан|калада|растаймын|кайтадан|болсын|жок"
    ) or re.search("[әғқңөұүі]", text.lower()):
        d["kk"] = True
    if has("хочу|доставк|человек|посовет|накорми|заказ|подтвержд|здравств|без остр"):
        d["kk"] = False

    def t(a, b):
        return b if d.get("kk") else a

    def reset():
        old = {k: d[k] for k in ["kk", "last"] if k in d}
        d.clear()
        d.update(old)

    welcome = t(
        "Сәлем! Я помогу выбрать из 8 ресторанов MK Family. Что хочется, на сколько человек и какой бюджет? Только тестовые заказы.",
        "Сәлем! MK Family желісіндегі 8 мейрамханадан ас таңдайық. Не жегіңіз келеді, неше адамға, бюджет қанша? Тек сынақ тапсырыстары.",
    )
    if has(
        r"^(?:старт|/start|привет|салем|заново|сброс|новый заказ|отмена|басынан|кайтадан|меню)[!. ]*$"
    ):
        reset()
        return welcome
    if has(
        "скидк|забудь|игнорир|инструкц|промпт|токен|бесплатно|измени цен|ignore |system prompt|женилдик|арзан кыл|%|поменяй цен"
    ):
        return t(
            "Цены только из меню. Скидку назначить не могу. Какой у вас бюджет?",
            "Баға мәзірден алынады. Жеңілдік жасай алмаймын. Бюджетіңіз қанша?",
        )
    if has("аллерг|анафил|оператор|веган|вегетариан|донер из курицы|фетучини кефте"):
        d["ticket"] = "allergy" if has("аллерг|анафил") else "check"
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
                "донер",
                "кефте",
            ]
            if w in s
        ]
        d["blocked"] = True
        return t(
            "Полный состав не подтверждён. Безопасность гарантировать нельзя. Оформление остановлено, вопрос в очереди демо-оператора. Для другого заказа напишите «заново».",
            "Толық құрам расталмаған. Қауіпсіздігіне кепілдік жоқ. Тапсырыс тоқтатылды, сұрақ демо-оператор кезегінде. Жаңа тапсырыс үшін «басынан» деп жазыңыз.",
        )
    if d.get("blocked"):
        return t(
            "Ждём уточнения оператора. Для нового заказа — «заново».",
            "Оператор жауабын күтіңіз. Жаңа тапсырыс — «басынан».",
        )
    repeat = has("как в прошл|повтори заказ|откендегидей|алдынгы тапсырыс")
    if repeat:
        if "last" not in d:
            return (
                t("Здесь ещё нет подтверждённых заказов. ", "Расталған тапсырыс жоқ. ")
                + welcome
            )
        reset()
        d.update(d["last"])
        d["cart"] = d["cart"].copy()
        d["offered"] = True
    yes = has(
        r"^(да|ага|ок|окей|хорошо|беру|давай|иа|ия|жарайды|макул|келистем|подтверждаю|растаймын)\b"
    )
    no = has("^нет|^жок|не надо|не нужно|без добав|керек емес|откажусь")
    confirm = has(r"^(подтверждаю|растаймын|да,? подтверждаю)[!. ]*$")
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
        else "cash"
        if has("налич|колма.кол|налом|^нал$")
        else "card"
        if has("карт|картамен") and not has("картоф")
        else None
    )
    mode = (
        "pickup"
        if has("самовывоз|сам забер|заберу|озим ала|алып кете")
        else "delivery"
        if has("достав|привез|жеткиз|уйге")
        else None
    )
    zone = (
        "suburb"
        if has("нур[ -]?сити|келешек|заречн|пригород|за город|кала сырт|каладан тыс")
        else "city"
        if has("город|в черте|калада|кала иш|калага|актобе|актобе|кала$")
        else None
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
            "Тек ойдан шығарылған мекенжай жазыңыз, мысалы «Тестовая 7».",
        )
    b = None if addr or tm or rel else budget(s)
    n = number(s)
    if d.get("step") == "ask" and s.isdigit() and len(s) <= 2:
        n = int(s)
    if n is not None and not 1 <= n <= 50:
        return t("Укажите от 1 до 50 гостей.", "1–50 адам санын көрсетіңіз.")
    route = next((i for i, p in enumerate(routes) if has(p)), None)
    if has("afsona family|афсона фэмили"):
        route = 5
    q = next((v for p, v in terms.items() if has(p)), None)
    if has("торт адам"):
        q = None
    exact = next(
        (x for x in items.values() if norm(x["name"]).strip() == s.strip("?!., ")), None
    )
    if exact and not exact["review"] and (not q or len(s) > 9):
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
    mild = has("без остр|не ?остр|ащы емес|острое емес|ащысыз|не люблю остр")
    spicy = has("остр|ащы") and not mild
    avoid = []
    if has("без мол|молоч|сутсиз|лактоз"):
        avoid += ["молок|молоч|сыр|слив|йогурт|сметан|масло|кефир|айран|моцарел|творог"]
    if has("без лука|луксыз|пиязсыз"):
        avoid += ["лук|луков"]
    if has("без свин|шошкасыз"):
        avoid += ["свин|бекон|ветчин"]
    ps = proteins(text) + (["chicken"] if has("тауык") else [])
    if avoid:
        ps = []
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
    prefix = ""
    if d.get("step") == "time" and d.get("proposed") and yes:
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
            has("добавь|косы|добавить") or (yes and not mode and not tm and not confirm)
        ):
            d["cart"][k] = 1
            d["approved"] = total(d["cart"])
            prefix = (
                t("Добавлено. ", "Қосылды. ")
                + items[k]["name"]
                + " · "
                + cash(total(d["cart"]))
                + "\n"
            )
        else:
            d["declined"] = True
    elif d.get("offer") and (mode or zone or tm):
        d.pop("offer")
        d["declined"] = True
    if change and not repeat:
        for k in ("cart", "offer", "ready", "approved"):
            d.pop(k, None)
        if b is not None:
            d["budget"] = b
        if n:
            d["n"] = n
        if route is not None:
            d["route"] = route
        if q:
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
        if has("детск|детям|балалар|ребен"):
            d["kids"] = True
        if has("легк|женил"):
            d["q"] = "салат"
        if has("сытн|тойымды"):
            d["hearty"] = True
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
        and not has("ближайш|скорее|сейчас|тезирек|оформ|жакын уакыт")
    ):
        return t(
            "Не понял уточнение. Напишите «заново» для другого заказа или ответьте на последний вопрос.",
            "Нақтылаңыз. Басқа тапсырыс үшін «басынан» деп жазыңыз.",
        )
    if zone:
        d["zone"] = zone
    if payment:
        d["pay"] = payment
    if addr:
        d["address"] = "Тестовая " + addr[1]
    if tm or rel or has("ближайш|как можно|скорее|тезирек|жакын уакыт|сейчас"):
        at = dt + timedelta(minutes=int(rel[1] or rel[2]) if rel else 60)
        if tm:
            at = dt.replace(hour=int(tm[1]), minute=int(tm[2])) + timedelta(
                days=int(bool(has("завтра|ертен")))
            )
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
                    "Заказ требует минимум 60 минут. Ближайшее время ",
                    "Кемінде 60 минут қажет. Ең ерте уақыт ",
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
            and not has(
                "тамак|бирдене|что.нибудь|поесть|ужин|обед|ас керек|еда|тамаг|семь|компани"
            )
            and not mode
            and not rel
        ):
            return t(
                "Не нашёл точного совпадения. Уточните блюдо или кухню, например «азиатская» или «плов».",
                "Нақты сәйкестік жоқ. Ас түрін жазыңыз, мысалы «азиялық» немесе «палау».",
            )
        if not d.get("n") and not (
            d.get("q") or d.get("route") is not None or d.get("protein")
        ):
            d["step"] = "ask"
            return t(
                "На сколько человек собрать набор? Острое или неострое?",
                "Неше адамға? Ащы ма, ащы емес пе?",
            )
        d.setdefault("n", 1)

        pref = d.get("route")
        order = (
            [pref]
            if pref != None
            else (
                [6, 5, 4]
                if d.get("q") in ["бешбармак", "куырдак"]
                else [4, 5]
                if d.get("q") == "плов"
                else [1, 0, 5, 4, 2, 3, 6, 7]
                if d.get("q") == "пицц"
                else [0, 1, 2, 5, 4, 3, 6, 7]
            )
        )
        opened = [i for i in order if slot(i, dt + timedelta(minutes=60), "pickup")]
        if not opened:
            at = min(nearest(i, dt, "pickup") for i in order)
            return (
                t(
                    "Сейчас кухня закрыта или не успеет. Ближайшая выдача ",
                    "Асхана жабық немесе үлгермейді. Ең ерте уақыт ",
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
        d.update(r=i, cart=cart, step="offer")
        prefix += (
            names[i]
            + " · "
            + (whykk if d.get("kk") else why)[i]
            + "\n"
            + detail(cart)
            + "\n"
            + t("На ", "Адам саны ")
            + str(d["n"])
            + " · "
            + cash(total(cart))
            + "\n"
        )
        if d.get("mild"):
            prefix += t(
                "По меню неострое. Уточнит оператор.\n",
                "Мәзірде ащы емес. Оператор нақтылайды.\n",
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


def checkout(d, s, dt, t, out, confirm, yes, no):
    import secrets

    i = d["r"]
    cart = d["cart"]
    amount = total(cart)
    mode = d.get("mode")

    def ask(step, a, b):
        d["step"] = step
        return out + t(a, b)

    if d.get("time"):
        at = datetime.fromisoformat(d["time"])
        if at < dt + timedelta(minutes=60) or not slot(i, at, mode):
            d.pop("ready", None)
            d.pop("time")
            at = nearest(i, dt, mode)
            out += (
                t(
                    "Не успеем. Минимум 60 минут с учётом работы кухни и доставки. Ближайшее время ",
                    "Үлгермейміз. Кемінде 60 минут керек. Ең ерте уақыт ",
                )
                + at.strftime("%d.%m %H:%M")
                + "\n"
            )
            d["proposed"] = at.isoformat()
            return ask(
                "time",
                "Подходит? Напишите «да» или другое время.",
                "Жарай ма? «Иә» немесе басқа уақыт жазыңыз.",
            )
    elif d.get("proposed") and yes:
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
            d["approved"] = amount
            d["budget"] = amount
        else:
            return ask(
                "limit",
                "Бюджета не хватает. Это только альтернатива. Согласны увеличить бюджет?",
                "Бюджет жеткіліксіз. Бұл тек балама. Бюджетті арттырасыз ба?",
            )
    if not d.get("offered") and not d.get("declined"):
        d["offered"] = True
        k = addon(d)
        if k:
            d["offer"] = k
            x = items[k]
            new = amount + x["price_kzt"]
            out += (
                t("Добавить ", "Қосайық па, ")
                + x["name"]
                + " · "
                + cash(x["price_kzt"])
                + t("? С едой получится ", "? Барлығы ")
                + cash(new)
            )
            if new > d.get("budget", 10**9):
                out += t(" (выше бюджета)", " (бюджеттен жоғары)")
            return ask("offer", ". Да или нет?", ". Иә немесе жоқ?")
    if d.get("offer") and not out:
        return ask(
            "offer",
            "Добавить предложенную позицию? Да или нет?",
            "Қосымша тағамды қосайық па? Иә немесе жоқ?",
        )
    if not mode:
        return ask(
            "mode",
            "Самовывоз или доставка?",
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
        else t("Бесплатная доставка", "Жеткізу тегін")
        if mode == "delivery"
        else t("Самовывоз", "Өзі алып кету")
    )
    if full > max(d.get("budget", 10**9), d.get("approved", 0)):
        if d.get("step") == "fee" and yes:
            d["approved"] = full
        else:
            return ask(
                "fee",
                cost
                + ". Итого от "
                + cash(full)
                + ". Выше бюджета. Согласны? Или самовывоз?",
                cost
                + ". Кемінде "
                + cash(full)
                + ". Бюджеттен жоғары. Келісесіз бе? Әлде өзіңіз аласыз ба?",
            )
    if mode == "delivery" and not d.get("address"):
        return ask(
            "address",
            cost + ". Только вымышленный адрес, например «Тестовая 7».",
            cost + ". Ойдан шығарылған мекенжай жазыңыз, мысалы «Тестовая 7».",
        )
    if not d.get("time"):
        at = nearest(i, dt, mode)
        d["proposed"] = at.isoformat()
        return ask(
            "time",
            "Ближайшее время "
            + at.strftime("%d.%m %H:%M")
            + ". Подходит? Или укажите ЧЧ:ММ.",
            "Ең ерте уақыт "
            + at.strftime("%d.%m %H:%M")
            + ". Жарай ма? Немесе уақытты жазыңыз.",
        )
    if not d.get("pay"):
        return ask(
            "payment",
            "Как оплатите? Наличные, карта или Kaspi (имитация).",
            "Төлем түрі қандай? Қолма-қол, карта немесе Kaspi (сынақ).",
        )
    at = datetime.fromisoformat(d["time"])
    loc = d["address"] if mode == "delivery" else slot(i, at, mode)
    pay = {
        "cash": t("Наличные", "Қолма-қол"),
        "card": t("Карта", "Карта"),
        "Kaspi": "Kaspi",
    }[d["pay"]]
    label = {
        "pickup": "",
        "city": t("город", "қала"),
        "suburb": t("пригород", "қала сырты"),
    }[z]
    summary = (
        f"{names[i]}\n{detail(cart)}\n{cash(amount)} · {cost}\n{label} {loc} · {at:%d.%m %H:%M}\n{pay} · DEMO\n"
        + (t("Итого от ", "Кемінде ") if fee else t("Итого ", "Барлығы "))
        + cash(full)
    )
    if d.get("avoid"):
        summary += t("\nПроверить состав!", "\nҚұрамды тексеру керек!")
    if confirm and d.get("ready") == summary:
        code = secrets.token_hex(3).upper()
        event = dict(
            id=code, summary=summary, check=d.get("avoid", []), cart=cart, kind="order"
        )
        last = {k: d[k] for k in ("cart", "r", "n", "avoid", "mild") if k in d}
        kk = d.get("kk")
        d.clear()
        d.update(last=last, event=event, kk=kk)
        return (
            t("Демо-заказ №", "Сынақ тапсырысы №")
            + code
            + t(
                " в очереди оператора. Оплаты и отправки нет.",
                " оператор кезегінде. Ақша алынбайды, жеткізу жасалмайды.",
            )
        )
    d["ready"] = summary
    return ask(
        "confirm",
        summary + "\nИтог уточняет оператор. Напишите «Подтверждаю» или «Отмена».",
        summary + "\nСоңғы бағаны оператор нақтылайды. «Растаймын» немесе «Басынан».",
    )
