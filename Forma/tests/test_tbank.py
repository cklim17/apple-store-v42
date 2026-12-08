import json
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import httpx
from payments.domain import payment_link
from payments.tbank import TBankDemo, token
from shared.contracts import Problem


class DemoAcquiringTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        with patch("payments.tbank.ssl.create_default_context"):
            self.bank = TBankDemo(
                "ExampleDEMO", "password", "CA", "https://localhost:8443/#orders"
            )
        self.job = {
            "key": "attempt",
            "kind": "payment",
            "payload": {
                "order_id": 7,
                "amount": 1000,
                "deadline": (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
            },
            "state": {},
        }
        self.reply = {
            "Success": True,
            "ErrorCode": "0",
            "OrderId": "attempt",
            "PaymentId": "42",
            "Status": "NEW",
            "Amount": 1000,
        }
        self.calls = []
        self.responses = []
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(transport=httpx.MockTransport(self.handle))
        )

    def handle(self, request):
        method = request.url.path.rsplit("/", 1)[-1]
        fields = json.loads(request.content)
        signature = fields.pop("Token")
        self.assertEqual(signature, token(fields, "password"))
        self.assertNotIn("Password", fields)
        self.calls.append((method, fields))
        return httpx.Response(200, json=self.responses.pop(0))

    def test_signature_matches_official_example(self):
        self.assertEqual(
            token(
                {
                    "TerminalKey": "MerchantTerminalKey",
                    "OrderId": "00000",
                    "Amount": 19200,
                    "Description": "Подарочная карта на 1000 рублей",
                    "DATA": {"Phone": "+79999999999"},
                    "Receipt": {"Items": []},
                },
                "11111111111111",
            ),
            "72dd466f8ace0a37a1f740ce5fb78101712bc0665d91a8108c7c8a0ccd426db2",
        )

    def test_redirect_hosts(self):
        self.assertEqual(payment_link("/bank/1"), "/bank/1")
        checkout = "https://pay.tbank-online.com/a"
        self.assertEqual(payment_link(checkout), checkout)
        for invalid in (
            "http://pay.tbank-online.com/a",
            "//pay.tbank-online.com/a",
            "///bank/a",
            "https://pay.tbank-online.com@elsewhere.test/",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(Problem):
                payment_link(invalid)

    def test_return_to_deployed_store(self):
        url = "https://devharbor.ru/#orders"
        with patch("payments.tbank.ssl.create_default_context"):
            bank = TBankDemo("ExampleDEMO", "password", "CA", url)
            self.assertEqual(bank.return_url, url)
            for invalid in (
                "http://devharbor.ru/#orders",
                "https://user@devharbor.ru/#orders",
                "https://devharbor.ru/?next=/#orders",
                "https://devharbor.ru/#catalog",
            ):
                with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                    TBankDemo("ExampleDEMO", "password", "CA", invalid)

    async def test_open_checkout_then_confirm(self):
        form = "https://pay.tbank-online.com/a"
        self.responses.extend(
            [
                {"Success": False, "ErrorCode": "335"},
                dict(self.reply, PaymentURL=form),
                dict(self.reply, Status="FORM_SHOWED"),
                dict(self.reply, Status="CONFIRMED"),
            ]
        )
        [start] = await self.bank.payment(self.client, self.job)
        self.assertEqual((start["status"], start["url"]), ("pending", form))
        self.job["state"]["external_id"] = start["external_id"]
        self.assertEqual(await self.bank.payment(self.client, self.job), [])
        [final] = await self.bank.payment(self.client, self.job)
        self.assertEqual(final["status"], "succeeded")
        self.assertEqual(
            [method for method, _ in self.calls],
            ["CheckOrder", "Init", "GetState", "GetState"],
        )

    async def test_recover_lost_init_without_duplicate(self):
        cancelled = dict(self.reply, Status="CANCELED")
        self.responses.extend(
            [
                {"Success": True, "ErrorCode": "0", "Payments": [{"PaymentId": 42}]},
                self.reply,
                cancelled,
                cancelled,
            ]
        )
        [result] = await self.bank.payment(self.client, self.job)
        self.assertEqual(result["status"], "declined")
        self.assertNotIn("Init", [method for method, _ in self.calls])

    async def test_refund_recovery_does_not_repeat_cancel(self):
        refunded = dict(self.reply, Status="REFUNDED", Amount=0)
        self.responses.extend(
            [dict(self.reply, Status="CONFIRMED"), refunded, refunded, refunded]
        )
        self.job["kind"] = "refund"
        self.job["payload"].update(external_id="tbank-demo:42", attempt_id="attempt")
        [result] = await self.bank.refund(self.client, self.job)
        self.assertEqual(
            (result["status"], result["external_id"], result["original_payment"]),
            ("succeeded", "tbank-demo:42:refund", "tbank-demo:42"),
        )
        [recovered] = await self.bank.refund(self.client, self.job)
        self.assertEqual(result["event_id"], recovered["event_id"])
        self.assertEqual([method for method, _ in self.calls].count("Cancel"), 1)

    async def test_mismatched_bank_amount_cannot_confirm_order(self):
        self.job["state"] = {"external_id": "tbank-demo:42"}
        self.responses.append(dict(self.reply, Status="CONFIRMED", Amount=999))
        with self.assertRaisesRegex(ValueError, "Сумма платежа"):
            await self.bank.payment(self.client, self.job)
