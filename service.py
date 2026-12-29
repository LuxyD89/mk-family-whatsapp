"""Demo order lifecycle. No money or payment credentials are processed."""

import os, re, time, json, hmac, base64
from contextlib import closing, contextmanager
from datetime import datetime
from fastapi import HTTPException, Request, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from cryptography.fernet import Fernet, InvalidToken
import bot, menu

DDL = (
    "CREATE TABLE IF NOT EXISTS operations(code TEXT PRIMARY KEY,sid TEXT NOT NULL,state TEXT NOT NULL,version INT NOT NULL,body TEXT NOT NULL,created BIGINT NOT NULL,updated BIGINT NOT NULL,notice TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS ops_user ON operations(sid,created DESC)",
    "CREATE INDEX IF NOT EXISTS ops_time ON operations(updated DESC)",
    "CREATE TABLE IF NOT EXISTS prices(item TEXT PRIMARY KEY,price INT NOT NULL,available INT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS contacts(sid TEXT PRIMARY KEY,recipient TEXT NOT NULL,stamp BIGINT NOT NULL)",
)
labels = {
    "new": ("Ожидает принятия рестораном", "Мейрамхананың растауын күтуде"),
    "waiting": ("Принят, ждём демо-оплату", "Қабылданды, сынақ төлемін күтеміз"),
    "accepted": ("Ресторан принял заказ", "Мейрамхана қабылдады"),
    "paid": ("Демо-оплата подтверждена", "Сынақ төлемі расталды"),
    "cooking": ("Готовится", "Дайындалып жатыр"),
    "ready": ("Можно забрать", "Алып кетуге дайын"),
    "courier": ("Передан курьеру", "Курьерге берілді"),
    "done": ("Заказ выполнен", "Тапсырыс орындалды"),
    "rejected": ("Ресторан отклонил заказ", "Мейрамхана қабылдамады"),
    "cancelled": ("Отменён клиентом", "Клиент бас тартты"),
    "help": ("Вопрос оператору", "Операторға сұрақ"),
    "verified": (
        "Состав проверен. Напишите «продолжить».",
        "Құрамы тексерілді. «Жалғастыру» деп жазыңыз.",
    ),
    "reviewed": ("Оператор рассмотрел обращение", "Өтініш қаралды"),
}
buttons = {
    "waiting": "Принять",
    "accepted": "Принять",
    "rejected": "Отклонить",
    "cooking": "Начать готовить",
    "ready": "Готов к выдаче",
    "courier": "Передать курьеру",
    "done": "Завершить",
    "verified": "Состав проверен, разрешить продолжение",
    "reviewed": "Отметить просмотренным",
}


def actions(s, o):
    return {
        "new": ["accepted" if o.get("pay") == "cash" else "waiting", "rejected"],
        "waiting": ["rejected"],
        "paid": ["cooking"],
        "accepted": ["cooking"],
        "cooking": ["ready" if o.get("mode") == "pickup" else "courier"],
        "courier": ["done"],
        "ready": ["done"],
        "help": (
            ["verified", "reviewed"]
            if o.get("kind") in ("allergy", "check") and o.get("cart")
            else ["reviewed"]
        ),
    }.get(s, [])


def payinfo(o, state, kk=False):
    k = int(bool(kk))
    demo = ("Демо. Деньги переводить не нужно.", "Сынақ. Ақша аудармаңыз.")[k]
    if state in ("rejected", "cancelled", "help", "reviewed"):
        return demo
    if o.get("pay") == "cash":
        if state == "done":
            return (
                "Наличные при получении · имитация",
                "Алу кезінде қолма-қол · сынақ",
            )[k]
        where = (
            ("на кассе", "кассада")[k]
            if o.get("mode") == "pickup"
            else ("курьеру", "курьерге")[k]
        )
        return (f"Наличные {where} при получении. ", f"Алғанда {where} қолма-қол. ")[
            k
        ] + demo
    method = (
        "Kaspi"
        if o.get("pay") == "Kaspi"
        else ("Карта" if o.get("pay") else "Kaspi / карта")
    )
    if state == "waiting":
        return (
            f"{method} · Для имитации напишите «Оплатить {o['id']}». ",
            f"{method} · Сынақ үшін «Төлеу {o['id']}» деп жазыңыз. ",
        )[k] + demo
    if state == "new":
        return (
            f"{method} · Дождитесь принятия. Напишите «Статус», затем следуйте инструкции в чате. ",
            f"{method} · Қабылданған соң «Күйі» деп жазып, нұсқауды орындаңыз. ",
        )[k] + demo
    return (
        f"{method} · Оплачено в демо. Списаний нет.",
        f"{method} · Сынақ төлемі өтті. Ақша алынбады.",
    )[k]


