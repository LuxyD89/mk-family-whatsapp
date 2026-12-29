"""Offline SQLite integration tests with fixed expectations from the bundled menu."""
from contextlib import closing
from datetime import datetime
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch


class CartTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        path = directory + "/orders.sqlite"
        self.enterContext(patch.dict("os.environ", {
            "DATABASE_URL": "", "DATABASE_PATH": path, "AI_DAILY_LIMIT": "0",
            "WA_NOTIFICATIONS": "0", "GROQ_API_KEY": "", "OPENAI_API_KEY": "",
        }))
        import app
        self.enterContext(patch.multiple(
            app, pg="", db=path, now=lambda: datetime(2026, 12, 27, 13, 10)
        ))
        self.send = lambda msg, mid=None: app.handle("local", msg, mid)
        self.db = self.enterContext(closing(sqlite3.connect(path)))
        for ddl in app.schema + app.service.DDL:
            self.db.execute(ddl)

    def state(self):
        return json.loads(self.db.execute("SELECT data FROM chats").fetchone()[0])

    def orders(self):
        return [json.loads(row[0]) for row in self.db.execute(
            "SELECT body FROM operations WHERE state='new'"
        )]

    def verify(self, code):
        with self.db:
            changed = self.db.execute(
                "UPDATE operations SET state='verified',version=version+1 "
                "WHERE code=? AND state='help'", (code,)
            )
            self.assertEqual(changed.rowcount, 1)

    def test_single_count(self):
        self.send("4 плова")
        self.assertEqual(self.state()["cart"], {"MK302": 4})
        self.assertEqual(self.orders(), [])

    def test_spoken_list(self):
        self.send("Нас 4, два плова и два лагмана, пожалуйста")
        self.assertEqual(self.state()["cart"], {"MK302": 2, "MK279": 2})

    def test_long(self):
        self.send("Здравствуйте! " * 60 + "Дайте 2 плова и 2 лагмана")
        self.assertEqual(self.state()["cart"], {"MK302": 2, "MK279": 2})
        self.send("плов " * 150 + "allergic to milk")
        self.assertTrue(self.state()["blocked"])
        self.assertIn("молоко", self.state()["reason"])
        self.assertFalse(self.orders())

    def test_numeric_selection(self):
        self.send("Нас 5, бюджет 25000, предложи два варианта")
        self.send("2 и добавь 2 айрана")
        self.assertEqual(self.state()["cart"], {"MK034": 5, "MK044": 2})
        self.assertFalse(self.orders())

    def test_party_atomic(self):
        self.send("Нас 5 человек, бюджет 20000 тенге. Минимум 4 разных блюда "
                  "и напитки каждому. Предложи два варианта.")
        for edit in ("50 айранов", "2 айрана и 1 лунный сок", "-2 айрана"):
            self.send("Беру второй вариант и добавь " + edit)
            self.assertFalse(self.state().get("cart"))
            self.assertIn("party_quotes", self.state())
        self.send("Беру второй вариант и добавь 2 айрана")
        self.assertEqual(self.state()["cart"], {
            "MK023": 2, "MK022": 1, "MK026": 1, "MK020": 1, "MK046": 5, "MK044": 2
        })
        self.assertFalse(self.orders())

    def test_pending_removal(self):
        self.send("2 плова и 2 лагмана")
        self.send("без орехов")
        old = self.state()["review_code"]
        self.send("убери лагман")
        self.assertEqual(self.state()["cart"], {"MK302": 2})
        self.assertEqual(self.db.execute(
            "SELECT state,version FROM operations WHERE code=?", (old,)
        ).fetchone(), ("reviewed", 1))
        self.assertNotEqual(old, self.state()["review_code"])
        self.assertFalse(self.orders())

    def test_verified_then_edit_and_checkout(self):
        self.send("Нас 4, бюджет 20000, хотим плов")
        self.send("аллергия на орехи")
        old = self.state()["review_code"]
        self.verify(old)
        self.send("добавь 2 айрана")
        self.send("да")
        self.assertEqual(self.state()["cart"], {"MK302": 4})
        self.send("айран турецкий")
        expected = {"MK302": 4, "MK402": 2}
        d = self.state()
        self.assertEqual(d["cart"], expected)
        new = d["review_code"]
        self.assertNotEqual(old, new)
        ticket = json.loads(self.db.execute(
            "SELECT body FROM operations WHERE code=? AND state='help'", (new,)
        ).fetchone()[0])
        self.assertEqual(ticket["cart"], expected)
        self.assertIn("орех", ticket["check"])
        for msg in ("продолжить", "да", "подтверждаю"):
            self.send(msg)
            self.assertTrue(self.state()["blocked"])
        self.assertFalse(self.orders())
        self.assertEqual(self.db.execute("SELECT count(*) FROM history").fetchone()[0], 0)
        self.verify(new)
        for msg in ("продолжить", "самовывоз", "подходит", "Kaspi"):
            self.send(msg)
        self.assertEqual(self.state()["step"], "confirm")
        self.assertFalse(self.orders())
        self.send("подтверждаю", "final")
        self.send("подтверждаю", "final")
        self.assertEqual(len(self.orders()), 1)
        self.assertEqual(self.orders()[0]["cart"], expected)
        self.assertEqual(self.orders()[0]["amount"], 17340)
        self.assertEqual(self.db.execute("SELECT count(*) FROM history").fetchone()[0], 1)
