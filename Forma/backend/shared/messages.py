"""Durable AMQP envelopes. Each message has a header and exactly one typed payload."""

from .rows import address_value, insert, item_value, present, snapshot_rows, wire

PAYMENT = {
    "PaymentRequested",
    "RefundRequested",
    "PaymentAttemptChanged",
    "PaymentSucceeded",
    "RefundChanged",
}
DELIVERY = {"DeliveryRequested", "DeliveryChanged"}
PAYMENT_FIELDS = (
    "order_id",
    "attempt_id",
    "payment_id",
    "user_id",
    "deadline",
    "amount",
    "currency",
    "generation",
    "status",
    "external_id",
    "refund_id",
    "event_id",
    "event_time",
)
DELIVERY_FIELDS = (
    "order_id",
    "shipment_id",
    "delivery_id",
    "seq",
    "status",
    "external_id",
    "event_id",
    "event_time",
)


def payload_table(kind):
    if kind in PAYMENT:
        return "payment_message"
    if kind in DELIVERY:
        return "delivery_message"
    if kind == "UserRegistered":
        return "user_message"
    raise ValueError(f"Unknown message type {kind}")


def header(body):
    trace = body.get("traceContext") or {}
    return dict(
        id=body["messageId"],
        kind=body["type"],
        operation_id=body["operationId"],
        object_id=body["objectId"],
        object_version=body["version"],
        schema_version=body["schemaVersion"],
        occurred_at=body["time"],
        traceparent=trace.get("traceparent"),
        tracestate=trace.get("tracestate"),
    )


def payload_rows(body):
    kind, ident, data = body["type"], body["messageId"], body["data"]
    if kind in PAYMENT:
        fields = {k: data.get(k) for k in PAYMENT_FIELDS}
        fields["payment_url"] = data.get("url")
    elif kind in DELIVERY:
        fields = {k: data.get(k) for k in DELIVERY_FIELDS}
    else:
        fields = {"user_id": data["user_id"]}
    yield insert(payload_table(kind), dict(message_id=ident, kind=kind, **fields))
    if kind == "DeliveryRequested":
        yield from snapshot_rows("message", "message_id", ident, data["address"], data["items"])


async def store(db, body):
    cursor = await db.execute(*insert("messages", header(body), "ON CONFLICT (id) DO NOTHING RETURNING id"))
    if await cursor.fetchone():
        for stmt in payload_rows(body):
            await db.execute(*stmt)


async def load(db, message_id):
    from .db import fetch_all, fetch_one
    from psycopg import sql

    h = await fetch_one(db, "SELECT * FROM messages WHERE id=%s", (message_id,))
    kind = h["kind"]
    row = await fetch_one(
        db,
        sql.SQL("SELECT * FROM {} WHERE message_id=%s").format(sql.Identifier(payload_table(kind))),
        (message_id,),
    )
    data = present({k: v for k, v in row.items() if k not in {"message_id", "kind", "payment_url"}})
    if kind in {"PaymentSucceeded", "PaymentAttemptChanged"}:
        data["url"] = row["payment_url"]
    if kind in {"PaymentSucceeded", "PaymentAttemptChanged", "RefundChanged", "DeliveryChanged"}:
        data["version"] = h["object_version"]
    if kind == "DeliveryRequested":
        address = await fetch_one(db, "SELECT * FROM message_addresses WHERE message_id=%s", (message_id,))
        items = await fetch_all(
            db, "SELECT * FROM message_items WHERE message_id=%s ORDER BY product_id", (message_id,)
        )
        data.update(address=address_value(address), items=list(map(item_value, items)))
    body = dict(
        messageId=str(h["id"]),
        type=kind,
        operationId=h["operation_id"],
        objectId=h["object_id"],
        version=h["object_version"],
        schemaVersion=h["schema_version"],
        time=wire(h["occurred_at"]),
        data=data,
    )
    trace = present({k: h[k] for k in ("traceparent", "tracestate")})
    if trace:
        body["traceContext"] = trace
    return body


async def release(db, message_id):
    await db.execute(
        """DELETE FROM messages WHERE id=%s
        AND NOT EXISTS (SELECT 1 FROM outbox WHERE message_id=messages.id)
        AND NOT EXISTS (SELECT 1 FROM failed_messages WHERE message_id=messages.id)""",
        (message_id,),
    )
