"""Run with TEST_DATABASE_URL pointing at an EMPTY, throwaway database.
The tests delete all data in it."""
import os
import unittest

if not os.environ.get("TEST_DATABASE_URL"):
    raise SystemExit("Set TEST_DATABASE_URL to a throwaway database first.")
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]

from werkzeug.security import generate_password_hash  # noqa: E402

from app import app  # noqa: E402
from db import connect, init_schema  # noqa: E402

H = {"X-Requested-With": "store"}
SHIP = {"name": "A", "phone": "9876543210", "address": "1 Test Street"}


class StoreTest(unittest.TestCase):
    def setUp(self):
        init_schema()
        with connect() as conn:
            conn.execute("TRUNCATE order_events, order_items, orders, cart_items, products, users RESTART IDENTITY")
            conn.execute(
                "INSERT INTO users (name, email, password_hash, role) VALUES ('Admin', 'admin@x.com', %s, 'admin')",
                (generate_password_hash("adminpass1"),),
            )
        self.admin, self.alice, self.bob = (app.test_client() for _ in range(3))
        self.admin.post("/api/login", json={"email": "admin@x.com", "password": "adminpass1"}, headers=H)
        for client, name in ((self.alice, "alice"), (self.bob, "bob")):
            r = client.post("/api/register", headers=H,
                            json={"name": name, "email": f"{name}@x.com", "password": "password1"})
            self.assertEqual(r.status_code, 201)
        r = self.admin.post("/api/products", headers=H, json={"name": "Pen", "price_paise": 1000, "stock": 3})
        self.pid = r.get_json()["id"]

    def add(self, client, qty):
        return client.put(f"/api/cart/{self.pid}", json={"quantity": qty}, headers=H)

    def order(self, client):
        return client.post("/api/orders", json=SHIP, headers=H)

    def stock(self):
        return self.alice.get("/api/products").get_json()[0]["stock"]

    def test_roles(self):
        product = {"name": "X", "price_paise": 1, "stock": 1}
        self.assertEqual(self.alice.post("/api/products", json=product, headers=H).status_code, 403)
        self.assertEqual(app.test_client().post("/api/products", json=product, headers=H).status_code, 401)
        self.assertEqual(self.alice.get("/api/admin/orders").status_code, 403)

    def test_auth_and_validation(self):
        dup = {"name": "a", "email": "ALICE@x.com", "password": "password1"}
        self.assertEqual(self.bob.post("/api/register", json=dup, headers=H).status_code, 409)
        bad = {"email": "alice@x.com", "password": "nope"}
        self.assertEqual(self.bob.post("/api/login", json=bad, headers=H).status_code, 401)
        self.assertEqual(self.alice.post("/api/logout").status_code, 403)  # no CSRF header
        self.assertEqual(self.add(self.alice, -1).status_code, 400)
        self.assertEqual(self.add(self.alice, 4).status_code, 409)
        self.assertEqual(self.order(self.alice).status_code, 400)  # empty cart

    def test_checkout_and_tracking(self):
        self.add(self.alice, 2)
        r = self.order(self.alice)
        self.assertEqual(r.status_code, 201)
        oid = r.get_json()["id"]
        self.assertEqual(r.get_json()["total_paise"], 2000)
        self.assertEqual(self.stock(), 1)
        self.assertEqual(self.alice.get("/api/cart").get_json()["items"], [])
        self.assertEqual(self.bob.get(f"/api/orders/{oid}").status_code, 404)
        for status in ("confirmed", "shipped", "delivered"):
            r = self.admin.patch(f"/api/orders/{oid}/status", json={"status": status}, headers=H)
            self.assertEqual(r.status_code, 200)
        self.assertEqual(len(r.get_json()["history"]), 4)
        self.assertEqual(self.alice.post(f"/api/orders/{oid}/cancel", headers=H).status_code, 409)

    def test_cancel_restocks_once(self):
        self.add(self.alice, 2)
        oid = self.order(self.alice).get_json()["id"]
        self.assertEqual(self.alice.post(f"/api/orders/{oid}/cancel", headers=H).status_code, 200)
        self.assertEqual(self.alice.post(f"/api/orders/{oid}/cancel", headers=H).status_code, 409)
        self.assertEqual(self.stock(), 3)

    def test_no_overselling(self):
        self.add(self.alice, 2)
        self.add(self.bob, 2)
        self.assertEqual(self.order(self.alice).status_code, 201)
        self.assertEqual(self.order(self.bob).status_code, 409)
        self.assertEqual(self.stock(), 1)

    def test_delete_product(self):
        self.add(self.alice, 1)
        self.assertEqual(self.admin.delete(f"/api/products/{self.pid}", headers=H).status_code, 200)
        self.assertEqual(self.alice.get("/api/products").get_json(), [])
        self.assertEqual(self.alice.get("/api/cart").get_json()["items"], [])


if __name__ == "__main__":
    unittest.main()
