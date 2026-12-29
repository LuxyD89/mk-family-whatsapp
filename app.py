import swap
import psycopg
import hashlib, hmac, os, secrets, json, sqlite3, time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode
from dotenv import load_dotenv
from fastapi import FastAPI, Request, HTTPException, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from twilio.request_validator import RequestValidator
from twilio.twiml.messaging_response import MessagingResponse
from bot import reply, now, names
import service, sys, intent_ai, bot, dialogue, order_plan
from copy import deepcopy

DB_ERRORS=(sqlite3.Error, psycopg.Error, ConnectionError)
DB_RETRY="Временная ошибка базы. Проверьте статус перед повтором заказа."

async def db_unavailable(request, exc):
    return JSONResponse({"detail":DB_RETRY}, status_code=503, headers={"Retry-After":"5"})
base = Path(__file__).resolve().parent
load_dotenv(base / ".env")
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
for error in DB_ERRORS:
    app.add_exception_handler(error,db_unavailable)
import re
from bot import words, detail, items
from datetime import datetime, timedelta

db = os.getenv("DATABASE_PATH", "orders.sqlite3")
pg = os.getenv("DATABASE_URL", "").strip()


def connect():
    if not pg:
        return sqlite3.connect(db, timeout=6)
    import psycopg

    return psycopg.connect(
        pg, connect_timeout=8, prepare_threshold=None, sslmode="require"
    )


def sql(c, query, params=()):
    return c.execute(query.replace("?", "%s") if pg else query, params)


schema = (
    "CREATE TABLE IF NOT EXISTS web_quota(day TEXT, bucket TEXT, used INTEGER NOT NULL, PRIMARY KEY(day,bucket))",
    "CREATE TABLE IF NOT EXISTS ai_usage(day TEXT PRIMARY KEY, used INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS chats(sid TEXT PRIMARY KEY, data TEXT, stamp BIGINT)",
    "CREATE TABLE IF NOT EXISTS inbox(code TEXT PRIMARY KEY, data TEXT, stamp BIGINT)",
    "CREATE TABLE IF NOT EXISTS seen(mid TEXT PRIMARY KEY, answer TEXT, stamp BIGINT)",
    "CREATE TABLE IF NOT EXISTS history(code TEXT PRIMARY KEY,sid TEXT NOT NULL, snapshot TEXT NOT NULL,stamp BIGINT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS history_user ON history(sid,stamp DESC)",
)


def scope(c):
    if pg:
        c.execute("SET LOCAL search_path TO mk_family")


with closing(connect()) as c, c:
    if pg:
        c.execute("CREATE SCHEMA IF NOT EXISTS mk_family")
        scope(c)
    for ddl in schema + service.DDL:
        c.execute(ddl)


def sent(key, save=False):
    with closing(connect()) as c, c:
        scope(c)
        if save:
            sql(
                c,
                "INSERT INTO seen VALUES (?,?,?) ON CONFLICT(mid) DO NOTHING",
                (key, "", int(time.time())),
            )
        else:
            return sql(c, "SELECT 1 FROM seen WHERE mid=?", (key,)).fetchone()


def conversation(c, sid, d, msg, dt):
    info = service.question(c, sid, d, msg, dt)
    if info is not None:
        return info
    p = words(msg)
    page = re.fullmatch(
        r"(?:история(?: заказов)?|мои заказы|покажи мои заказы|тапсырыстарым)(?: (\d{1,5}))?",
        p,
    )

    def t(ru, kk):
        return kk if d.get("kk") or "тапсырыстарым" in p else ru

    if page:
        n = max(1, int(page[1] or 1))
        rows = sql(
            c,
            "SELECT code,snapshot,stamp FROM history WHERE sid=? ORDER BY stamp DESC,code DESC LIMIT 6 OFFSET ?",
            (sid, (n - 1) * 5),
        ).fetchall()
        if not rows:
            return t("Здесь пока нет заказов.", "Тапсырыстар жоқ.")
        if d.get("ready"):
            d.pop("ready")
            d["step"] = "edit"
        out = [t("Ваши демо-заказы", "Сынақ тапсырыстарыңыз")]
        for code, raw, stamp in rows[:5]:
            h = json.loads(raw)
            date = datetime.fromtimestamp(stamp, dt.tzinfo)
            out.append(f'{date:%d.%m.%y} №{code} · {h["restaurant"]} · {h["total"]}')
        out.append(t("Открыть — «заказ №", "Ашу — «тапсырыс №") + rows[0][0] + "»")
        if len(rows) > 5:
            out.append(t("Далее — история ", "Келесі — тапсырыстарым ") + str(n + 1))
        return "\n".join(out)
    m = re.fullmatch(
        r"(заказ|тапсырыс|повтори заказ|повторить заказ|кайтала) ([a-f0-9]{6,10})", p
    )
    yesterday = p in (
        "повтори вчерашний заказ",
        "вчерашний заказ",
        "повторить вчерашний заказ",
    )
    if m or yesterday:
        if m:
            row = sql(
                c,
                "SELECT snapshot FROM history WHERE sid=? AND code=?",
                (sid, m[2].upper()),
            ).fetchone()
        else:
            end = dt.replace(hour=0, minute=0, second=0, microsecond=0)
            row = sql(
                c,
                "SELECT snapshot FROM history WHERE sid=? AND stamp>=? AND stamp<? ORDER BY stamp DESC LIMIT 1",
                (sid, int((end - timedelta(days=1)).timestamp()), int(end.timestamp())),
            ).fetchone()
        if not row:
            return t("Заказ не найден в вашей истории.", "Тапсырыс табылмады.")
        h = json.loads(row[0])
        if m and m[1] in ("заказ", "тапсырыс"):
            if d.get("ready"):
                d.pop("ready")
                d["step"] = "edit"
            return (
                h["receipt"]
                + "\n"
                + t("Повторить — «повтори заказ №", "Қайталау — «қайтала №")
                + m[2].upper()
                + "»"
            )
        if d.get("cart") or d.get("blocked"):
            return t(
                "Сначала завершите текущий заказ или напишите «заново».",
                "Алдымен «басынан» деп жазыңыз.",
            )
        if any(
            k not in items or not items[k].get("available", True)
            for k in h["order"]["cart"]
        ):
            return t("Меню изменилось, выберите блюда заново.", "Мәзір өзгерді.")
        trial = dict(d, last=h["order"])
        result = reply(trial, "как в прошлый раз", dt)
        if trial.get("cart"):
            trial["last"] = d.get("last", h["order"])
            d.update(trial)
        return result
    return reply(d, msg, dt)


