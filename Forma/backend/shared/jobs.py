"""Persistence for the typed ledgers of the two integration services."""

from psycopg import sql

from .contracts import Problem
from .db import fetch_all, fetch_one
from .rows import address_value, insert, item_value, present, snapshot_rows


def payment_fields(kind, key, data):
    return dict(
        kind=kind,
        op_key=key,
        order_id=data["order_id"],
        attempt_id=data["attempt_id"],
        payment_id=data.get("payment_id"),
        user_id=data.get("user_id"),
        deadline=data.get("deadline"),
        amount=data["amount"],
        currency=data["currency"],
        original_payment=data.get("external_id"),
        generation=data.get("generation", 1),
    )


def payment_event(data):
    return dict(
        external_id=data["external_id"],
        status=data["status"],
        amount=data["amount"],
        currency=data["currency"],
        original_payment=data.get("original_payment"),
        payment_url=data.get("url"),
        event_time=data["time"],
    )


def delivery_event(data):
    return dict(
        external_id=data["external_id"], seq=data["seq"], status=data["status"], event_time=data["time"]
    )


class Ledger:
    def __init__(self, db):
        self.db = db

    async def due(self):
        row = await fetch_one(
            self.db,
            """SELECT * FROM jobs WHERE NOT done AND failures<=3 AND due<=now()
                              ORDER BY due,id LIMIT 1""",
        )
        return await self.job(row) if row else None

    async def locked(self, kind, key):
        row = await fetch_one(
            self.db, "SELECT * FROM jobs WHERE " + self.lookup + " FOR UPDATE", (kind, key)
        )
        if not row:
            raise Problem(404, "Операция не найдена")
        return await self.job(row)

    async def record(self, event_id, payload):
        job = await fetch_one(
            self.db, "SELECT id FROM jobs WHERE " + self.lookup, (payload["kind"], payload["key"])
        )
        values = self.event_fields(payload)
        fields = dict(event_id=event_id, job_id=job["id"], **values)
        cursor = await self.db.execute(
            *insert("provider_events", fields, "ON CONFLICT DO NOTHING RETURNING event_id")
        )
        if await cursor.fetchone():
            return True
        # Compare PostgreSQL-typed values, including the instant regardless of its timezone spelling.
        # The DEMO bank adapter synthesizes a polling timestamp on each observation of the same event.
        if event_id.startswith("tbank-demo:"):
            del fields["event_time"]
        predicates = sql.SQL(" AND ").join(
            sql.SQL("{} IS NOT DISTINCT FROM %s").format(sql.Identifier(k)) for k in fields
        )
        if not await fetch_one(
            self.db, sql.SQL("SELECT 1 FROM provider_events WHERE ") + predicates, tuple(fields.values())
        ):
            raise Problem(409, "Конфликт идентификатора события")
        return False


class PaymentJobs(Ledger):
    lookup = "kind=%s AND op_key=%s"
    event_fields = staticmethod(payment_event)

    async def schedule(self, kind, key, data):
        await self.db.execute(
            *insert("jobs", payment_fields(kind, key, data), "ON CONFLICT (kind,op_key) DO NOTHING")
        )

    async def job(self, row):
        data = present(
            {
                k: row[k]
                for k in (
                    "order_id",
                    "attempt_id",
                    "payment_id",
                    "user_id",
                    "amount",
                    "currency",
                    "deadline",
                )
            }
        )
        if row["original_payment"] is not None:
            data["external_id"] = row["original_payment"]
        if row["generation"] > 1:
            data["generation"] = row["generation"]
        return dict(
            id=row["id"],
            key=row["op_key"],
            kind=row["kind"],
            done=row["done"],
            payload=data,
            state=present({k: row[k] for k in ("external_id", "status")}),
        )

    async def latest_refund(self, attempt):
        await self.locked("refund", attempt)
        row = await fetch_one(
            self.db,
            """SELECT * FROM jobs WHERE kind='refund' AND attempt_id=%s
                            ORDER BY generation DESC LIMIT 1 FOR UPDATE""",
            (attempt,),
        )
        return await self.job(row)

    async def save(self, job, done):
        await self.db.execute(
            """UPDATE jobs SET status=%s,external_id=%s,done=%s,failures=0,
                              due=now()+interval '2 seconds' WHERE id=%s""",
            (job["state"]["status"], job["state"]["external_id"], done, job["id"]),
        )


class DeliveryJobs(Ledger):
    lookup = "%s::text='delivery' AND shipment_id::text=%s"
    event_fields = staticmethod(delivery_event)

    async def schedule(self, kind, key, data):
        if kind != "delivery" or key != data["shipment_id"]:
            raise ValueError("Invalid delivery key")
        fields = dict(order_id=data["order_id"], shipment_id=key, delivery_id=data.get("delivery_id"))
        cursor = await self.db.execute(
            *insert("jobs", fields, "ON CONFLICT(shipment_id) DO NOTHING RETURNING id")
        )
        row = await cursor.fetchone()
        if row:
            for stmt in snapshot_rows("job", "job_id", row["id"], data["address"], data["items"]):
                await self.db.execute(*stmt)

    async def job(self, row):
        ident = row["id"]
        address = await fetch_one(self.db, "SELECT * FROM job_addresses WHERE job_id=%s", (ident,))
        items = await fetch_all(
            self.db, "SELECT * FROM job_items WHERE job_id=%s ORDER BY product_id", (ident,)
        )
        data = present({k: row[k] for k in ("order_id", "shipment_id", "delivery_id")})
        data.update(address=address_value(address), items=[item_value(r) for r in items])
        return dict(
            id=ident,
            key=str(row["shipment_id"]),
            kind="delivery",
            done=row["done"],
            payload=data,
            state=present(dict(seq=row["last_seq"], external_id=row["external_id"])),
        )

    async def save(self, job, done):
        await self.db.execute(
            """UPDATE jobs SET last_seq=%s,external_id=%s,done=%s,failures=0,
                              due=now()+interval '2 seconds' WHERE id=%s""",
            (job["state"]["seq"], job["state"]["external_id"], done, job["id"]),
        )


LEDGERS = {"payments": PaymentJobs, "delivery": DeliveryJobs}
