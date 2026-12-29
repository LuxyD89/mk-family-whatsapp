"""Deterministic, bounded extraction of *changes*, not arbitrary LLM commands.

Only explicit guest/budget wording may mutate quantities. Questions are previews.
No inference of a number from a drink name, price, old value or example.
"""

import re
from dataclasses import dataclass

NUMBERS = {
    "один": 1,
    "одна": 1,
    "одном": 1,
    "одного": 1,
    "одному": 1,
    "одной": 1,
    "одним": 1,
    "бир": 1,
    "два": 2,
    "пара": 2,
    "пару": 2,
    "две": 2,
    "двое": 2,
    "двоих": 2,
    "двух": 2,
    "еки": 2,
    "екеу": 2,
    "екеумиз": 2,
    "три": 3,
    "трое": 3,
    "троих": 3,
    "трех": 3,
    "уш": 3,
    "ушеу": 3,
    "ушеумиз": 3,
    "четыре": 4,
    "четверо": 4,
    "четверых": 4,
    "четырех": 4,
    "торт": 4,
    "тортеу": 4,
    "тортеумиз": 4,
    "пять": 5,
    "пятеро": 5,
    "пятерых": 5,
    "пяти": 5,
    "бес": 5,
    "бесеу": 5,
    "шесть": 6,
    "шестеро": 6,
    "шестерых": 6,
    "алты": 6,
    "семь": 7,
    "семеро": 7,
    "семерых": 7,
    "жети": 7,
    "восемь": 8,
    "восьмеро": 8,
    "восьмерых": 8,
    "сегиз": 8,
    "девять": 9,
    "девятеро": 9,
    "девятерых": 9,
    "тогыз": 9,
    "десять": 10,
    "десятеро": 10,
    "десятерых": 10,
    "он": 10,
    "восьми": 8,
    "семи": 7,
    "девяти": 9,
    "шести": 6,
    "четвером": 4,
    "вчетвером": 4,
    "впятером": 5,
    "вшестером": 6,
    "всемером": 7,
    "восьмером": 8,
    "вдевятером": 9,
    "вдесятером": 10,
    "девятерых": 9,
    "одиннадцать": 11,
    "двенадцать": 12,
    "тринадцать": 13,
    "четырнадцать": 14,
    "пятнадцать": 15,
    "ноль": 0,
    "нуль": 0,
    "нол": 0,
}
N = r"(?:\d{1,3}|" + "|".join(sorted(NUMBERS, key=len, reverse=True)) + r")"
PERSON = r"(?:человек\w*|чел\b|гост\w*|людей|друз\w*|взросл\w*|ересек\w*|друг\w*|адам\w*|киси\w*|персон\w*)"
GROUP = r"(?:нас|биз|гостей|людей|адам саны|конак саны)"
DELTA = r"(?:присоедин\w*|подойдет|прид[её]т|придут|подъед\w*|добав\w*|прибав\w*|зайдет|будет с нами|косыл\w*|келед\w*)"
LEAVE = r"(?:не\s+прид\w*|не\s+будет|не\s+будут|уш\w*|уех\w*|отпад\w*|отменил\w*|кет\w*|келмей\w*)"
MONEY = (
    r"(?:\d{1,8}(?:[.,]\d{1,2})?|"
    + "|".join(sorted(NUMBERS, key=len, reverse=True))
    + r")"
)
UNIT = r"(?:тысяч\w*|тыс\.?|мын\w*|[кk](?![а-яa-z]))"
MONEY_LABEL = (
    r"(?:новая сумма|новый лимит|бюджет\w*|лимит\w*|денег|деньги|акша|каражат|шек)"
)
BOTH = re.compile(
    r"оба вариант|обе корзин|два вариант|двух вариант|сравни|екеуин|еки нуска|екi нуска|салыстыр"
)
PREVIEW = re.compile(r"\b(?:если|допустим|представим|допустим что|егер)\b")


@dataclass(frozen=True)
class Change:
    guests: int | None = None
    budget: int | None = None
    ambiguous: bool = False
    both: bool = False
    preview: bool = False


def num(v):
    return int(v) if v.isdigit() else NUMBERS[v]


def money(v, unit):
    return int(
        (float(v.replace(",", ".")) if v[0].isdigit() else num(v))
        * (1000 if unit else 1)
    )