def message(o, state, kk=False):
    k = int(bool(kk))
    text = f"№{o['id']} · {labels[state][k]}"
    if o.get("kind") != "order":
        return text
    text += "\n" + o["restaurant"] + " · " + o["total_label"]
    if state not in ("rejected", "cancelled", "done"):
        text += (
            ("\nПлан на " if not kk else "\nЖоспар ")
            + o["eta"]
            + (" · доставка" if not kk else " · жеткізу")
            if o["mode"] == "delivery"
            else ("\nСамовывоз " if not kk else "\nӨзі алып кету ") + o["eta"]
        )
    return text + "\n" + payinfo(o, state, kk)


def cipher():
    key = os.environ["SESSION_SECRET"].encode()
    return Fernet(
        base64.urlsafe_b64encode(hmac.digest(key, b"mk-notifications-v1", "sha256"))
    )


def remember(c, sid, phone, stamp):
    sql(c, "DELETE FROM contacts WHERE stamp<=?", (stamp - 86400,))
    if phone and os.getenv("WA_NOTIFICATIONS") == "1":
        encrypted = cipher().encrypt(phone.encode()).decode()
        sql(
            c,
            "INSERT INTO contacts VALUES (?,?,?) ON CONFLICT(sid) DO UPDATE SET stamp=excluded.stamp,recipient=excluded.recipient",
            (sid, encrypted, stamp),
        )


def record(c, sid, o, stamp, kk):
    o = dict(o, kk=bool(kk))
    state = "new" if o["kind"] == "order" else "help"
    sql(
        c,
        "INSERT INTO operations VALUES (?,?,?,?,?,?,?,?)",
        (o["id"], sid, state, 0, json.dumps(o, ensure_ascii=False), stamp, stamp, ""),
    )


@contextmanager
def catalog(c):
    changes = sql(c, "SELECT item,price,available FROM prices").fetchall()
    data = menu.items.copy()
    for key, price, available in changes:
        if key in data:
            data[key] = dict(data[key], price_kzt=price, available=bool(available))
    token = bot.current_menu.set(data)
    try:
        yield data
    finally:
        bot.current_menu.reset(token)


