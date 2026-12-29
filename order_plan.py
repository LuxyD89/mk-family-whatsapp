"""Selection + additions + summary. All mutations require explicit local evidence."""

import re
from dataclasses import dataclass
import bot
import context_plan as cp

CHOICE = r"(?:втор(?:ой|ую)|2 й|вариант 2|номер 2|экономн\w*|дешев\w*|бюджетн\w*|подешевле|екинши\w*|арзан\w*)"
FIRST = r"(?:первый|первую|1 й|вариант 1|исходный|обычный|текущий|биринши\w*)"
PICK = r"(?:выбер[иу]\w*|выбира\w*|беру|берем|бери|взять|возьм\w*|давай(?:те)?|оставь|замени(?:те)?|меняй|согласен на|ауыстыр\w*|таңда\w*|танда\w*|аламын|алайык|аламыз)"
ADD = r"(?:добавь(?:те)?|добавим|добавлю|добавить|докинь|положи|плюс|кос(?:шы|ыныз|айык)?|алып бер)"
EACH = r"(?:кажд\w*|всем|на человека|на гостя|по одному|по одной|ар адам\w*|барлыгына|бирден)"
EXCEPT = rf"(?:кроме|за исключением|без)\s+({cp.N})(?:\s+(?:человек\w*|гост\w*))?|({cp.N})\s+(?:человек\w* |гост\w* |адам\w* )?(?:вместо \w+ )?(?:ничего не надо|не надо|не нужен|не надо давать|не будет|без напитка|без айрана|не пьет|керек емес|ишпейди)"
SHOW = r"(?:покажи|посчитай|скажи|рассчитай|сколько|итого|итог|корсет|канша|есепте)"
N = cp.N
ALIASES = {
    "айран": r"айран(?:а|ов|у|ды)?",
    "кока кола": r"(?:кока )?кол[ауые]",
    "вода бонаква": r"вод[ауые]|бонакв[ау]|су",
    "сок пико": r"сок(?:а|ов|у)?(?: пико)?",
    "спрайт": r"спрайт(?:а|ов|у)?",
    "фанта": r"фант[ауые]",
    "морс ягодный": r"морс(?:а|ов|у)?",
}


def has(pattern, p):
    return bool(re.search(r"\b(?:" + pattern + r")\b", p))


def relevant(p):
    return (
        has(CHOICE + "|" + FIRST, p)
        and (
            has(PICK + "|" + ADD, p)
            or re.fullmatch(
                r"(?:второй|первый|екинши|биринши) (?:вариант|набор|нуска)", p
            )
        )
    ) or (
        has(r"замени(?:те)?(?: набор| вариант)?|ауыстыр\w*|да|ия|иа", p)
        and has(ADD, p)
        and has(r"набор|вариант|нуска|жиынтык|замени|ауыстыр", p)
    )


def catalog(d):
    if "r" not in d:
        return {}
    return {
        k: bot.words(x["name"])
        for k, x in bot.items.items()
        if x["restaurant"] == bot.names[d["r"]]
        and x["kind"] == "drink"
        and bot.ok(x, d)
    }


@dataclass(frozen=True)
class Plan:
    option: str
    additions: tuple
    preview: bool = False

    def actions(self):
        return (
            [{"type": "select", "value": self.option}]
            + [{"type": "add", "item": k, "quantity": n} for k, n in self.additions]
            + [{"type": "show"}]
        )


def checked_actions(obj):
    if not isinstance(obj, dict) or set(obj) != {"actions"}:
        return False
    a = obj["actions"]
    if not isinstance(a, list) or not 2 <= len(a) <= 7:
        return False
    if a[0] not in (
        {"type": "select", "value": "current"},
        {"type": "select", "value": "economy"},
    ) or a[-1] != {"type": "show"}:
        return False
    for x in a[1:-1]:
        if (
            not isinstance(x, dict)
            or set(x) != {"type", "item", "quantity"}
            or x["type"] != "add"
        ):
            return False
        if (
            not isinstance(x["item"], str)
            or x["item"] not in bot.items
            or type(x["quantity"]) is not int
            or not 1 <= x["quantity"] <= 50
        ):
            return False
    return True


