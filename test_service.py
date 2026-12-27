from datetime import datetime
from fastapi.testclient import TestClient
from unittest.mock import Mock
import pytest, secrets, app, service, sqlite3


@pytest.fixture
def system(monkeypatch, tmp_path):
    db = str(tmp_path / "orders.db")
    with sqlite3.connect(db) as c:
        for query in app.schema + service.DDL:
            c.execute(query)
    monkeypatch.setattr(app, "db", db)
    monkeypatch.setattr(app, "now", lambda: datetime(2026, 12, 27, 13, 12))
    token = secrets.token_hex(26)
    monkeypatch.setenv("ADMIN_TOKEN", token)
    client = TestClient(app.app, headers={"Authorization": "Bearer " + token})
    return client


def place(pay="kaspi", mode="доставка", uid="u", phone=None):
    msgs = ["плов", "нет", mode]
    if mode == "доставка":
        msgs += ["город", "Тестовая 7"]
    for m in msgs + ["подходит", pay, "патверждаю"]:
        answer = app.handle(uid, m, phone=phone)
    assert "Демо-заказ №" in answer, answer
    return answer.split("№")[1].split()[0]


def move(client, key, v, s, expected=200):
    response = client.post("/admin/orders/" + key, json={"version": v, "state": s})
    assert response.status_code == expected, response.text
    return response.json()


@pytest.mark.parametrize("pay", ["карта", "kaspi"])
def test_flow(system, pay):
    key = place(pay)
    assert "не найден" in app.handle("other", "где мой заказ " + key)
    assert "Ожидает" in app.handle("u", "как оплатить?")
    move(system, key, 0, "paid", 409)
    move(system, key, 0, "waiting")
    move(system, key, 0, "rejected", 409)
    assert "Оплатить " + key in app.handle("u", "а как оплатить?")
    assert "ждём" in app.handle("u", "я оплатил")
    assert "не найден" in app.handle("other", "оплатить " + key)
    assert "ждём" in app.handle("u", "оплатить " + key + "?")
    for _ in range(2):
        assert "подтверждена" in app.handle("u", "оплатить " + key)
    move(system, key, 2, "cooking")
    assert "Готовится" in app.handle("u", "когда привезут?")
    move(system, key, 3, "courier")
    move(system, key, 4, "done")
    assert "выполнен" in app.handle("u", "статус")
    assert "Плов" in app.handle("u", "заказ №" + key)
    assert "Плов" in app.handle("u", "повтори заказ №" + key)


def test_operator(system):
    anon = TestClient(app.app)
    assert anon.get("/admin/orders").status_code == 401
    assert anon.get("/admin/menu").status_code == 401
    assert len(system.get("/admin/menu").json()) > 700
    k = place("наличные", "самовывоз")
    move(system, k, 0, "waiting", 409)
    for v, s in enumerate(["accepted", "cooking", "ready", "done"]):
        move(system, k, v, s)
    assert "кассе" not in app.handle("u", "статус")
    app.handle("u", "позови оператора")
    row = next(x for x in system.get("/admin/orders").json() if x["state"] == "help")
    move(system, row["id"], 0, "reviewed")


def test_abort(system):
    k = place()
    assert "Отменён" in app.handle("u", "отмени заказ " + k)
    move(system, k, 1, "waiting", 409)
    k = place()
    move(system, k, 0, "rejected")
    assert "отклонил" in app.handle("u", "статус " + k)


def test_price(system):
    for word in ["плов", "нет", "самовывоз", "да", "касPI", "карта"]:
        app.handle("u", word)
    url = "/admin/menu/MK302"
    assert system.post(url, json={"price": 4200, "available": True}).status_code == 200
    assert "4 200" in app.handle("u", "да")
    assert not system.get("/admin/orders").json()
    assert system.post(url, json={"price": 4200, "available": False}).status_code == 200
    assert "недоступно" in app.handle("u", "да")
    assert not system.get("/admin/orders").json()


def test_questions(system):
    for m in ["плов", "нет", "самовывоз", "да"]:
        app.handle("u", m)
    for q in [
        "а как оплатить?",
        "когда будет готов?",
        "меню",
        "что с заказом?",
        "доставка бесплатная?",
    ]:
        assert "Kaspi" in app.handle("u", q)
    assert "DEMO" in app.handle("u", "касип")
    assert "Демо-заказ" in app.handle("u", "патверждаю")


def test_notification(system, monkeypatch):
    monkeypatch.setenv("WA_NOTIFICATIONS", "1")
    monkeypatch.setenv("SESSION_SECRET", secrets.token_hex())
    monkeypatch.setattr(app, "vonage_missing", lambda: [])
    mock = Mock()
    monkeypatch.setattr(app, "send_text", mock)
    phone = "10000000001"
    k = place(phone=phone)
    assert phone not in open(app.db, "rb").read().decode(errors="ignore")
    move(system, k, 0, "waiting")
    assert mock.call_args.args[0] == phone and "Оплатить " + k in mock.call_args.args[1]
    move(system, k, 0, "waiting", 409)
    assert mock.call_count == 1
    with sqlite3.connect(app.db) as c:
        c.execute("UPDATE contacts SET stamp=1")
    move(system, k, 1, "rejected")
    assert mock.call_count == 1


def test_old_orders(system):
    import json

    with sqlite3.connect(app.db) as c:
        c.execute(
            "INSERT INTO history VALUES(?,?,?,?)",
            ("94AD0B", "u", json.dumps({"restaurant": "Test", "receipt": "old"}), 100),
        )
    row = system.get("/admin/orders").json()[0]
    assert row["state"] == "archive" and row["actions"] == {}
    assert "архивный" in app.handle("u", "статус 94AD0B")
    move(system, "94AD0B", 0, "waiting", 404)


def test_kz(system):
    k = place()
    move(system, k, 0, "waiting")
    assert "Төлеу" in app.handle("u", "Қалай төлеймін?")
    assert "расталды" in app.handle("u", "Төлеу " + k)
    assert "Taksim" in app.handle("u", "мәзір 1")
