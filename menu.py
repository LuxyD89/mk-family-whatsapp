import os
from pathlib import Path
import csv, json, re
from datetime import datetime
from zoneinfo import ZoneInfo
from rapidfuzz import fuzz

root = Path(__file__).resolve().parent
base = root / "data/raw/MK_Family_menu_database"
data = json.loads(base.with_suffix(".json").read_text("utf8"))
restaurants = data["restaurants"]
delivery = data["delivery"]
items = {x["id"]: x for x in data["menu"]}
patterns = dict(
    chicken="куриц|курин|чикен|цыпл|chicken|тауық|крылыш|наггет",
    beef="говяд|теляти|теляч|beef|сиыр",
    lamb="баран|ягн[её]н|lamb|қой ет",
    fish="рыб|лосос|семг|сёмг|судак|тунец|тунц|балық|fish|форел",
    seafood="морепрод|кревет|кальмар|мидии|seafood",
    pork="свин|шошқа|pork",
    horse="конин|жылқы ет",
    vegetarian="вегетариан|веган|vegetarian",
)
tags = [*patterns, "mixed", "unknown"]


def proteins(s):
    return [k for k, p in patterns.items() if re.search(p, s.lower())]


def clean(x):
    name = x["name"].lower()
    desc = (x["composition"] + " " + x["description"]).lower()
    a, b = proteins(name), proteins(desc)
    conflict = x["id"] in ["MK009", "MK194"] or bool(a and b and set(a).isdisjoint(b))
    ps = sorted(set(a + b))
    tag = "unknown" if conflict or not ps else ps[0] if len(ps) == 1 else "mixed"
    x.update(
        tag=tag,
        proteins=ps,
        review=conflict,
        confidence="low" if tag == "unknown" else "high" if a == b else "medium",
    )
    x["text"] = " ".join([name, desc, x["category"].lower()])
    x["kind"] = (
        "drink"
        if re.search("напит|чай$|лимонад", x["category"].lower())
        and x["category"] != "Сладости к чаю"
        else "dessert"
        if re.search("десерт|пахлав|сладост", x["category"].lower())
        else "side"
        if re.search("соус|гарнир|хлеб|снеки|закуск|выпечк", x["category"].lower())
        else "main"
    )


for x in items.values():
    clean(x)


def audit():
    import openpyxl

    rows = list(csv.DictReader(base.with_suffix(".csv").open(encoding="utf-8-sig")))
    book = openpyxl.load_workbook(base.with_suffix(".xlsx"), read_only=True)
    vals = book["menu"].values
    keys = next(vals)
    excel = [dict(zip(keys, row)) for row in vals]

    def diff(rows):
        return [
            r["id"]
            for r in rows
            if any(
                str(r[k] or "") != str(items[r["id"]][k] or "")
                for k in (
                    "name",
                    "restaurant",
                    "price_kzt",
                    "category",
                    "description",
                    "composition",
                    "spiciness",
                )
            )
        ]

    changes = {
        k: x["tag"]
        for k, x in items.items()
        if (proteins(x["main_protein_auto"]) or ["unknown"])[0] != x["tag"]
    }
    report = dict(
        count=len(items),
        csv_count=len(rows),
        xlsx_count=len(excel),
        csv_diff=diff(rows),
        xlsx_diff=diff(excel),
        changed=len(changes),
        changes=changes,
        review=[k for k, x in items.items() if x["review"]],
        missing_description=sum(not x["description"] for x in items.values()),
        unknown_protein=sum(x["tag"] == "unknown" for x in items.values()),
        missing_ingredient_info=sum(
            not (x["description"] or x["composition"]) for x in items.values()
        ),
    )
    for path, obj in [
        ("reports/data_quality_report", report),
        ("processed/menu", list(items.values())),
    ]:
        (root / f"data/{path}.json").write_text(
            json.dumps(obj, ensure_ascii=False, indent=2), "utf8"
        )
    print(
        {k: v for k, v in report.items() if not isinstance(v, (dict, list))},
        len(report["review"]),
        len(report["csv_diff"]),
        len(report["xlsx_diff"]),
    )


def clock():
    if os.getenv("DEMO_NOON") == "1":
        return 12 * 60
    d = datetime.now(ZoneInfo("Asia/Aqtobe"))
    return d.hour * 60 + d.minute


def minutes(s):
    h, m = map(int, s.split(":"))
    return h * 60 + m


def left(b, t):
    a, z = map(minutes, [b["opens"], b["closes"]])
    if z <= a:
        z += 1440
        if t < a:
            t += 1440
    return max(0, z - t) if t >= a else 0


def places(t):
    return [
        dict(
            r,
            id=i,
            remaining=max(left(b, t) for b in r["branches"]),
            branches=[dict(b, open=bool(left(b, t))) for b in r["branches"]],
        )
        for i, r in enumerate(restaurants)
    ]


def matches(x, q):
    q = q.lower().strip()
    return (
        q in x["text"]
        or bool(set(proteins(q)) & set(x["proteins"]))
        or any(fuzz.ratio(q, w) >= 78 for w in x["text"].split() if len(q) > 3)
    )


def quote(total, zone, t):
    cap = {
        "city": delivery["free_from_city_kzt"],
        "suburb": delivery["free_from_suburb_kzt"],
        "pickup": 0,
    }[zone]
    fee = delivery["courier_from_kzt"] if 0 < total < cap else 0
    return dict(
        subtotal=total,
        fee=fee,
        total=total + fee,
        gap=max(0, cap - total),
        available=zone == "pickup" or left(delivery, t) >= delivery["min_minutes"],
    )


if __name__ == "__main__":
    audit()