def question(c, sid, d, msg, dt):
    p = bot.words(msg)
    kk = d["kk"] = bot.language(msg, d.get("kk", False))

    def t(a, b):
        return b if kk else a

    def resume():
        return "\n" + bot.prompt(d, t) if d.get("cart") and not d.get("blocked") else ""

    if re.search("аллерг|анафил|оператор|кунжут|арахис|кунжит", p):
        return None
    info = bot.information(d, msg)
    if info:
        return info
    if d.get("cart") and not d.get("blocked"):
        if re.search("сусын|напит|айран|сок ", p) and re.search(
            "сколько|цена|стоит|канша|багасы", p
        ):
            k = d.get("offer")
            if k and (
                re.search("сусын|напит", p)
                and bot.items[k]["kind"] == "drink"
                or bot.words(bot.items[k]["name"]) in p
            ):
                x = bot.items[k]
                return x["name"] + " · " + bot.cash(x["price_kzt"]) + resume()
            drinks = [
                x
                for x in bot.items.values()
                if x["restaurant"] == bot.names[d["r"]]
                and bot.ok(x, d)
                and x["kind"] == "drink"
                and ("айран" not in p or "айран" in bot.words(x["name"]))
                and ("сок " not in p or "сок" in bot.words(x["name"]))
            ]
            if drinks:
                return (
                    "\n".join(
                        x["name"] + " · " + bot.cash(x["price_kzt"]) for x in drinks[:4]
                    )
                    + resume()
                )
            return (
                t("Такого напитка в этом меню не нашёл.", "Мұндай сусын табылмады.")
                + resume()
            )
        if re.search(
            "что осталось в корзине|что у меня в заказе|покажи содержимое корзины|себетте не бар",
            p,
        ):
            d["kk"] = "себет" in p
            return bot.reply(d, "себет" if d["kk"] else "корзина", dt)
        if re.search(
            r"почему (?:именно |вы |ты |выбран |выбрали |выбрал )*(?:этот|этот ресторан|такой|его|именно|здесь)|какой ресторан|почему выбрал|неге (?:дал )?осы|неликтен осы",
            p,
        ) or p in ("почему", "а почему", "неге"):
            return bot.restaurant_reason(d, t)
        if d.get("step") == "limit" and re.search(
            "хватит|реально|денег нет|что можно|не жетеди", p
        ):
            return bot.checkout(d, p, dt, t, "", False, False, False)
        if re.search("общий канша|барлыгы канша|сколько всего|сколько в итоге", p):
            return (
                t("Еда без доставки — ", "Жеткізусіз — ")
                + bot.cash(bot.total(d["cart"]))
                + resume()
            )
        if re.fullmatch(r"(?:еки|екі|два) айран(?:а)? (?:добавь|кос)", p):
            return bot.reply(d, "кос 2 айран" if kk else "добавь 2 айрана", dt)
        if re.search("доставка тегин|тегин жеткизу", p):
            p = "жеткизу канша"
    if re.search(r"\d[\d ()+-]{8,}\d", msg) and not re.fullmatch(
        r"(?:толеу|оплатить|отмени заказ|статус|заказ|повтори заказ) [0-9]{10}", p
    ):
        return t(
            "Не присылайте реквизиты. Оплата тестовая.",
            "Деректерді жібермеңіз. Төлем сынақ түрінде.",
        )
    if p in ("казакша", "на казахском", "русский", "по русски", "на русском", "орысша"):
        d["kk"] = kk = p in ("казакша", "на казахском")
        return t("Продолжим на русском.", "Қазақша жалғастырайық.") + resume()
    if p in ("помощь", "команды", "help", "комек"):
        return (
            t(
                "Корзина · Убери №1 · Добавь 2 айрана · Оформить · Как оплатить? · Статус · Мои заказы · Повтори заказ · Оператор · Заново",
                "Себет · №1 алып таста · Қос 2 айран · Рәсімдеу · Қалай төлеймін? · Күйі · Тапсырыстарым · Оператор · Басынан",
            )
            + resume()
        )
    if re.search(
        r"сколько стоит доставка|доставка сколько|условия доставки|жеткизу канша|доставка бесплатная",
        p,
    ):
        a, b, f = [
            bot.cash(menu.delivery[x])
            for x in ("free_from_city_kzt", "free_from_suburb_kzt", "courier_from_kzt")
        ]
        return (
            t(
                f"Бесплатно по городу от {a}, за город от {b}. Иначе курьер от {f}. Минимум 60 минут.",
                f"Қала ішінде {a}, қала сыртында {b} бастап тегін. Әйтпесе {f} бастап. Кемінде 60 минут.",
            )
            + resume()
        )
    view = re.fullmatch(r"(?:меню|мазир)(?: (\d{1,2}))?(?: (\d{1,3}))?", p)
    if view and (view[1] or d.get("cart")):
        index = int(view[1]) - 1 if view[1] else d["r"]
        if not 0 <= index < len(bot.names):
            return t("Выберите ресторан 1–8.", "1–8 арасынан таңдаңыз.")
        page = max(1, int(view[2] or 1))
        opts = [
            x
            for x in bot.items.values()
            if x["restaurant"] == bot.names[index] and bot.ok(x, d)
        ]
        lines = [bot.names[index] + f" · {page}"]
        for x in opts[(page - 1) * 10 : page * 10]:
            lines.append(x["name"] + " · " + bot.cash(x["price_kzt"]))
        if page * 10 < len(opts):
            lines.append(t("Далее — меню ", "Келесі — мәзір ") + f"{index+1} {page+1}")
        if len(lines) == 1:
            lines.append(t("Нет позиций на этой странице.", "Бұл бетте тағам жоқ."))
        return "\n".join(lines) + resume()
    if p in ("меню", "покажи меню", "рестораны", "какие рестораны", "мазыр", "мазир"):
        return (
            "\n".join(f"{i}. {x}" for i, x in enumerate(bot.names, 1))
            + t(
                "\nНапример, «меню 1» или название блюда.",
                "\n«Мәзір 1» немесе тағам атауын жазыңыз.",
            )
            + resume()
        )

    code_match = re.search(r"(?:^| )([a-f0-9]{6,10})$", p)
    code = code_match[1].upper() if code_match else None
    q = p[: code_match.start()].strip() if code else p
    pay = q in ("оплатить", "оплатить заказ", "демо оплата", "толеу", "оплатить демо")
    cancel = q in ("отмени заказ", "отменить заказ", "бас тарту") and bool(code)
    # A stated payment method in delivery instructions is not a payment FAQ.
    faq_text = q
    if d.get("cart") and re.search(r"достав|привез|самовывоз", p) and "?" not in msg:
        faq_text = re.sub(
            r"\bоплата (?:через )?(?:каспи|kaspi|наличными|картой)\b", "", q
        )
    how = bool(
        re.search(
            r"как (?:мне )?(?:за него |его |за заказ )?(?:о?плат|оплач|аплат|заплат|рассчит|перевест)|куда (?:плат|оплат|перев)|оплата|способ\w* оплаты|ссылк\w* на оплат|счет на оплат|калай толе|толем калай|я оплатил|я заплатил|чем (?:можно )?оплат|можно (?:ли )?(?:картой|наличными|каспи|kaspi)",
            faq_text,
        )
    )
    status = bool(
        re.search(
            r"статус|статусым|статусс|статсу|статус заказа|статус заказ|где (?:мой |уже )?(?:заказ|курьер)|что с заказом|заказ принят|заказ готов|тапсырыс кайда|тапсырысым кайда|куйи|заказ кайда",
            q,
        )
    )
    eta = bool(
        re.search(
            "когда (?:привез|достав|будет|забр|готов)|сколько ждать|через сколько|во сколько привез|кашан кел|кашан дайын",
            q,
        )
    )
    if p in ("оплата при получении", "при получении") and d.get("step") == "payment":
        return bot.reply(d, "қолма-қол" if kk else "наличные", dt)
    if p in (
        "оплата при получении",
        "оплата картой",
        "оплата каспи",
        "оплата kaspi",
        "оплата наличными",
    ):
        return None
    if not (pay or cancel or how or status or eta):
        return None
    if not code and d.get("cart") and not status and not cancel:
        if (
            eta
            and d.get("step") == "address"
            and re.search(r"\b(?:тестовая|демо|сынак|demo) \d{1,3}\b", p)
            and not re.search(r"\b(?:не|если|или|отмена)\b", p)
        ):
            return None
        if eta:
            at = d.get("time") or d.get("proposed")
            return (
                t("План на ", "Жоспар ")
                + datetime.fromisoformat(at).strftime("%d.%m %H:%M")
                if at
                else t(
                    "Минимум 60 минут. Выберем время перед оплатой.",
                    "Кемінде 60 минут. Төлемге дейін уақытты таңдаймыз.",
                )
            ) + resume()
        return (
            payinfo(d, "new", kk)
            + t(
                " Наличные — при получении. Не отправляйте реквизиты.",
                " Қолма-қол — алғанда. Карта деректерін жібермеңіз.",
            )
            + resume()
        )
    query = "SELECT code,state,version,body FROM operations WHERE sid=? AND state NOT IN ('help','reviewed','verified')"
    row = sql(
        c,
        query + (" AND code=?" if code else " ORDER BY created DESC,code DESC LIMIT 1"),
        (sid, code) if code else (sid,),
    ).fetchone()
    if not row:
        if (
            code
            and sql(
                c, "SELECT 1 FROM history WHERE sid=? AND code=?", (sid, code)
            ).fetchone()
        ):
            return (
                t(
                    "Это архивный заказ. Этапы не записывались. Чек — «Заказ ",
                    "Бұл мұрағаттағы тапсырыс. Чек — «Тапсырыс ",
                )
                + code
                + "»."
            )
        if how and not code:
            return payinfo({}, "new", kk) + t(
                " Наличные — при получении.", " Қолма-қол — алғанда."
            )
        return (
            t(
                "Заказ с отслеживанием не найден. Напишите «Мои заказы».",
                "Тапсырыс табылмады. «Тапсырыстарым» деп жазыңыз.",
            )
            + resume()
        )
    key, state, version, body = row
    o = json.loads(body)
    target = (
        "paid"
        if pay and code and state == "waiting"
        else "cancelled" if cancel and state == "new" else None
    )
    if target and "?" not in msg:
        if (
            sql(
                c,
                "UPDATE operations SET state=?, version=version+1, updated=?,notice='' WHERE code=? AND sid=? AND version=?",
                (target, int(time.time()), key, sid, version),
            ).rowcount
            != 1
        ):
            return t(
                "Заказ изменился. Запросите статус.", "Күйі өзгерді. Қайта тексеріңіз."
            )
        state = target
    prefix = (
        t(
            "Отменить можно только до принятия. ",
            "Қабылдауға дейін ғана бас тартуға болады. ",
        )
        if cancel and not target and state != "cancelled"
        else ""
    )
    return prefix + message(o, state, kk) + resume()


