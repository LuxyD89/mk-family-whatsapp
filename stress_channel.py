"""WhatsApp adapter -> SQLite -> order. No real recipients or API traffic."""

from itertools import product
import json
import sqlite3
import pytest
import app
from test_chain import START, ADDRESS
from test_v47 import chat


@pytest.mark.parametrize(
    "n,pick,area", list(product(range(5, 51), [1, 2], ["Нур-Сити", "Келешек"]))
)
def test_incoming_order(chat, monkeypatch, n, pick, area):
    monkeypatch.setenv("SESSION_SECRET", "test" * 12)
    monkeypatch.setenv("VONAGE_WHATSAPP_FROM", "15550000001")
    outputs = []
    monkeypatch.setattr(
        app, "send_text", lambda phone, text: outputs.append((phone, text))
    )
    guest = "15550000002"
    choice = "первый" if pick == 1 else "второй"
    edit = f"Беру {choice} вариант. Нас теперь {n}, бюджет {4200*n} тенге. Добавь каждому по соку Пико, кроме одного. Доставка в {area}."
    expected = (
        (3190 * ((n + 2) // 3) + 2790 * ((n + 1) // 3) + 2990 * (n // 3))
        if pick == 1
        else 1790 * n
    )
    expected += (n - 1) * 590
    fee = 600 if expected < 15000 else 0
    for index, msg in enumerate([START, edit, ADDRESS, "Время подходит", "Да"]):
        event = dict(
            channel="whatsapp",
            message_type="text",
            text=msg,
            message_uuid=str(index),
            to="15550000001",
            **{"from": guest},
        )
        app.v_send(event)
        app.v_send(event)
        assert len(outputs) == index + 1 and outputs[-1][0] == guest
    assert "60 минут" in outputs[2][1] and "Kaspi" in outputs[3][1], outputs[-3:]
    with sqlite3.connect(app.db) as c:
        rows = c.execute("select body from operations").fetchall()
        assert len(rows) == 1, outputs[-2:]
        body = json.loads(rows[0][0])
        assert (
            body["cart"]["MK095"] == n - 1 and sum(body["cart"].values()) == 2 * n - 1
        )
        assert body["fee"] == fee and body["amount"] == expected + fee
        assert (
            area in body["summary"]
            and "Kaspi" in body["summary"]
            and "Тестовая 7" in body["summary"]
        )