@app.get("/health/ai")
def ai_health():
    day = now().date().isoformat()
    cap = intent_ai.limit()
    used = None
    try:
        with closing(connect()) as c, c:
            scope(c)
            row = sql(c, "SELECT used FROM ai_usage WHERE day=?", (day,)).fetchone()
            used = int(row[0]) if row else 0
    except Exception:
        pass
    return {
        "enabled": bool(intent_ai.limit()),
        "last_result": intent_ai.last_result,
        "last_http": intent_ai.last_http,
        "call_count": intent_ai.call_count,
        "provider": intent_ai.provider(),
        "channel": "vonage",
        "web_enabled": intent_ai.web_enabled(),
        "version": "5.8",
        "daily_limit": cap,
        "daily_used": used,
        "daily_remaining": max(0, cap - used) if used is not None else None,
        "quota_day": day,
        "last_skip": intent_ai.last_skip,
        "last_route": (
            "model"
            if intent_ai.last_skip == "none"
            else ("not_checked" if intent_ai.last_skip == "not_checked" else "local")
        ),
        "last_plan": intent_ai.last_plan,
        "cooldown_seconds": max(0, int(intent_ai.cooldown_until - time.monotonic())),
        "model": (
            (os.getenv("GROQ_MODEL") or "openai/gpt-oss-120b")
            if intent_ai.provider() == "groq"
            else (os.getenv("OPENAI_MODEL") or "gpt-6-luna")
        ),
    }


import group_order as groups
import party_menu, turns
import group_changes as changes


