"""One active dispatcher per service. Leadership is released on process or connection loss."""

import asyncio
import importlib
import json
import os

import aio_pika
import httpx
from aio_pika.exceptions import AMQPException
from opentelemetry.trace import SpanKind, Status, StatusCode
from psycopg import DataError, IntegrityError

from . import messages

from .db import Outbox, connect, connection_pool, fetch_all, fetch_one, log_error
from .telemetry import configure, log, propagation, tracer

service = os.environ["SERVICE"]
module = importlib.import_module(service + ".adapters")


async def receive(pool, body):
    async with pool.connection() as db:
        row = await fetch_one(
            db,
            "INSERT INTO inbox(id) VALUES (%s) ON CONFLICT DO NOTHING RETURNING id",
            (body["messageId"],),
        )
        if row:
            if body["schemaVersion"] != 1:
                raise ValueError("Unsupported schema")
            await module.consume(db, Outbox(db), body)
        await db.execute("DELETE FROM failed_messages WHERE message_id=%s", (body["messageId"],))
        await messages.release(db, body["messageId"])


async def attempt(pool, body):
    parent = propagation.extract(body.get("traceContext") or {})
    with tracer.start_as_current_span(
        "message.process",
        context=parent,
        kind=SpanKind.CONSUMER,
        attributes={"messaging.system": "rabbitmq", "forma.event.type": body["type"]},
    ) as span:
        await process(pool, body, span)


async def process(pool, body, span):
    try:
        await receive(pool, body)
    except Exception as exc:
        async with pool.connection() as db:
            await messages.store(db, body)
            await db.execute(
                """INSERT INTO failed_messages(message_id,retries,due) VALUES (%s,0,now()+interval '60 seconds')
                ON CONFLICT(message_id) DO UPDATE SET retries=failed_messages.retries+1,due=excluded.due""",
                (body["messageId"],),
            )
            await log_error(
                db,
                body["type"],
                body["operationId"],
                body["data"].get("order_id"),
                type(exc).__name__,
            )
        span.set_status(Status(StatusCode.ERROR))
        log.error(
            "worker.message_failed",
            extra={"event_type": body["type"], "error_type": type(exc).__name__},
        )


async def dispatch(pool, channel, queue):
    async with pool.connection() as db:
        rows = await fetch_all(db, "SELECT * FROM outbox ORDER BY id LIMIT 32")
        for row in rows:
            await channel.default_exchange.publish(
                aio_pika.Message(
                    json.dumps(await messages.load(db, row["message_id"])).encode(),
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                ),
                routing_key=row["target"],
                mandatory=True,
                timeout=5,
            )
            await db.execute("DELETE FROM outbox WHERE id=%s", (row["id"],))
            await messages.release(db, row["message_id"])
    for _ in range(32):
        message = await queue.get(fail=False, timeout=5)
        if message is None:
            break
        try:
            body = json.loads(message.body)
            if not isinstance(body, dict) or body.get("schemaVersion") != 1:
                raise ValueError("Unsupported envelope")
            messages.payload_table(body["type"])
            await attempt(pool, body)
        except (DataError, IntegrityError, KeyError, ValueError, TypeError, AttributeError) as exc:
            # An envelope that cannot be represented by this schema must not block its queue.
            # Preserve the original bytes durably before acknowledging the delivery.
            queue_name = service + ".invalid"
            await channel.declare_queue(queue_name, durable=True)
            await channel.default_exchange.publish(
                aio_pika.Message(message.body, delivery_mode=aio_pika.DeliveryMode.PERSISTENT),
                routing_key=queue_name,
                mandatory=True,
                timeout=5,
            )
            log.error("worker.invalid_envelope", extra={"error_type": type(exc).__name__})
        await message.ack()
    async with pool.connection() as db:
        retry = await fetch_all(
            db,
            "SELECT message_id FROM failed_messages WHERE retries < 3 AND due <= now() ORDER BY due LIMIT 8",
        )
        bodies = [await messages.load(db, row["message_id"]) for row in retry]
    for body in bodies:
        await attempt(pool, body)


async def main():
    configure(service)
    async with (
        connection_pool(max_size=1) as pool,
        httpx.AsyncClient(timeout=5) as client,
    ):
        await run(pool, client)


async def run(pool, client):
    while True:
        broker = None
        try:
            async with connect(autocommit=True) as leader:
                lock = await fetch_one(leader, "SELECT pg_try_advisory_lock(810025) AS ok")
                if not lock["ok"]:
                    await asyncio.sleep(2)
                    continue
                while True:
                    await leader.execute("SELECT 1")
                    await module.tick(pool, client)
                    try:
                        if broker is None or broker.is_closed:
                            broker = await aio_pika.connect(os.environ["BROKER_URL"], timeout=5)
                            channel = await broker.channel(on_return_raises=True)
                            for target in (
                                "identity",
                                "commerce",
                                "payments",
                                "delivery",
                            ):
                                await channel.declare_queue(target, durable=True, timeout=5)
                            queue = await channel.get_queue(service, ensure=False)
                        await dispatch(pool, channel, queue)
                    except (AMQPException, OSError, TimeoutError):
                        if broker and not broker.is_closed:
                            await broker.close()
                        broker = None
                        await asyncio.sleep(2)
                    await asyncio.sleep(0.5)
        except Exception as exc:
            log.error("worker.restart", extra={"error_type": type(exc).__name__})
            await asyncio.sleep(2)
        finally:
            if broker and not broker.is_closed:
                await broker.close()


if __name__ == "__main__":
    asyncio.run(main())