def parse(s, state):
    s = re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d{3}\b)", "", s)
    n, b = None, None
    # Strong final-count forms beat historical references.
    patterns = [
        rf"\b(?:теперь|сейчас|итого|в итоге|всего|на самом деле|оказалось|стало|енди)\s+(?:{GROUP}\s+)?({N})\b",
        rf"\b{GROUP}\s+(?:теперь|сейчас|стало|будет|в итоге|уже|енди)\s+({N})\b",
        rf"\b(?:количество|число)\s+(?:гостей|людей|человек)\s+(?:на|до|теперь)?\s*({N})\b",
        rf"\b(?:теперь|итого|в итоге)\s+({N})\s+{PERSON}",
        rf"\b(?:а|но)\s+{GROUP}\s+({N})\b",
        rf"\b{GROUP}\s+(?:было\s+)?{N}\s*[,;.]?\s*(?:а\s+)?(?:теперь|стало)\s+({N})\b",
        rf"\b(?:не\s+{N}\s*,?\s*а)\s+({N})\b",
    ]
    for pat in patterns:
        hits = [
            m
            for m in re.finditer(pat, s)
            if not re.match(
                r"\s*(?:тыс|мын|к\b|тенге|тг|₸|айран|напит|донер)", s[m.end() :]
            )
        ]
        if hits:
            n = num(hits[-1][1])
            break
    old = state.get("n")
    if n is None and isinstance(old, int):
        # Relative requests require evidence that the quantity is a person.
        for pat, sign in [
            (
                rf"\b(?:еще|ещё|тагы)\s+({N})\s*(?:{PERSON})?\s*(?:\w+\s+){{0,2}}?{DELTA}\b",
                1,
            ),
            (rf"\b{DELTA}\s+(?:еще|ещё|тагы)\s+({N})(?:\s+{PERSON})?\b", 1),
            (rf"\b(?:к нам|у нас)\s+(?:еще|ещё)\s+({N})\s+{PERSON}", 1),
            (
                rf"\b(?:плюс|добавился|добавились|прибавился|прибавились)\s+({N})\s+{PERSON}",
                1,
            ),
            (rf"\b({N})\s*(?:{PERSON}\s+)?{LEAVE}\b", -1),
            (rf"\b(?:минус)\s+({N})\s+{PERSON}", -1),
            (rf"\bна\s+({N})\s+{PERSON}\s+меньше", -1),
            (rf"\b(?:на)\s+({N})\s+{PERSON}\s+больше", 1),
            (rf"\b{GROUP}\s+на\s+({N})\s+больше", 1),
            (rf"\b{GROUP}\s+на\s+({N})\s+меньше", -1),
        ]:
            m = re.search(pat, s)
            if m and (sign == -1 or not re.search(r"\bне\s+" + DELTA, m[0])):
                n = old + sign * num(m[1])
                break
        if n is None and re.search(
            r"\b(?:нас|гостей|людей|биз)\s+(?:стало\s+)?(?:вдвое|в два раза)\s+больше\b",
            s,
        ):
            n = old * 2
    if n is None:
        hits = [
            m
            for m in re.finditer(
                rf"\b{GROUP}\s+({N})\b|\b(?:пересчитай|рассчитай|расчет|набор)\s+на\s+({N})\s+{PERSON}|\b({N})\s+адамга\b",
                s,
            )
            if not re.match(r"\s*(?:тыс|мын|к\b|тенге|тг|₸)", s[m.end() :])
        ]
        if hits:
            n = num(next(x for x in hits[-1].groups() if x is not None))
    if n is None and re.search(r"\b(?:нас|гостей|биз)\b", s):
        m = re.search(rf"\b(?:на|тагы)\s+({N})\s+{PERSON}\s+(больше|меньше)", s)
        if m and isinstance(old, int):
            n = old + (1 if m[2] == "больше" else -1) * num(m[1])
    # Ignore a past count when the new count has not been stated.
    uncertain = bool(
        n is None
        and re.search(
            r"\b(?:нас было|гостей было|нас будет больше|нас стало меньше|еще кто то|еще кто-то)\b",
            s,
        )
    )
    oldb = state.get("budget")
    # A limit "до" is absolute. "на" specifies a relative change.
    s = re.sub(
        rf"\b({MONEY_LABEL})\s+(?:тоже\s+)?(?:уменьш\w*|сократ\w*|сниз\w*|увелич\w*|подним\w*|поменя\w*|измени\w*|уреж\w*|сдела\w*)\s+(до|на)\s+",
        lambda m: m[1] + " до " if m[2] == "до" else m[0],
        s,
    )
    # Explicit increases/decreases in money, not replacement prices.
    delta = re.search(
        rf"\b(?:{MONEY_LABEL}\s+)?(?:увелич\w*|подним\w*|прибав\w*|добав\w*|сниз\w*|уменьш\w*|сократ\w*)\s+(?:{MONEY_LABEL}\s+)?на\s+({MONEY})\s*({UNIT})?(?:\s*(?:тенге|тг|₸))?\b",
        s,
    )
    if delta and isinstance(oldb, int) and re.search(MONEY_LABEL, s):
        b = oldb + (-1 if re.search("сниз|уменьш|сократ", delta[0]) else 1) * money(
            delta[1], delta[2]
        )
    elif m := re.search(
        rf"\b{MONEY_LABEL}\s+(?:тоже\s+|(?:сократил[аи]?сь|сократился|уменьшился|снизился|вырос|увеличился|урезали|снизили|сократили)\s+до\s+|теперь\s+|стал\w*\s+|будет\s+|до\s+|всего\s+|сейчас\s+|не\s+более\s+|[:=]\s*)*({MONEY})\s*({UNIT})?(?:\s*(?:тенге|тг|₸))?",
        s,
    ):
        # A bare word/digit needs monetary context; "бюджет 15к" is absolute.
        if not re.match(r"\s+(?:человек|гост|айран|напит)", s[m.end() :]):
            b = money(m[1], m[2])
    elif m := re.search(
        rf"\b(?:теперь|всего|на всех)\s+(?:есть\s+)?({MONEY})\s*({UNIT})?(?:\s*(?:тенге|тг|₸))\b",
        s,
    ):
        b = money(m[1], m[2])
    final_money = re.search(
        rf"\b(?:теперь|сейчас|а)\s+(?:{MONEY_LABEL}\s+)?({MONEY})\s*({UNIT})?(?:\s*(?:тенге|тг|₸)|(?=\s|$))",
        s,
    )
    if (
        final_money
        and re.search(MONEY_LABEL + r".{0,30}\bбыл", s)
        and (final_money[2] or re.search(r"тенге|тг|₸", final_money[0]))
    ):
        b = money(final_money[1], final_money[2])
    if re.search(
        r"\b(?:бюджет|лимит|денег|денег у нас)\s+(?:тот же|таким же|остал\w* прежн\w*|не измен\w*|не стало больше|без измен\w*)\b|больше денег не стало|бюджет остался прежним",
        s,
    ):
        b = None
    if n is not None and re.search(r"\b(?:не знаю|не уверен|или)\b", s):
        uncertain = True
    return Change(n, b, uncertain, bool(BOTH.search(s)), bool(PREVIEW.search(s)))
