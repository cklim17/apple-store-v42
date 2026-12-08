"""Acceptance checks through the local HTTPS gateway. Requires the deployed demo profile."""

import json
import os
import re
import ssl
import subprocess
import time
import unittest
from base64 import b64encode
from concurrent.futures import ThreadPoolExecutor
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import (
    HTTPCookieProcessor,
    HTTPSHandler,
    Request,
    build_opener,
    urlopen,
)
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
BASE = os.getenv("FORMA_BASE_URL", "https://127.0.0.1:8443")
MAILBOX = os.getenv("FORMA_MAIL_URL", "http://127.0.0.1:" + os.environ.get("MAIL_PORT", "8025") + "/mail")
C = "/api/commerce/v1"
I = "/api/identity/v1"
ADDRESS = {
    "city": "Санкт-Петербург",
    "street": "Большая Морская",
    "house": "67",
    "recipient": "Тест",
    "phone": "+79990000000",
}


def mail(path):
    password = (ROOT / ".local/mailpit-password").read_text().strip()
    auth = b64encode(("forma:" + password).encode()).decode()
    request = Request(
        MAILBOX + "/api/v1/" + path, headers={"Authorization": "Basic " + auth}
    )
    with urlopen(request, timeout=8) as response:
        return json.load(response)


class Browser:
    def __init__(self):
        context = ssl.create_default_context()
        context.load_verify_locations(cafile=str(ROOT / ".local/localhost.crt"))
        self.http = build_opener(
            HTTPSHandler(context=context), HTTPCookieProcessor(CookieJar())
        )

    def call(self, path, method="GET", body=None, raw=False):
        data = json.dumps(body).encode() if body is not None else None
        req = Request(
            BASE + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json", "X-Store-Request": "1"},
        )
        with self.http.open(req, timeout=10) as response:
            return response.read() if raw else json.load(response)

    def magic(self, email, next_route="orders"):
        query = "search?" + urlencode({"query": "to:" + email})
        previous = {message["ID"] for message in mail(query)["messages"]}

        def send():
            try:
                self.call(
                    I + "/magic/request", "POST", {"email": email, "next": next_route}
                )
            except HTTPError as exc:
                if exc.code != 429:
                    raise
                return False
            return True

        wait(send, bool, timeout=55)

        def received():
            return next(
                (
                    message["ID"]
                    for message in mail(query)["messages"]
                    if message["ID"] not in previous
                ),
                None,
            )

        body = mail("message/" + wait(received, bool, timeout=12))["Text"]
        [token] = re.findall(r"#magic/([A-Za-z0-9_-]{43})", body)
        result = self.call(I + "/magic/verify", "POST", {"token": token})
        return token, result["next"]

    def customer(self):
        self.magic(f"test-{uuid4().hex}@example.test")
        return self

    def cart(self, item):
        return self.call(C + f"/cart/{item}", "PUT", {"quantity": 1})

    def checkout_data(self, cart):
        return {
            "version": cart["version"],
            "prices": {str(x["id"]): x["price"] for x in cart["items"]},
            "address": ADDRESS,
            "key": str(uuid4()),
        }

    def action(self, oid, action):
        return self.call(C + f"/orders/{oid}/{action}", "POST", {"key": str(uuid4())})


def wait(get, predicate, timeout=70):
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        value = get()
        if predicate(value):
            return value
        time.sleep(0.7)
    raise AssertionError(f"Timed out: {value!r}")


class ShopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin = Browser()
        cls.admin.magic("admin@forma.local")
        cls.category = cls.admin.call(C + "/categories")[0]["id"]

    def setUp(self):
        self.buyer = Browser().customer()
        self.item = self.admin.call(
            C + "/admin/products",
            "POST",
            {
                "name": "Контрольный товар",
                "sku": uuid4().hex,
                "category_id": self.category,
                "description": "Образец для приёмочного теста",
                "specs": {},
                "stock": 1,
                "price": 12550,
                "active": True,
            },
        )
        self.pid = self.item["id"]

    def edit(self, **fields):
        product = next(
            x for x in self.admin.call(C + "/admin/products") if x["id"] == self.pid
        )
        for key in ("id", "reserved", "available"):
            product.pop(key)
        return self.admin.call(
            C + f"/admin/products/{self.pid}", "PUT", dict(product, **fields)
        )

    def tearDown(self):
        self.edit(active=False)

    def status(self, code, function, *args):
        with self.assertRaises(HTTPError) as error:
            function(*args)
        self.assertEqual(error.exception.code, code)

    def order(self):
        data = self.buyer.checkout_data(self.buyer.cart(self.pid))
        result = self.buyer.call(C + "/orders", "POST", data)
        self.assertEqual(result, self.buyer.call(C + "/orders", "POST", data))
        return result["id"]

    def test_guest_cart_merge_is_retriable_and_respects_stock(self):
        endpoint = C + "/cart/merge"
        self.edit(stock=3)
        self.buyer.cart(self.pid)
        request = {"key": str(uuid4()), "items": {str(self.pid): 3}}
        self.status(401, Browser().call, endpoint, "POST", request)
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.buyer.call(endpoint, "POST", request), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertTrue(results[0]["adjusted"])
        self.assertEqual(results[0]["cart"]["items"][0]["quantity"], 3)
        self.buyer.call(C + f"/cart/{self.pid}", "DELETE")
        repeated = self.buyer.call(endpoint, "POST", request)
        self.assertEqual(repeated["cart"]["items"], [])

    def test_access_price_and_competing_reservations(self):
        other = Browser().customer()
        self.status(401, Browser().call, C + "/cart")
        self.status(403, other.call, C + "/admin/orders")
        stale = self.buyer.checkout_data(self.buyer.cart(self.pid))
        self.edit(price=15000)
        self.status(409, self.buyer.call, C + "/orders", "POST", stale)
        first = self.buyer.checkout_data(self.buyer.call(C + "/cart"))
        second = other.checkout_data(other.cart(self.pid))

        def attempt(args):
            client, payload = args
            try:
                return client.call(C + "/orders", "POST", payload)
            except HTTPError as exc:
                return exc.code

        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(attempt, [(self.buyer, first), (other, second)]))
        self.assertEqual(outcomes.count(409), 1)
        winner = 1 if outcomes[0] == 409 else 0
        oid = outcomes[winner]["id"]
        owners = [self.buyer, other]
        self.status(404, owners[1 - winner].call, C + f"/orders/{oid}")
        with self.assertRaises(HTTPError) as err:
            self.edit(stock=0)
        self.assertEqual(err.exception.code, 409)
        owners[winner].action(oid, "cancel")
        self.assertEqual(self.buyer.call(C + f"/catalog/{self.pid}")["available"], 1)

    def open_bank(self, oid):
        command = self.buyer.action(oid, "pay")
        self.assertIsInstance(command["payment_id"], int)
        fetch = lambda: self.buyer.call(C + f"/orders/{oid}")
        order = wait(fetch, lambda o: any(a["url"] for a in o["attempts"].values()))
        return next(a["url"] for a in order["attempts"].values() if a["url"])

    def test_validation_auth_and_catalog(self):
        guest = Browser()
        invalid_token = "dont-echo-this-token"
        with self.assertRaises(HTTPError) as error:
            guest.call(I + "/magic/verify", "POST", {"token": invalid_token})
        self.assertEqual(error.exception.code, 422)
        self.assertNotIn(invalid_token.encode(), error.exception.read())
        self.status(
            422,
            guest.call,
            I + "/magic/request",
            "POST",
            {"email": "incorrect"},
        )
        denied = (
            ("GET", "/admin/products", None),
            ("POST", "/admin/products", {}),
            ("PUT", f"/admin/products/{self.pid}", {}),
            ("POST", "/admin/categories", {}),
            ("PUT", f"/admin/categories/{self.category}", {}),
            ("DELETE", f"/admin/categories/{self.category}?version=1", None),
            ("GET", "/admin/orders", None),
            ("GET", "/admin/exchange", None),
        )
        for method, path, body in denied:
            with self.subTest(path=path, method=method):
                self.status(401, guest.call, C + path, method, body)
                self.status(403, self.buyer.call, C + path, method, body)
        for service in ("payments", "delivery"):
            self.status(401, guest.call, f"/api/{service}/v1/admin/exchange")
            self.status(403, self.buyer.call, f"/api/{service}/v1/admin/exchange")
        filters = urlencode(
            {
                "q": "КОНТРОЛЬНЫЙ",
                "category": self.category,
                "minimum": 12550,
                "maximum": 12550,
                "available": "true",
            }
        )
        items = guest.call(C + "/catalog?" + filters)["items"]
        self.assertIn(self.pid, {item["id"] for item in items})
        self.status(422, guest.call, C + "/catalog?minimum=2&maximum=1")
        self.status(
            422, self.buyer.call, C + f"/cart/{self.pid}", "PUT", {"quantity": 1.5}
        )
        self.buyer.call(I + "/logout", "POST")
        self.status(401, self.buyer.call, C + "/cart")

    def test_magic_link_is_single_use_and_keeps_destination(self):
        browser = Browser()
        token, route = browser.magic(
            f"test-{uuid4().hex}@example.test", next_route="cart"
        )
        self.assertEqual(route, "cart")
        self.assertEqual(browser.call(I + "/session")["role"], "customer")
        self.status(400, Browser().call, I + "/magic/verify", "POST", {"token": token})

    def test_catalog_cursor_survives_hiding_an_earlier_item(self):
        prefix = "Cursor " + uuid4().hex
        self.edit(name=prefix + " first")
        fixtures = []
        try:
            for index in range(21):
                payload = {
                    "name": f"{prefix} {index}",
                    "sku": uuid4().hex,
                    "category_id": self.category,
                    "description": "Проверка прокрутки каталога",
                    "specs": {},
                    "stock": 1,
                    "price": 12550,
                    "active": True,
                }
                saved = self.admin.call(C + "/admin/products", "POST", payload)
                fixtures.append((saved["id"], dict(payload, version=saved["version"])))

            guest = Browser()
            path = C + "/catalog?" + urlencode({"q": prefix})
            first = guest.call(path)
            self.assertEqual(len(first["items"]), 20)
            self.assertEqual(first["total"], 22)
            self.assertEqual(first["items"][0]["id"], self.pid)
            self.assertEqual(first["next_cursor"], str(first["items"][-1]["id"]))
            self.assertEqual(guest.call(path + "&page=2")["total"], 22)

            self.edit(active=False)
            next_page = guest.call(path + "&cursor=" + first["next_cursor"])
            self.assertEqual(
                [product["id"] for product in next_page["items"]],
                [pid for pid, _ in fixtures[-2:]],
            )
            self.assertIsNone(next_page["next_cursor"])
            self.status(422, guest.call, path + "&cursor=-1")
            self.status(422, guest.call, path + "&cursor=1&page=2")
        finally:
            for pid, payload in fixtures:
                self.admin.call(
                    C + f"/admin/products/{pid}", "PUT", dict(payload, active=False)
                )

    def test_order_snapshot_after_catalog_edit(self):
        self.edit(image="/products/iphone.webp")
        oid = self.order()
        fetch = lambda: self.buyer.call(C + f"/orders/{oid}")
        old = fetch()
        self.assertIsInstance(old["shipment"]["delivery_id"], int)
        self.assertEqual(old["items"][0]["image"], "/products/iphone.webp")
        self.edit(
            name="Изменённый товар",
            price=19999,
            image="/products/airpods.webp",
            active=False,
        )
        new = fetch()
        self.assertEqual((new["items"], new["total"]), (old["items"], old["total"]))
        self.status(404, Browser().call, C + f"/catalog/{self.pid}")
        self.buyer.action(oid, "cancel")

    def test_selected_pickup_is_preserved_in_order(self):
        point = {
            "id": "test-market-pvz",
            "city": "Санкт-Петербург",
            "full_address": "Санкт-Петербург, Большая Морская улица, 67",
        }
        data = self.buyer.checkout_data(self.buyer.cart(self.pid))
        data["address"] = {
            "recipient": ADDRESS["recipient"],
            "phone": ADDRESS["phone"],
            "pickup_point": {**point, "id": ""},
        }
        self.status(422, self.buyer.call, C + "/orders", "POST", data)
        self.assertEqual(self.buyer.call(C + f"/catalog/{self.pid}")["available"], 1)
        data["address"]["pickup_point"] = point
        response = self.buyer.call(C + "/orders", "POST", data)
        self.assertEqual(response, self.buyer.call(C + "/orders", "POST", data))
        order = self.buyer.call(C + f"/orders/{response['id']}")
        self.assertEqual(order["address"], data["address"])
        self.buyer.action(response["id"], "cancel")

    def test_declined_payment_allows_new_attempt(self):
        oid = self.order()
        first = self.open_bank(oid)
        self.assertEqual(first, self.open_bank(oid))
        self.buyer.call(first + "/declined", "POST", raw=True)
        fetch = lambda: self.buyer.call(C + f"/orders/{oid}")
        declined = wait(
            fetch,
            lambda order: any(
                a["status"] == "declined" for a in order["attempts"].values()
            ),
        )
        self.assertEqual(declined["state"], "awaiting")
        second = self.open_bank(oid)
        self.assertNotEqual(first, second)
        order = fetch()
        self.assertEqual(order["deadline"], declined["deadline"])
        self.assertEqual(len({a["payment_id"] for a in order["attempts"].values()}), 2)
        self.buyer.action(oid, "cancel")

    def test_refund_decline_and_administrator_retry(self):
        oid = self.order()
        url = self.open_bank(oid)
        self.buyer.call(url + "/succeeded_refund_declines", "POST", raw=True)
        fetch = lambda: self.buyer.call(C + f"/orders/{oid}")
        paid = wait(fetch, lambda order: order["state"] == "paid")
        attempt = next(iter(paid["attempts"].values()))
        self.assertTrue(attempt["event_id"])
        self.assertTrue(attempt["confirmed_at"])
        self.buyer.action(oid, "cancel")
        wait(
            fetch, lambda order: order["attempts"][attempt["id"]]["refund"] == "failed"
        )
        retry = f"/api/payments/v1/admin/refunds/{attempt['id']}/retry"
        self.status(403, self.buyer.call, retry, "POST")
        self.admin.call(retry, "POST")
        refunded = wait(
            fetch,
            lambda order: order["attempts"][attempt["id"]]["refund"] == "refunded",
        )
        self.assertEqual(refunded["state"], "cancelled")
        self.assertEqual(self.buyer.call(C + f"/catalog/{self.pid}")["available"], 1)

    def test_paid_order_cancel_vs_processing(self):
        oid = self.order()
        url = self.open_bank(oid)
        self.buyer.call(url + "/succeeded", "POST", raw=True)
        fetch = lambda: self.buyer.call(C + f"/orders/{oid}")
        wait(fetch, lambda order: order["state"] == "paid")

        def action(args):
            browser, operation = args
            try:
                browser.action(oid, operation)
                return 200
            except HTTPError as exc:
                return exc.code

        with ThreadPoolExecutor(2) as pool:
            cancelled, processed = pool.map(
                action, ((self.buyer, "cancel"), (self.admin, "process"))
            )
        self.assertEqual(sorted((cancelled, processed)), [200, 409])
        if cancelled == 200:
            order = wait(
                fetch,
                lambda order: any(
                    a["refund"] == "refunded" for a in order["attempts"].values()
                ),
            )
            self.assertEqual(order["state"], "cancelled")
            self.assertEqual(
                self.buyer.call(C + f"/catalog/{self.pid}")["available"], 1
            )
        else:
            self.assertEqual(fetch()["state"], "processing")
            self.admin.action(oid, "ship")
            wait(fetch, lambda order: order["state"] == "completed")

    def test_admin_categories_and_hidden_by_default(self):
        path = C + "/admin/categories"
        name = "Приёмка " + uuid4().hex
        category = self.admin.call(path, "POST", {"name": name})
        url = path + f"/{category['id']}"
        self.status(409, self.admin.call, path, "POST", {"name": name.upper()})
        updated = self.admin.call(
            url, "PUT", {"name": name + " новая", "version": category["version"]}
        )
        self.status(
            409,
            self.admin.call,
            url,
            "PUT",
            {"name": name, "version": category["version"]},
        )
        removable = self.admin.call(path, "POST", {"name": name + " пустая"})
        deleted = self.admin.call(
            path + f"/{removable['id']}?version={removable['version']}", "DELETE"
        )
        self.assertEqual(deleted["id"], removable["id"])
        item = self.admin.call(
            C + "/admin/products",
            "POST",
            {
                "category_id": category["id"],
                "sku": uuid4().hex,
                "name": name,
                "description": "Скрытый тестовый товар",
                "specs": {},
                "stock": 1,
                "price": 100,
            },
        )
        self.assertFalse(item["active"])
        self.status(404, Browser().call, C + f"/catalog/{item['id']}")
        self.status(
            409, self.admin.call, url + f"?version={updated['version']}", "DELETE"
        )

    @unittest.skipUnless(
        os.getenv("FORMA_TEST_PROVIDER_OUTAGE"), "Requires a provider outage"
    )
    def test_external_provider_outage(self):
        def compose(*args):
            subprocess.run(["docker", "compose", *args], cwd=ROOT, check=True)

        self.edit(stock=2)
        delivery_order = self.order()
        url = self.open_bank(delivery_order)
        self.buyer.call(url + "/succeeded", "POST", raw=True)
        fetch_delivery = lambda: self.buyer.call(C + f"/orders/{delivery_order}")
        wait(fetch_delivery, lambda order: order["state"] == "paid")
        self.admin.action(delivery_order, "process")
        payment_order = self.order()
        fetch_payment = lambda: self.buyer.call(C + f"/orders/{payment_order}")

        try:
            compose("stop", "provider")
            self.admin.action(delivery_order, "ship")
            command = self.buyer.action(payment_order, "pay")
            for service, oid in (
                ("payments", payment_order),
                ("delivery", delivery_order),
            ):
                error = wait(
                    lambda service=service, oid=oid: next(
                        (
                            row
                            for row in self.admin.call(
                                f"/api/{service}/v1/admin/exchange"
                            )["errors"]
                            if row["order_id"] == oid
                        ),
                        None,
                    ),
                    bool,
                )
                self.assertTrue(
                    all(error[field] for field in ("created_at", "operation", "reason"))
                )
            self.assertEqual(fetch_payment()["state"], "awaiting")
            self.assertEqual(fetch_delivery()["state"], "processing")
        finally:
            compose("start", "provider")

        later = wait(
            fetch_payment,
            lambda order: any(a["url"] for a in order["attempts"].values()),
        )
        self.assertEqual(list(later["attempts"]), [command["attempt_id"]])
        self.buyer.action(payment_order, "cancel")
        delivered = wait(
            fetch_delivery, lambda order: order["state"] == "completed", timeout=100
        )
        self.assertEqual(delivered["shipment"]["seq"], 4)

    def test_late_payment_refund(self):
        oid = self.order()
        url = self.open_bank(oid)
        self.buyer.action(oid, "cancel")
        self.buyer.call(url + "/succeeded", "POST", raw=True)
        order = wait(
            lambda: self.buyer.call(C + f"/orders/{oid}"),
            lambda o: any(a["refund"] == "refunded" for a in o["attempts"].values()),
        )
        self.assertEqual(order["state"], "cancelled")
        self.assertEqual(self.buyer.call(C + f"/catalog/{self.pid}")["available"], 1)

    def test_paid_order_to_delivery(self):
        oid = self.order()
        url = self.open_bank(oid)
        self.buyer.call(url + "/succeeded", "POST", raw=True)
        self.buyer.call(url + "/succeeded", "POST", raw=True)
        fetch = lambda: self.buyer.call(C + f"/orders/{oid}")
        wait(fetch, lambda o: o["state"] == "paid")
        self.admin.action(oid, "process")
        self.status(409, self.buyer.action, oid, "cancel")
        self.admin.action(oid, "ship")
        order = wait(fetch, lambda o: o["state"] == "completed")
        self.assertEqual(order["shipment"]["seq"], 4)
        self.assertEqual(len(order["attempts"]), 1)
        item = next(
            x for x in self.admin.call(C + "/admin/products") if x["id"] == self.pid
        )
        self.assertEqual((item["stock"], item["reserved"]), (0, 0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
