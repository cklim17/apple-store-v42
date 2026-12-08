import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

from commerce.app import apply_event, command
from commerce.ports import Store
from delivery.domain import next_status
from payments.app import result
from payments.ports import PaymentLedger
from shared.contracts import Actor, Events, Problem


class EventRules(unittest.IsolatedAsyncioTestCase):
    async def test_payment_command_contains_number_and_buyer(self):
        repo, bus = Mock(spec=Store), Mock(spec=Events)
        repo.order.return_value = {
            "id": 17,
            "user_id": 5,
            "total": 100,
            "state": "awaiting",
            "deadline": datetime.now(UTC) + timedelta(minutes=10),
            "attempts": {},
        }
        repo.prior.return_value = None
        repo.payment_number.return_value = 61
        reply = await command(repo, bus, Actor(5, "Тест", "customer"), 17, "pay", "key")
        target, kind, key, payload = bus.emit.await_args.args
        self.assertEqual(
            (target, kind, key), ("payments", "PaymentRequested", reply["attempt_id"])
        )
        self.assertEqual(
            (payload["order_id"], payload["user_id"], payload["payment_id"]),
            (17, 5, 61),
        )
        self.assertEqual(reply["payment_id"], 61)

    async def test_payment_result_preserves_source_event(self):
        repo, bus = Mock(spec=PaymentLedger), Mock(spec=Events)
        repo.record.return_value = True
        repo.locked.return_value = {
            "payload": {"order_id": 17, "amount": 100, "payment_id": 61},
            "state": {},
        }
        stamp = datetime(2026, 12, 7, 10, tzinfo=UTC).isoformat()
        await result(
            repo,
            bus,
            {
                "kind": "payment",
                "key": "attempt",
                "external_id": "provider-61",
                "event_id": "settlement-61",
                "status": "succeeded",
                "time": stamp,
                "order_id": 17,
                "amount": 100,
                "currency": "RUB",
            },
        )
        target, kind, _, payload = bus.emit.await_args.args
        self.assertEqual((target, kind), ("commerce", "PaymentSucceeded"))
        self.assertEqual(
            (payload["event_id"], payload["event_time"], payload["version"]),
            ("settlement-61", stamp, 2),
        )

    async def test_expired_before_sweep_and_duplicate_success(self):
        repo, bus = Mock(spec=Store), Mock(spec=Events)
        order = {
            "id": 17,
            "total": 100,
            "state": "awaiting",
            "items": [{"id": 1, "quantity": 1}],
            "deadline": datetime.now(UTC) - timedelta(seconds=1),
            "attempts": {
                "a": {
                    "id": "a",
                    "external_id": None,
                    "status": "pending",
                    "refund": "none",
                }
            },
        }
        repo.order.return_value = order
        event = {
            "order_id": 17,
            "attempt_id": "a",
            "currency": "RUB",
            "amount": 100,
            "external_id": "bank-a",
        }
        for _ in range(2):
            await apply_event(repo, bus, "PaymentSucceeded", event)
        self.assertEqual(order["state"], "cancelled")
        self.assertEqual(order["attempts"]["a"]["refund"], "requested")
        repo.inventory.assert_awaited_once_with(order["items"], reserved=-1)
        self.assertEqual(bus.emit.await_count, 1)

    def test_delivery_gap_and_duplicate(self):
        with self.assertRaises(Problem):
            next_status(1, 3, "transit")
        self.assertTrue(next_status(1, 2, "handed"))
        self.assertFalse(next_status(2, 2, "handed"))

    async def test_additional_payment_is_refunded(self):
        repo, bus = Mock(spec=Store), Mock(spec=Events)
        order = {
            "id": 17,
            "total": 100,
            "state": "processing",
            "attempts": {
                "b": {
                    "id": "b",
                    "external_id": None,
                    "status": "pending",
                    "refund": "none",
                }
            },
        }
        repo.order.return_value = order
        await apply_event(
            repo,
            bus,
            "PaymentSucceeded",
            {
                "order_id": 17,
                "attempt_id": "b",
                "currency": "RUB",
                "amount": 100,
                "external_id": "bank-b",
            },
        )
        self.assertEqual(order["state"], "processing")
        self.assertEqual(order["attempts"]["b"]["refund"], "requested")
        repo.inventory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