def parse(d, msg):
    p = bot.words(msg)
    if not relevant(p):
        return None
    ambiguous = has(
        r"или|либо|не меняй|не заменяй|не бери|не надо менять|не выбирай|не добавляй|не второй|не первый|отмена|передумал|коспа|емес|убер\w*|удал\w*|минус|подтверж\w*|оплат\w*|достав\w*|самовывоз|скид\w*|подтверд\w*|бесплат\w*|без лука|без мол\w*",
        p,
    )
    if ambiguous or ("❌" in msg or "👎" in msg):
        return "clarify"
    first = has(FIRST, p)
    second = has(CHOICE, p)
    if first and second:
        return "clarify"
    if not first and not second and d.get("pending", {}).get("reason") != "cheap":
        return "missing"
    if not d.get("cheap_option"):
        return "missing"
    # Questions about the resulting total are compatible with an imperative.
    preview = has(
        r"если|егер|можно ли|что будет|сколько будет стоить|сколько бы|а можно|пока только|просто посчитай",
        p,
    ) or ("?" in msg and not has(r"сколько|канша", p))
    if (
        not has(PICK, p)
        and has(ADD, p)
        and not re.match(
            r"(?:первый|второй|екинши|биринши) (?:набор|вариант|нуска)\b", p
        )
    ):
        return "clarify"
    # Require full consumption of requested products. A second unknown item
    # must not cause a partially applied basket.
    p = re.sub(
        r"\b(?:пожалуйста|рахмет|пж|еще|лучше|тот|который ты предлагал|сразу)\b", " ", p
    )
    p = " ".join(p.split())
    exc = list(re.finditer(r"\b(?:" + EXCEPT + r")\b", p))
    excluded = 0
    if exc:
        if len(exc) != 1 or not has(EACH, p):
            return "clarify"
        excluded = cp.num(next(v for v in exc[0].groups() if v is not None))
        p = p[: exc[0].start()] + " " + p[exc[0].end() :]
    if has(
        r"не|нет|без|кроме|вместо|но одному|исключ\w*|жок",
        re.sub(r"^нет лучше |^нет (?=возьми|давай|выбери|берем)", "", p),
    ):
        return "clarify"
    summary = re.search(r"\b(?:и |а )?" + SHOW + r"\b.*$", p)
    if summary:
        rest = summary[0]
        if has(
            ADD
            + "|"
            + PICK
            + r"|также|затем|потом|замен\w*|хочу|дайте|еще|напит\w*|айран\w*|колу|сок\w*|вод[ау]",
            rest,
        ) or re.search(r"\d", rest):
            return "clarify"
        p = p[: summary.start()].strip()
    p = re.sub(r"\s+(?:но|а|и)$", "", p)
    add = re.search(r"\b" + ADD + r"\b", p)
    tail = ""
    if add:
        prefix = p[: add.start()]
        tail = p[add.end() :].strip()
        if not tail:  # Kazakh: «Екінші нұсқаны таңда, төрт айран қос»
            split = re.split(r"\b" + PICK + r"\b", prefix)
            if len(split) < 2:
                return "clarify"
            tail = split[-1].strip()
            prefix = prefix[: prefix.rfind(tail)] if tail else prefix
        if not tail:
            return "clarify"
    else:
        prefix = p
    prefix = re.sub(
        r"\b(?:"
        + FIRST
        + "|"
        + CHOICE
        + "|"
        + PICK
        + r"|набор\w*|вариант\w*|нуска\w*|жиынтык\w*|да|нет|ок|ага|конечно|и|а|иа|ия|на|его|мне|этот|предложенный|пожалуй|тогда|хорошо|мы|я|нам|все же|если|егер|можно ли|можно|давайте)\b",
        " ",
        prefix,
    )
    if prefix.strip():
        return "clarify"
    additions = []
    if tail:
        pool = catalog(d)
        parts = re.split(r"\s+(?:и|плюс|жане)\s+(?:(?:" + ADD + r")\s+)?", tail)
        if len(parts) > 5 or (len(parts) > 1 and excluded):
            return "clarify"
        for part in parts:
            part = " ".join(part.split())
            each = has(EACH, part)
            if excluded and not each:
                return "clarify"
            part = re.sub(
                r"\b(?:"
                + EACH
                + r"|по|шт|штук\w*|дана|из нас|гостю|человеку|человека)\b",
                " ",
                part,
            )
            part = " ".join(part.split())
            m = re.fullmatch(r"(?:(?P<n>" + N + r") )?(?P<name>[а-яa-z0-9 ]+)", part)
            if not m:
                return "clarify"
            name = m["name"]
            matches = [
                k
                for k, v in pool.items()
                if name == v or re.fullmatch(ALIASES.get(v, r"(?!)"), name)
            ]
            if len(matches) != 1:
                return "drink"
            count = cp.num(m["n"]) if m["n"] else 1
            if each:
                count *= d["n"] - excluded
            if not 1 <= count <= 50:
                return "quantity"
            additions.append((matches[0], count))
    return Plan("current" if first else "economy", tuple(additions), preview)


COMPARE = re.compile(
    r"\b(?:сравн\w*|сопостав\w*|разниц\w*|чем отлич\w*|оба набора|обе корзины|(?:два|2|оба|пару|две)\s+(?:разн\w* )?(?:вариант\w*|набор\w*|комбо|альтернатив\w*)|салыстыр\w*|айырмашылы\w*|(?:еки|2) (?:турли )?(?:нуска\w*|жиынтык\w*)|екеуин)\b"
)
READ_ONLY = re.compile(
    r"\b(?:не меняй|не изменяй|не трогай|не заменяй|без изменения|только покажи|пока просто|озгертпе\w*|тиспе\w*)\b"
)


def comparing(p):
    if re.search(r"\b(?:не сравнивай|салыстырма\w*)\b", p):
        return False
    return bool(
        COMPARE.search(p)
        or (READ_ONLY.search(p) and re.search(r"дешев|экономн|арзан|подешевле", p))
        or re.search(r"разнообраз\w* .*(?:бюджетн|экономн|дешев)", p)
    )


def selection(d, p):
    if not d.get("cheap_option") or not d.get("pending", {}).get("choose"):
        return None
    match = re.fullmatch(
        r"(?:(?:давай|выбираю|беру|берем|возьми|оставь|мне|хочу) )?(?:вариант |набор |нуска )?(1|2|первый|второй|биринши|екинши|экономный|разнообразный|арзан)(?: вариант| набор| нуска| нусканы| аламын| танда)?",
        p,
    )
    if match:
        return Plan(
            (
                "current"
                if match[1] in ("1", "первый", "биринши", "разнообразный")
                else "economy"
            ),
            (),
        )