def prepare_hint(sid, mid, text):
    cap = intent_ai.limit()

    def skip(reason):
        intent_ai.last_skip = reason
        intent_ai.last_plan = "skipped"
        return None

    if len(text)>600 or turns.HEALTH.search(text) or turns.NEGATIVE.search(text):
        return skip("privacy_or_restricted")
    if not cap:
        return skip("disabled_or_missing_key")
    if time.monotonic() < intent_ai.cooldown_until:
        return skip("provider_cooldown")
    if bot.diet.excluded(bot.norm(text)) or bot.diet.MILD.search(bot.norm(text)):
        return skip("diet")
    if len(bot.restaurant_ids(text)) > 1:
        return skip("multiple_restaurants")
    if changes.invalid_items(text):
        return skip("invalid_quantity")
    if changes.initial_family(words(text)) or (
        changes.EACH.search(words(text))
        and re.search("бюджет|доставк|жеткиз|не прид|келмей", words(text))
    ):
        return skip("local_group")
    if bot.budget_expression(text):
        return skip("budget_expression")
    if bot.invalid_guests(text):
        return skip("invalid_guests")
    if groups.local(words(text)):
        return skip("local_preferences")
    if bot.asks_cost(words(text)):
        return skip("local_quote")
    compare = order_plan.comparing(words(text))
    if re.fullmatch(
        r"(?:первый|второй|биринши|екинши|1|2|да|нет|ага|ок|ия|жок|подходит|доставка|самовывоз|наличные|карта|каспи|kaspi)",
        words(text),
    ):
        return skip("simple_reply")
    if intent_ai.FOLLOW_PRIVATE.search(bot.norm(text)):
        return skip("privacy_or_restricted")
    if not (intent_ai.eligible(text) or intent_ai.follow_eligible(text)):
        return skip(intent_ai.skip_reason(text))
    try:
        with closing(connect()) as c, c:
            scope(c)
            if mid and sql(c, "SELECT 1 FROM seen WHERE mid=?", (mid,)).fetchone():
                return skip("duplicate")
            snapshot = sql(
                c, "SELECT data,stamp FROM chats WHERE sid=?", (sid,)
            ).fetchone()
            state = json.loads(snapshot[0]) if snapshot else {}
            if state.get("clarify_item") or state.get("cancel_target") or state.get("food_alert") or state.get("blocked") or dialogue.RISK.search(words(text)):
                return skip("operator_review")
            stage = None
            if state.get("cart"):
                stage = state.get("step", "edit")
                if not intent_ai.follow_eligible(text):
                    return skip(intent_ai.skip_reason(text))
                if stage not in {
                    "edit",
                    "offer",
                    "mode",
                    "zone",
                    "fee",
                    "limit",
                    "time",
                    "payment",
                    "confirm",
                    "address",
                }:
                    return skip("unknown_stage")
                # Keep sensitive checkout steps local, including free-form addresses.
                if stage in {"address", "payment", "confirm"}:
                    return skip("sensitive_stage")
            elif not intent_ai.eligible(text):
                return skip(intent_ai.skip_reason(text))
            if compare and stage not in ("address", "payment", "confirm"):
                stage = "comparison"
            context = intent_ai.safe_context(state) if stage else None
            if (
                stage
                and state.get("cart")
                and swap.requested(words(text))
                and intent_ai.provider() == "groq"
            ):
                stage = "replacement"
                with service.catalog(c):
                    context["menu"] = swap.catalog(state)
            elif (
                stage
                and not compare
                and state.get("cheap_option")
                and order_plan.relevant(words(text))
                and intent_ai.provider() == "groq"
            ):
                with service.catalog(c):
                    context["drinks"] = order_plan.catalog(state)
            if sid.startswith("web:") and cap>=5:
                # Reserve at least 20% for messaging channels even with cookie rotation.
                day=now().date().isoformat()
                sql(c,"DELETE FROM web_quota WHERE day<?",(day,))
                for bucket,quota in (("shared",max(1,cap*4//5)),(hashlib.sha256(sid.encode()).hexdigest(),max(2,cap//4))):
                    if not sql(c,"INSERT INTO web_quota(day,bucket,used) VALUES(?,?,1) ON CONFLICT(day,bucket) DO UPDATE SET used=web_quota.used+1 WHERE web_quota.used<? RETURNING used",(day,bucket,quota)).fetchone():
                        c.rollback()
                        return skip("web_limit")
            reserved = sql(
                c,
                "INSERT INTO ai_usage(day,used) VALUES(?,1) ON CONFLICT(day) DO UPDATE SET used=ai_usage.used+1 WHERE ai_usage.used<? RETURNING used",
                (now().date().isoformat(), cap),
            ).fetchone()
            if not reserved:
                c.rollback()
                return skip("daily_limit")
        intent_ai.last_skip = "none"
        return snapshot, intent_ai.infer(text, stage, context)
    except Exception as exc:
        print("MK_AI skipped", type(exc).__name__, flush=True)
        return skip("internal_error")


def with_history(c, sid, d, msg, dt, action=None):
    return turns.dispatch(_route,c,sid,d,msg,dt,action)

def _route(c, sid, d, msg, dt, action=None):
    p = words(msg)
    # Any unrelated turn, including an early validation return, expires consent.
    if d.get("swap_limit") and p not in dialogue.SWAP_ANSWERS:
        d.pop("swap_limit")
    if (
        not d.get("blocked")
        and not dialogue.RISK.search(p)
        and bot.budget_expression(msg)
    ):
        return dialogue.language(d)(
            "Напишите итоговую сумму на всех в тенге, например «бюджет 7000». Корзину и бюджет не менял.",
            "Жалпы соманы теңгемен жазыңыз, мысалы «бюджет 7000». Себет пен бюджет өзгерген жоқ.",
        )
    if (
        not d.get("blocked")
        and not dialogue.RISK.search(p)
        and (
            bot.invalid_guests(msg)
            or (d.get("step") == "ask" or d.get("party_size_pending"))
            and re.fullmatch(r"[-−]?\d+[.,/]\d+", msg.strip())
        )
    ):
        return bot.count_prompt(d.get("kk"))
    if (
        not d.get("blocked")
        and not dialogue.RISK.search(p)
        and changes.invalid_items(msg)
    ):
        return dialogue.language(d)(
            "Укажите целое количество порций от 1 до 50. Корзину не менял.",
            "Порция санын 1-ден 50-ге дейінгі бүтін санмен жазыңыз. Себет өзгерген жоқ.",
        )
    if (
        d.get("blocked")
        and p in ("продолжить", "жалгастыру", "продолжить заказ")
        and d.get("review_code")
    ):
        row = sql(
            c,
            "SELECT state,body FROM operations WHERE sid=? AND code=?",
            (sid, d["review_code"]),
        ).fetchone()
        t = dialogue.language(d)
        if (
            not row
            or row[0] != "verified"
            or json.loads(row[1]).get("cart") != d.get("cart")
        ):
            return t(
                "Проверка оператора ещё не подтверждена. Заказ приостановлен.",
                "Оператор тексеруді растаған жоқ. Тапсырыс тоқтатылды.",
            )
        if any(
            k not in items or not items[k].get("available", True) for k in d["cart"]
        ):
            return t(
                "Блюдо недоступно. Начните заново.", "Тағам жоқ. Басынан бастаңыз."
            )
        d.pop("blocked", None)
        d.pop("review_code", None)
        d["review_cart"] = d["cart"].copy()
        return dialogue.resume(
            d,
            dt,
            t(
                "Оператор отметил проверку состава. Проверьте корзину перед оформлением.\n",
                "Оператор құрамды тексерді. Себетті тексеріңіз.\n",
            )
            + dialogue.summary(d, dt),
        )
    t = dialogue.language(d)
    if not d.get("blocked") and not dialogue.RISK.search(p):
        if re.search(groups.FAKE, p):
            if not d.get("cart") and not re.search(groups.MEAT, p):
                preview = groups.alternatives(p, dt, t)
                if preview:
                    return preview
            return t(
                "Цены и блюда беру только из меню. Корзину не менял.",
                "Бағалар мен тағамдарды мәзірден ғана аламын. Себет өзгерген жоқ.",
            )
        if not d.get("review_cart") and not dialogue.GUARD.search(p):
            proposal = party_menu.route(d, msg, dt)
            if proposal is not None:
                return proposal
        if d.get("cart") and not d.get("review_cart") and not dialogue.GUARD.search(p):
            conflict = bot.restaurant_conflict(d, msg, dt, t)
            if conflict:
                return conflict
        follow = groups.followup(d, p, dt, t)
        if follow:
            return follow
        if (
            re.search(groups.MEAT, p)
            and not dialogue.GUARD.search(p)
            and not d.get("review_cart")
        ):
            return groups.review(d, p, dt, t)
    undo = re.fullmatch(
        r"(?:(?:я )?не просил менять корзину )?(?:верни(?:те)?|восстанови|вернуть) (?:мне )?(?:предыдущую корзину|прошлую корзину|предыдущий заказ|как было)|отмени последнее изменение|откат|алдынгы себетти кайтар|бурынгы себетти кайтар",
        p,
    )
    if undo and not d.get("blocked") and not d.get("review_cart"):
        prev = d.get("undo")
        t = lambda ru, kk: kk if d.get("kk") else ru
        if not prev:
            return (
                t(
                    "Нет сохранённой предыдущей корзины. Текущий заказ не менял.",
                    "Алдыңғы себет сақталмаған. Тапсырыс өзгерген жоқ.",
                )
                + " "
                + bot.prompt(d, t)
            )
        if any(
            k not in items or not bot.ok(items[k], prev) or not bot.ok(items[k], d)
            for k in prev["cart"]
        ):
            return t(
                "Не могу вернуть прежний набор. Проверьте наличие и ограничения.",
                "Бұрынғы жиынтықты қайтару мүмкін емес. Шектеулерді тексеріңіз.",
            )
        keep = {k: d[k] for k in ("kk", "last") if k in d}
        d.clear()
        d.update(prev, **keep, step="edit", offered=True)
        return t(
            "Вернул предыдущую корзину. Проверьте итог.\n",
            "Алдыңғы себет қалпына келді. Соманы тексеріңіз.\n",
        ) + bot.basket(d, "корзина", dt, t, lambda: None)
    old = deepcopy(
        {
            k: d[k]
            for k in (
                "cart",
                "r",
                "n",
                "budget",
                "q",
                "protein",
                "route",
                "mild",
                "hot",
                "avoid",
                "kids",
                "hearty",
                "children",
                "zone",
                "mode",
                "area_name",
                "exact",
            )
            if k in d
        }
    )
    reviewed = d.get("review_cart")
    reasons = d.get("reason", [])
    result = None
    if (
        not d.get("blocked")
        and not d.get("review_cart")
        and not dialogue.RISK.search(p)
        and not dialogue.GUARD.search(re.sub(r"\bбесплатно\b", "", p))
    ):
        if bot.diet.excluded(bot.norm(msg)) and not swap.requested(p):
            result = bot.reply(d, msg, dt)
        elif changes.initial_family(p) and not (
            d.get("cart")
            and (
                changes.ADD.search(p)
                or changes.CHANGE.search(p)
                or re.search("не прид|келмей", p)
            )
        ):
            trial = {
                k: deepcopy(d[k]) for k in ("last", "kk", "avoid", "mild") if k in d
            }
            result = bot.reply(trial, msg, dt)
            if trial.get("cart") or not d.get("cart") or trial.get("blocked"):
                d.clear()
                d.update(trial)
        elif d.get("cart") and not swap.requested(p):
            result = changes.apply(d, msg, dt, t, dialogue)
    if result is None:
        result = dialogue.fresh_recommendation(d, msg, dt)
    if result is None:
        result = dialogue.route(d, msg, dt, action)
    if (
        result is None
        and not d.get("cart")
        and swap.requested(p)
        and not dialogue.RISK.search(p)
    ):
        return dialogue.language(d)(
            "Корзина пуста. Сначала выберите блюда.",
            "Себет бос. Алдымен тағам таңдаңыз.",
        )
    if result is None:
        if (
            not d.get("cart")
            and (order_plan.comparing(p) or action == "compare")
            and not dialogue.GUARD.search(p)
            and not dialogue.RISK.search(p)
        ):
            d["want_compare"] = True
        result = conversation(c, sid, d, msg, dt)
        if (
            not old.get("cart")
            and d.get("cart")
            and d.get("step") in ("offer", "mode")
            and not any(
                d.get(k)
                for k in (
                    "blocked",
                    "ticket",
                    "event",
                    "exact",
                    "address",
                    "pay",
                    "time",
                )
            )
            and not dialogue.GUARD.search(p)
            and not dialogue.RISK.search(p)
            and (
                order_plan.comparing(p) or action == "compare" or d.get("want_compare")
            )
        ):
            d.pop("want_compare", None)
            result = dialogue.comparison(d, dt, initial=True)
    if reviewed and d.get("cart") and reviewed != d["cart"]:
        d["reason"] = reasons
        result = dialogue.recheck(d, dt)
    if (
        old.get("cart")
        and d.get("cart")
        and old["cart"] != d["cart"]
        and not d.get("blocked")
        and not d.get("event")
    ):
        d["undo"] = old
    return result


def text_needed(sid):
    with closing(connect()) as c, c:
        scope(c)
        row = sql(c, "SELECT data FROM chats WHERE sid=?", (sid,)).fetchone()
    return (
        "Мәтін жіберіңіз."
        if row and json.loads(row[0]).get("kk")
        else "Пришлите текст."
    )


def handle(sid, msg, mid=None, phone=None, hint=None, locale=None):
    stamp = int(time.time())
    with closing(connect()) as c, c:
        scope(c)
        if pg:
            sql(c, "SELECT pg_advisory_xact_lock(hashtextextended(?,0))", (sid,))
        else:
            c.execute("BEGIN IMMEDIATE")
        for table, days in (("inbox", 3), ("seen", 3), ("chats", 30)):
            sql(c, f"DELETE FROM {table} WHERE stamp<?", (stamp - days * 86400,))
        if mid:
            row = sql(c, "SELECT answer FROM seen WHERE mid=?", (mid,)).fetchone()
            if row:
                return row[0]
        row = sql(c, "SELECT data,stamp FROM chats WHERE sid=?", (sid,)).fetchone()
        d = json.loads(row[0]) if row else {}
        previous_review = d.get("review_code")
        if row and stamp - row[1] > 1800:
            if stamp - row[1] > 7 * 86400:
                d = {k: v for k, v in d.items() if k in ("last", "kk")}
            elif d.get("cart") and not d.get("blocked"):
                for k in (
                    "ready",
                    "time",
                    "proposed",
                    "address",
                    "pay",
                    "mode",
                    "zone",
                    "area_name",
                    "offer",
                    "approved",
                    "pending",
                    "swap_count",
                    "swap_limit",
                    "cheap_option",
                ):
                    d.pop(k, None)
                d.update(step="edit", offered=True)
        service.remember(c, sid, phone, stamp)
        with service.catalog(c):
            d["kk"] = bot.language(
                msg, d.get("kk", locale and locale.get("lang") == "kk") or False
            )
            action = None
            if turns.HEALTH.search(msg) or len(msg)>600:
                hint=None
            if hint and hint[0] == row and hint[1]:
                if d.get("cart"):
                    if "swap" in hint[1]:
                        local = swap.parse(d, msg)
                        if (
                            isinstance(local, swap.Swap)
                            and swap.Swap(**hint[1]["swap"], preview=local.preview)
                            == local
                        ):
                            action = hint[1]
                            intent_ai.last_plan = "matched_replacement"
                        else:
                            intent_ai.last_plan = "evidence_mismatch"
                    elif "actions" in hint[1]:
                        local = order_plan.parse(d, msg)
                        if (
                            isinstance(local, order_plan.Plan)
                            and local.actions() == hint[1]["actions"]
                        ):
                            action = hint[1]
                            intent_ai.last_plan = "matched_local"
                        else:
                            intent_ai.last_plan = "evidence_mismatch"
                    else:
                        action = hint[1].get("intent")
                else:
                    if hint[1].get("intent") == "compare":
                        action = "compare"
                    if "language" in hint[1]:
                        msg = intent_ai.enrich(msg, d, hint[1])
            if (
                hint
                and hint[0] != row
                and (swap.requested(words(msg)) or (hint[1] and "actions" in hint[1]))
            ):
                intent_ai.last_plan = "stale_context"
                answer = dialogue.language(d)(
                    "Корзина уже изменилась. Проверьте её и повторите запрос.",
                    "Себет өзгерді. Тексеріп, сұрауыңызды қайталаңыз.",
                )
            else:
                answer = with_history(c, sid, d, msg, now(), action)
            if locale is not None:
                locale["lang"] = "kk" if d.get("kk") else "ru"
        event = d.pop("event", None)
        if topic := d.pop("ticket", None):
            event = dict(
                id=secrets.token_hex(4),
                kind=topic,
                check=d.get("reason", []),
                cart=d.get("cart", {}),
                summary=(
                    "Связь с оператором" if topic == "support" else "Проверка состава"
                ),
                restaurant=names[d["r"]] if "r" in d else "",
            )
            if topic in ("check", "allergy") and d.get("cart"):
                d["review_code"] = event["id"]
                event["summary"] += (
                    "\n" + ", ".join(event["check"]) + "\n" + bot.detail(d["cart"])
                )
            if topic in ("allergy", "check") and not d.get("cart"):
                answer = answer.replace(
                    "После проверки напишите «продолжить».",
                    "Для другого заказа напишите «заново».",
                ).replace(
                    "Тексеруден кейін «жалғастыру» деп жазыңыз.",
                    "Жаңа тапсырыс үшін «басынан» деп жазыңыз.",
                )
            answer += "\n#" + event["id"]
        # Retire the old ticket in the same transaction as the replacement.
        # Incrementing version also rejects an operator's stale open form.
        if previous_review and previous_review != d.get("review_code") and not d.get("review_cart"):
            sql(c, "UPDATE operations SET state='reviewed',version=version+1,updated=? "
                   "WHERE sid=? AND code=? AND state IN ('help','verified')",
                (stamp, sid, previous_review))
        if event:
            service.record(c, sid, event, stamp, d.get("kk"))
            sql(
                c,
                "INSERT INTO inbox VALUES (?,?,?)",
                (event["id"], json.dumps(event, ensure_ascii=False), stamp),
            )
            if event["kind"] == "order":
                lines = event["summary"].splitlines()
                # Retain products and totals, never the demo address or payment details.
                history = dict(
                    order=d["last"],
                    restaurant=lines[0],
                    total=event["total_label"],
                    receipt=event["receipt"],
                )
                sql(
                    c,
                    "INSERT INTO history VALUES (?,?,?,?)",
                    (event["id"], sid, json.dumps(history, ensure_ascii=False), stamp),
                )
        sql(
            c,
            "INSERT INTO chats VALUES (?,?,?) ON CONFLICT(sid) DO UPDATE SET data=excluded.data, stamp=excluded.stamp",
            (sid, json.dumps(d), stamp),
        )
        if mid:
            sql(c, "INSERT INTO seen VALUES (?,?,?)", (mid, answer, stamp))
        return answer


@app.get("/")
def home():
    return FileResponse(
        base / "chat.html",
        headers={"Cache-Control": "no-store", "X-MK-Version": "5.8"},
    )


def twilio_configured():
    return all(
        os.getenv(k)
        for k in (
            "TWILIO_AUTH_TOKEN",
            "WEBHOOK_URL",
            "SESSION_SECRET",
            "SANDBOX_NUMBER",
        )
    )


@app.get("/health")
def health():
    status = {
        "storage": "postgresql" if pg else "sqlite",
        "twilio_configured": twilio_configured(),
    }
    try:
        with closing(connect()) as c, c:
            scope(c)
            if pg:
                c.execute("SET LOCAL statement_timeout = '3s'")
            c.execute(
                "SELECT chats.sid, inbox.code, seen.mid, history.snapshot "
                "FROM chats, inbox, seen, history, operations, contacts, prices WHERE 1=0"
            )
    except Exception:
        return JSONResponse(
            {**status, "ok": False, "database": "unavailable"},
            status_code=503,
            headers={"Cache-Control": "no-store"},
        )
    return JSONResponse(
        {**status, "ok": True, "database": "ready"},
        headers={"Cache-Control": "no-store"},
    )


class Input(BaseModel):
    message: str = Field(min_length=1, max_length=12000)


@app.post("/chat")
def web(b: Input, req: Request, res: Response):
    sid = req.cookies.get("mkbot", "")
    if len(sid) != 48 or not sid.isalnum():
        sid = secrets.token_hex(24)
    res.set_cookie(
        "mkbot", sid, httponly=True, samesite="strict", secure=req.url.scheme == "https"
    )
    locale = {"lang": req.headers.get("X-Chat-Language", "ru")}
    hint = (
        prepare_hint("web:" + sid, None, b.message) if intent_ai.web_enabled() else None
    )
    try:
        result = handle("web:" + sid, b.message, locale=locale, hint=hint)
    except DB_ERRORS:
        return JSONResponse({"answer":DB_RETRY,"lang":locale["lang"]},503,headers={"Retry-After":"5"})
    return {"answer": result, **locale}


@app.get("/chat/latest")
def latest(req: Request):
    sid=req.cookies.get("mkbot","")
    data={}
    if re.fullmatch("[a-f0-9]{48}",sid):
        with closing(connect()) as c, c:
            scope(c)
            row=sql(c,"SELECT code,state,version FROM operations WHERE sid=? AND state NOT IN ('help','reviewed','verified') ORDER BY created DESC,code DESC LIMIT 1",("web:"+sid,)).fetchone()
            if row and row[1] in service.labels:
                data=dict(code=row[0],version=row[2],labels=service.labels[row[1]])
    return JSONResponse(data,headers={"Cache-Control":"no-store"})

@app.get("/chat/saved")
def saved_cart(req: Request):
    sid = req.cookies.get("mkbot", "")
    saved = False
    if len(sid) == 48 and sid.isalnum():
        with closing(connect()) as c, c:
            scope(c)
            row = sql(
                c, "SELECT data,stamp FROM chats WHERE sid=?", ("web:" + sid,)
            ).fetchone()
            saved = bool(
                row
                and time.time() - row[1] <= 7 * 86400
                and json.loads(row[0]).get("cart")
            )
    return JSONResponse({"saved": saved}, headers={"Cache-Control": "no-store"})


@app.post("/whatsapp")
async def whatsapp(req: Request):
    if not twilio_configured():
        raise HTTPException(503, "Sandbox not configured")
    form = await req.form()
    if not RequestValidator(os.environ["TWILIO_AUTH_TOKEN"]).validate(
        os.environ["WEBHOOK_URL"], form, req.headers.get("X-Twilio-Signature", "")
    ):
        raise HTTPException(403)
    if (
        form.get("To") != "whatsapp:" + os.environ["SANDBOX_NUMBER"]
        or not str(form.get("From", "")).startswith("whatsapp:+")
        or not form.get("MessageSid")
    ):
        raise HTTPException(403)

    def digest(s):
        return hmac.new(
            os.environ["SESSION_SECRET"].encode(), s.encode(), hashlib.sha256
        ).hexdigest()

    result = MessagingResponse()
    if not form.get("Body"):
        answer = text_needed(digest(form["From"]))
    else:
        answer = handle(digest(form["From"]), form["Body"], digest(form["MessageSid"]))
    callback = os.environ["WEBHOOK_URL"].rstrip("/") + "/status"
    # Use the same URL for both Twilio callback conventions.
    result.message(answer, action=callback, status_callback=callback, method="POST")
    print("MK_WA reply_ready chars=%d" % len(answer), flush=True)
    return Response(str(result), media_type="application/xml")


@app.post("/whatsapp/status")
async def whatsapp_status(req: Request):
    """Log signed delivery events only. Never send another message from here."""
    if not twilio_configured():
        raise HTTPException(503, "Sandbox not configured")
    form = await req.form()
    url = os.environ["WEBHOOK_URL"].rstrip("/") + "/status"
    if not RequestValidator(os.environ["TWILIO_AUTH_TOKEN"]).validate(
        url, form, req.headers.get("X-Twilio-Signature", "")
    ):
        raise HTTPException(403)
    status = form.get("MessageStatus") or form.get("SmsStatus")
    if status not in {
        "accepted",
        "queued",
        "sending",
        "sent",
        "delivered",
        "read",
        "failed",
        "undelivered",
        "canceled",
    }:
        status = "unknown"
    error = str(form.get("ErrorCode") or "")
    if not (error.isascii() and error.isdigit() and len(error) <= 8):
        error = "-"
    print(f"MK_WA delivery={status} error={error}", flush=True)
    return Response("<Response/>", media_type="application/xml")


# Meta Cloud API test number. Keep setup tokens out of Uvicorn query logs.
import logging
import re
import requests
from starlette.concurrency import run_in_threadpool


class MetaQueryFilter(logging.Filter):
    def filter(self, record):
        return "/meta?" not in record.getMessage()


logging.getLogger("uvicorn.access").addFilter(MetaQueryFilter())


@app.get("/meta")
def verify_meta(req: Request):
    params = req.query_params
    key = os.getenv("META_VERIFY_TOKEN", "")
    if (
        not key
        or params.get("hub.mode") != "subscribe"
        or not hmac.compare_digest(
            params.get("hub.verify_token", "").encode(), key.encode()
        )
    ):
        raise HTTPException(403)
    return Response(params.get("hub.challenge", ""), media_type="text/plain")


def send_meta(message, phone_id, version):
    sender, mid = message.get("from", ""), message.get("id", "")
    if not re.fullmatch(r"[0-9]{6,16}", sender) or not mid:
        return

    def digest(value):
        return hmac.new(
            os.environ["SESSION_SECRET"].encode(),
            ("meta:" + value).encode(),
            hashlib.sha256,
        ).hexdigest()

    key = digest(mid)
    # Single service instance. Deduplicate completed deliveries and reuse cached replies.
    if sent("sent:" + key):
        return
    text = message.get("text", {}).get("body", "")
    answer = handle(digest(sender), text, key) if text else text_needed(digest(sender))
    try:
        r = requests.post(
            f"https://graph.facebook.com/{version}/{phone_id}/messages",
            headers={"Authorization": "Bearer " + os.environ["META_ACCESS_TOKEN"]},
            json={
                "messaging_product": "whatsapp",
                "to": sender,
                "type": "text",
                "text": {"body": answer},
            },
            timeout=8,
            allow_redirects=False,
        )
    except requests.RequestException:
        print("MK_META network_error", flush=True)
        raise HTTPException(502)
    if not 200 <= r.status_code < 300:
        try:
            code = int(r.json()["error"]["code"])
        except (KeyError, ValueError, TypeError):
            code = 0
        print(f"MK_META http={r.status_code} error={code}", flush=True)
        if r.status_code == 429 or r.status_code >= 500:
            raise HTTPException(502)
        return
    sent("sent:" + key, True)


import threading

meta_lock = threading.Lock()


def process_meta(payload, phone_id, version):
    with meta_lock:
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                v = change.get("value", {})
                if (
                    change.get("field") != "messages"
                    or str(v.get("metadata", {}).get("phone_number_id")) != phone_id
                ):
                    continue
                for event in v.get("statuses", []):
                    status = event.get("status")
                    if status in ("sent", "delivered", "read", "failed"):
                        code = (event.get("errors") or [{}])[0].get("code")
                        print(
                            f"MK_META delivery={status} error={code if isinstance(code,int) else '-'}",
                            flush=True,
                        )
                for message in v.get("messages", []):
                    send_meta(message, phone_id, version)


@app.post("/meta")
async def meta(req: Request):
    phone_id = os.getenv("META_PHONE_NUMBER_ID", "")
    version = os.getenv("META_GRAPH_VERSION", "")
    if not (
        re.fullmatch(r"[0-9]+", phone_id)
        and re.fullmatch(r"v[0-9]+\.[0-9]+", version)
        and all(
            os.getenv(k)
            for k in ["META_APP_SECRET", "META_ACCESS_TOKEN", "SESSION_SECRET"]
        )
    ):
        raise HTTPException(503)
    raw = await req.body()
    expected = (
        "sha256="
        + hmac.new(
            os.environ["META_APP_SECRET"].encode(), raw, hashlib.sha256
        ).hexdigest()
    )
    if not hmac.compare_digest(
        expected.encode(), req.headers.get("x-hub-signature-256", "").encode()
    ):
        raise HTTPException(403)
    payload = await req.json()
    if payload.get("object") == "whatsapp_business_account":
        await run_in_threadpool(process_meta, payload, phone_id, version)
    return {"ok": True}


# Vonage Messages API Sandbox only. No endpoint for arbitrary outbound messages.
class SandboxLogFilter(logging.Filter):
    def filter(self, record):
        return "/vonage/" not in record.getMessage()


logging.getLogger("uvicorn.access").addFilter(SandboxLogFilter())
sandbox_lock = threading.Lock()
sandbox_last = 0.0


def vonage_missing():
    keys = (
        "VONAGE_API_KEY",
        "VONAGE_API_SECRET",
        "VONAGE_WHATSAPP_FROM",
        "VONAGE_WEBHOOK_TOKEN",
        "SESSION_SECRET",
    )
    missing = [key for key in keys if not os.getenv(key, "").strip()]
    if not re.fullmatch(
        r"[A-Za-z0-9_-]{32,128}", os.getenv("VONAGE_WEBHOOK_TOKEN", "")
    ):
        missing.append("VONAGE_WEBHOOK_TOKEN")
    if not re.fullmatch(r"[1-9][0-9]{6,14}", os.getenv("VONAGE_WHATSAPP_FROM", "")):
        missing.append("VONAGE_WHATSAPP_FROM")
    return sorted(set(missing))


@app.get("/health/vonage")
def v_health():
    missing = vonage_missing()
    return {"configured": not missing, "missing_or_invalid": missing}


# Serialize messages from one phone while other chats can still use Vonage.
sender_locks = [threading.Lock() for _ in range(128)]


def v_send(data):
    with sender_locks[hash(str(data.get("from", ""))) % len(sender_locks)]:
        try:
            return _v_send(data)
        except DB_ERRORS:
            # Sender validation precedes all DB access. No confirmation on failed storage.
            return send_text(str(data["from"]), DB_RETRY)


def _v_send(data):
    global sandbox_last
    sender = str(data.get("from", ""))
    mid = data.get("message_uuid")
    source = os.environ["VONAGE_WHATSAPP_FROM"]
    if (
        data.get("channel") != "whatsapp"
        or str(data.get("to")) != source
        or sender == source
        or not re.fullmatch(r"[1-9][0-9]{6,14}", sender)
        or not isinstance(mid, str)
        or not 1 <= len(mid) <= 128
    ):
        print("MK_VONAGE ignored_inbound", flush=True)
        return

    def digest(value):
        return hmac.new(
            os.environ["SESSION_SECRET"].encode(),
            ("vonage:" + value).encode(),
            hashlib.sha256,
        ).hexdigest()

    key = digest(mid)
    text = data.get("text")
    hint = None
    if data.get("message_type") == "text" and isinstance(text, str):
        hint = prepare_hint(digest(sender), key, text)
    if sent("vs:" + key):
        return
    text = data.get("text")
    if (
        data.get("message_type") == "text"
        and isinstance(text, str)
        and text.strip()
    ):
        answer = handle(digest(sender), text, key, phone=sender, hint=hint)
    else:
        answer = text_needed(digest(sender))
    send_text(sender, answer)
    sent("vs:" + key, True)


def send_text(sender, answer):
    global sandbox_last
    source = os.environ["VONAGE_WHATSAPP_FROM"]
    with sandbox_lock:
        delay = sandbox_last + 1.05 - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        sandbox_last = time.monotonic()
    try:
        response = requests.post(
            "https://messages-sandbox.nexmo.com/v1/messages",
            auth=(
                os.environ["VONAGE_API_KEY"].strip(),
                os.environ["VONAGE_API_SECRET"].strip(),
            ),
            json={
                "from": source,
                "to": sender,
                "channel": "whatsapp",
                "message_type": "text",
                "text": answer,
            },
            timeout=6,
            allow_redirects=False,
        )
    except requests.RequestException:
        print("MK_VONAGE network_error", flush=True)
        raise HTTPException(502)
    print("MK_VONAGE outbound_http=%d" % response.status_code, flush=True)
    if not 200 <= response.status_code < 300:
        raise HTTPException(502)


@app.post("/vonage/{token}/{event}")
def v_hook(token: str, event: str, data: dict):
    if vonage_missing():
        raise HTTPException(503)
    if not secrets.compare_digest(
        token.encode(), os.environ["VONAGE_WEBHOOK_TOKEN"].encode()
    ):
        raise HTTPException(403)
    if event == "inbound":
        v_send(data)
    elif event == "status":
        status = data.get("status")
        if status in (
            "submitted",
            "delivered",
            "read",
            "rejected",
            "undeliverable",
            "failed",
        ):
            print("MK_VONAGE delivery=" + status, flush=True)
    else:
        raise HTTPException(404)
    return {"ok": True}


service.install(sys.modules[__name__])

if __name__ == "__main__":
    import sys

    if "queue" in sys.argv:
        with closing(connect()) as c, c:
            scope(c)
            for record, stamp in sql(
                c,
                "SELECT data,stamp FROM inbox WHERE stamp>? ORDER BY stamp DESC LIMIT 30",
                (time.time() - 259200,),
            ):
                o = json.loads(record)
                print(
                    o["id"],
                    o["kind"],
                    o["summary"],
                    o.get("check", ""),
                    o.get("cart", ""),
                    sep="\n",
                )
                print("---")
    elif "link" in sys.argv:
        num = os.environ["SANDBOX_NUMBER"].lstrip("+")
        code = os.environ["JOIN_CODE"].removeprefix("join ")
        if num.isdigit() and code:
            print(
                "https://wa.me/"
                + num
                + "?"
                + urlencode({"text": "join " + code}).replace("+", "%20")
            )
    else:
        import uvicorn

        uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False)
