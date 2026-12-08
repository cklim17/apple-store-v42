"""Regression checks for the normalized message tables in any migrated Forma PostgreSQL DB."""

import os
import unittest
from datetime import UTC, datetime
from uuid import uuid4
from unittest.mock import patch

from shared import messages
from shared.db import Outbox, connect, fetch_one


@unittest.skipUnless(
    os.getenv("FORMA_TEST_DATABASE_URL"), "requires a migrated test PostgreSQL database"
)
class MessageStorage(unittest.IsolatedAsyncioTestCase):
    async def test_delivery_snapshot_survives_retry_and_releases_after_last_reference(self):
        data = {
            "order_id": 37,
            "delivery_id": 5,
            "shipment_id": str(uuid4()),
            "address": {
                "recipient": "Получатель",
                "phone": "+79990000000",
                "pickup_point": {"id": "test-1", "city": "Москва", "full_address": "Улица, 1"},
            },
            "items": [{"id": 73, "price": 49900, "name": "Товар", "quantity": 2, "image": ""}],
        }
        with patch.dict(os.environ, DATABASE_URL=os.environ["FORMA_TEST_DATABASE_URL"]):
            async with connect() as db, db.transaction(force_rollback=True):
                await Outbox(db).emit("delivery", "DeliveryRequested", data["shipment_id"], data)
                row = await fetch_one(
                    db, "SELECT id FROM messages WHERE operation_id=%s", (data["shipment_id"],)
                )
                ident = row["id"]
                envelope = await messages.load(db, ident)
                self.assertEqual(envelope["data"], data)
                await messages.store(db, envelope)
                await db.execute(
                    "INSERT INTO failed_messages(message_id,retries,due) VALUES (%s,0,%s)",
                    (ident, datetime.now(UTC)),
                )
                await db.execute("DELETE FROM outbox WHERE message_id=%s", (ident,))
                await messages.release(db, ident)
                self.assertEqual(await messages.load(db, ident), envelope)
                await db.execute("DELETE FROM failed_messages WHERE message_id=%s", (ident,))
                await messages.release(db, ident)
                self.assertIsNone(
                    await fetch_one(db, "SELECT id FROM messages WHERE id=%s", (ident,))
                )
                self.assertIsNone(
                    await fetch_one(db, "SELECT 1 FROM message_items WHERE message_id=%s", (ident,))
                )


if __name__ == "__main__":
    unittest.main()