class Move(BaseModel):
    version: int = Field(ge=0)
    state: str = Field(max_length=24)


class Price(BaseModel):
    price: int = Field(ge=1, le=10000000)
    available: bool


@contextmanager
def transaction():
    with closing(api.connect()) as c, c:
        api.scope(c)
        yield c


def auth(request: Request):
    token = os.getenv("ADMIN_TOKEN", "")
    if len(token) < 24:
        raise HTTPException(503, "Задайте ADMIN_TOKEN от 24 символов")
    if not hmac.compare_digest(
        request.headers.get("authorization", "").encode(), ("Bearer " + token).encode()
    ):
        raise HTTPException(401, "Проверьте ключ оператора")


def notify(contact, o, state):
    if not contact or os.getenv("WA_NOTIFICATIONS") != "1":
        return "Без уведомления"
    if api.vonage_missing():
        return "Проверьте Vonage"
    try:
        phone = cipher().decrypt(contact[0].encode(), ttl=86300).decode()
        with api.sandbox_lock:
            api.send_text(phone, message(o, state, o.get("kk")))
        return "Передано Vonage"
    except InvalidToken:
        return "Срок истёк"
    except Exception:
        return "Ошибка отправки"


def install(module):
    global api, sql
    api = module
    sql = api.sql
    app = api.app
    protected = [Depends(auth)]

    @app.get("/admin")
    def admin():
        return FileResponse(
            api.base / "admin.html",
            headers={
                "Cache-Control": "no-store",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            },
        )

    @app.get("/admin/orders", dependencies=protected)
    def orders():
        with transaction() as c:
            rows = sql(
                c,
                "SELECT code,state,version,body,created,notice,sid FROM operations ORDER BY created DESC,code DESC LIMIT 500",
            ).fetchall()
            old = sql(
                c,
                "SELECT h.code,h.sid,h.snapshot,h.stamp FROM history h WHERE NOT EXISTS (SELECT 1 FROM operations o WHERE o.code=h.code) ORDER BY h.stamp DESC LIMIT 500",
            ).fetchall()
        result = []
        for key, s, v, raw, ts, notice, sid in rows:
            item = json.loads(raw)
            result.append(
                dict(
                    item,
                    state=s,
                    version=v,
                    created=ts,
                    notice=notice,
                    label=labels[s][0],
                    actions={k: buttons[k] for k in actions(s, item)},
                    customer=sid[:12],
                )
            )
        for key, sid, raw, ts in old:
            item = json.loads(raw)
            result.append(
                dict(
                    id=key,
                    state="archive",
                    created=ts,
                    kind="order",
                    customer=sid[:12],
                    label="Архив",
                    actions={},
                    restaurant=item["restaurant"],
                    summary=item["receipt"],
                )
            )
        result.sort(key=lambda row: row["created"], reverse=True)
        return result[:500]

    @app.post("/admin/orders/{key}", dependencies=protected)
    def transition(key: str, move: Move):
        with transaction() as c:
            row = sql(
                c, "SELECT sid,state,body,version FROM operations WHERE code=?", (key,)
            ).fetchone()
            if not row:
                raise HTTPException(404, "Не найден")
            sid, state, raw, v = row
            o = json.loads(raw)
            if v != move.version or move.state not in actions(state, o):
                raise HTTPException(409, "Статус уже изменён. Обновите список.")
            if (
                sql(
                    c,
                    "UPDATE operations SET state=?,version=version+1,updated=?,notice=? WHERE code=? AND version=?",
                    (move.state, int(time.time()), "Обработка", key, v),
                ).rowcount
                != 1
            ):
                raise HTTPException(409)
            contact = sql(
                c,
                "SELECT recipient FROM contacts WHERE sid=? AND stamp>?",
                (sid, int(time.time()) - 86300),
            ).fetchone()
        result = notify(contact, o, move.state)
        with transaction() as c:
            sql(
                c,
                "UPDATE operations SET notice=? WHERE code=? AND version=?",
                (result, key, v + 1),
            )
        return {"notice": result}

    @app.get("/admin/menu", dependencies=protected)
    def dishes():
        with transaction() as c, catalog(c) as data:
            return [
                dict(
                    id=k,
                    name=x["name"],
                    restaurant=x["restaurant"],
                    price=x["price_kzt"],
                    available=x.get("available", True),
                )
                for k, x in data.items()
            ]

    @app.post("/admin/menu/{key}", dependencies=protected)
    def edit(key: str, change: Price):
        if key not in menu.items:
            raise HTTPException(404)
        with transaction() as c:
            sql(
                c,
                "INSERT INTO prices VALUES (?,?,?) ON CONFLICT(item) DO UPDATE SET price=excluded.price, available=excluded.available",
                (key, change.price, int(change.available)),
            )
        return {"ok": True}
