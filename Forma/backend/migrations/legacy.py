"""Transactional import of the previous service schemas into the relational baseline."""

import hashlib
import json

from psycopg import sql
from psycopg.rows import dict_row

from shared import messages
from shared.rows import insert, snapshot_rows

SHARED = ("outbox", "inbox", "failed_messages", "exchange_errors")
TABLES = {
    "identity": ("users", "yandex_accounts"),
    "commerce": ("categories", "products", "carts", "cart_items", "orders", "operations", "seed_versions"),
    "payments": ("jobs", "provider_events"),
    "delivery": ("jobs", "provider_events"),
}
# The old version table stays in public so Alembic can publish the new head atomically.
REVISIONS = {
    "identity": {"pg_0001", *(f"identity_{n:04}" for n in range(1, 5))},
    "commerce": {"pg_0001", *(f"commerce_{n:04}" for n in range(1, 7))},
    "payments": {"pg_0001", "jobs_0001", "jobs_0002"},
    "delivery": {"pg_0001", "jobs_0001", "jobs_0002"},
}


def stage(cur, service):
    cur.execute("CREATE SCHEMA forma_previous")
    moved = []
    for name in (*TABLES[service], *SHARED):
        if cur.execute("SELECT to_regclass(%s) IS NOT NULL", ("public." + name,)).fetchone()[0]:
            cur.execute(
                sql.SQL("ALTER TABLE public.{} SET SCHEMA forma_previous").format(sql.Identifier(name))
            )
            moved.append(name)
    if service == "commerce" and "orders" in moved:
        for name in ("payment_number", "delivery_number"):
            cur.execute(
                sql.SQL("ALTER SEQUENCE public.{} SET SCHEMA forma_previous").format(sql.Identifier(name))
            )
    return moved


def old_rows(connection, table):
    # A server-side cursor bounds memory even for a long order history or event journal.
    with connection.cursor(name="forma_import_" + table, row_factory=dict_row) as stream:
        stream.execute(sql.SQL("SELECT * FROM forma_previous.{}").format(sql.Identifier(table)))
        yield from stream


def save_message(cur, body):
    if cur.execute(
        *insert("messages", messages.header(body), "ON CONFLICT DO NOTHING RETURNING id")
    ).fetchone():
        for stmt in messages.payload_rows(body):
            cur.execute(*stmt)


def copy_matching(cur, name):
    fields = cur.execute(
        """SELECT n.column_name, o.column_name IS NOT NULL AS existed
           FROM information_schema.columns n LEFT JOIN information_schema.columns o
             ON o.table_schema='forma_previous' AND o.table_name=n.table_name AND o.column_name=n.column_name
           WHERE n.table_schema='public' AND n.table_name=%s ORDER BY n.ordinal_position""",
        (name,),
    ).fetchall()
    # Earlier revisions did not record audit times. Preserve an unknown time as NULL.
    fields = [(col, existed) for col, existed in fields if existed or col in {"created_at", "updated_at"}]
    columns = sql.SQL(",").join(sql.Identifier(col) for col, _ in fields)
    values = sql.SQL(",").join(
        sql.Identifier(col) if existed else sql.SQL("NULL") for col, existed in fields
    )
    cur.execute(
        sql.SQL("INSERT INTO {} ({}) SELECT {} FROM forma_previous.{}").format(
            sql.Identifier(name), columns, values, sql.Identifier(name)
        )
    )


def commerce(cur, moved):
    for table in ("categories", "products", "carts", "orders", "seed_versions"):
        if table in moved:
            copy_matching(cur, table)
    if "products" in moved:
        cur.execute("""INSERT INTO spec_keys(name) SELECT DISTINCT k FROM forma_previous.products,
                        LATERAL jsonb_object_keys(specs) k""")
        cur.execute("""INSERT INTO product_specs SELECT p.id,s.id,a.value FROM forma_previous.products p
                        CROSS JOIN LATERAL jsonb_each_text(p.specs) a JOIN spec_keys s ON s.name=a.key""")
    if "cart_items" in moved:
        copy_matching(cur, "cart_items")
    elif "carts" in moved:
        cur.execute("""INSERT INTO cart_items SELECT c.user_id,i.key::bigint,i.value::int
                       FROM forma_previous.carts c CROSS JOIN LATERAL jsonb_each_text(c.items) i""")
    if "orders" not in moved:
        return
    for order in old_rows(cur.connection, "orders"):
        oid = order["id"]
        for stmt in snapshot_rows("order", "order_id", oid, order["address"], order["items"]):
            cur.execute(*stmt)
        ship = order["shipment"]
        cur.execute(
            *insert(
                "shipments",
                dict(
                    order_id=oid,
                    shipment_id=ship["id"],
                    delivery_id=ship["delivery_id"],
                    seq=ship["seq"],
                    requested=ship["requested"],
                    status=ship["status"],
                    external_id=ship.get("external_id"),
                ),
            )
        )
        for t in order["attempts"].values():
            cur.execute(
                *insert(
                    "payment_attempts",
                    dict(
                        order_id=oid,
                        id=t["id"],
                        payment_id=t["payment_id"],
                        status=t["status"],
                        created_at=t["created_at"],
                        refund_state=t["refund"],
                        external_id=t.get("external_id"),
                        refund_id=t.get("refund_id"),
                        payment_url=t.get("url"),
                        event_id=t.get("event_id"),
                        confirmed_at=t.get("confirmed_at"),
                    ),
                )
            )
    for op in old_rows(cur.connection, "operations"):
        result = op["result"]
        oid = result.get("id")
        if "adjusted" in result:
            action = "merge"
        elif "attempt_id" in result:
            action = "pay"
        elif "deadline" in result:
            buyer, address, items = cur.execute(
                "SELECT user_id,address,items FROM forma_previous.orders WHERE id=%s", (oid,)
            ).fetchone()
            # The prior ledger saved only the hash and response. For self-orders, match
            # the staff request exactly when its original address and lines are still available.
            staff_request = {
                "key": str(op["key"]),
                "user_id": buyer,
                "address": address,
                "items": {str(line["id"]): line["quantity"] for line in items},
            }
            staff_hash = hashlib.sha256(
                json.dumps(["staff-order", staff_request], sort_keys=True).encode()
            ).hexdigest()
            action = (
                "staff_checkout"
                if buyer != op["user_id"] or staff_hash == op["fingerprint"]
                else "checkout"
            )
        else:
            actions = ("process", "ship", "cancel")
            action = next(
                (
                    a
                    for a in actions
                    if hashlib.sha256(json.dumps([a, oid]).encode()).hexdigest() == op["fingerprint"]
                ),
                None,
            )
            if action is None:
                raise ValueError("Unrecognized legacy operation fingerprint")
        cur.execute(
            *insert(
                "operations",
                dict(
                    user_id=op["user_id"],
                    key=op["key"],
                    fingerprint=op["fingerprint"],
                    action=action,
                    result_order_id=oid,
                    result_attempt_id=result.get("attempt_id"),
                    result_payment_id=result.get("payment_id"),
                    result_deadline=result.get("deadline"),
                    adjusted=result.get("adjusted"),
                ),
            )
        )


def integrations(cur, service):
    from shared.jobs import delivery_event, payment_event, payment_fields

    for job in old_rows(cur.connection, "jobs"):
        data, state = job["payload"], job["state"]
        if service == "payments":
            fields = payment_fields(job["kind"], job["key"], data)
            fields.update(status=state.get("status"), external_id=state.get("external_id"))
        else:
            fields = dict(
                order_id=data["order_id"],
                shipment_id=job["key"],
                delivery_id=data.get("delivery_id"),
                last_seq=state.get("seq", 0),
                external_id=state.get("external_id"),
            )
        fields.update({k: job.get(k) for k in ("done", "failures", "due", "created_at", "updated_at")})
        jid = cur.execute(*insert("jobs", fields, "RETURNING id")).fetchone()[0]
        if service == "delivery":
            for stmt in snapshot_rows("job", "job_id", jid, data["address"], data["items"]):
                cur.execute(*stmt)
    for event in old_rows(cur.connection, "provider_events"):
        data = event["body"]
        if service == "payments":
            job = cur.execute(
                "SELECT id FROM jobs WHERE kind=%s AND op_key=%s", (data["kind"], data["key"])
            ).fetchone()
            fields = payment_event(data)
        else:
            job = cur.execute("SELECT id FROM jobs WHERE shipment_id=%s", (data["key"],)).fetchone()
            fields = delivery_event(data)
        cur.execute(
            *insert(
                "provider_events",
                dict(job_id=job[0], event_id=event["id"], received_at=event["received_at"], **fields),
            )
        )


def restore(cur, service, moved):
    if service == "commerce":
        commerce(cur, moved)
    elif service == "identity":
        for table in ("users", "yandex_accounts"):
            if table in moved:
                copy_matching(cur, table)
    elif "jobs" in moved:
        integrations(cur, service)
    for table in ("inbox", "exchange_errors"):
        copy_matching(cur, table)
    for table in ("outbox", "failed_messages"):
        for row in old_rows(cur.connection, table):
            body = row["body"]
            if table == "failed_messages" and str(row["id"]) != body["messageId"]:
                raise ValueError("Legacy failed message has an inconsistent ID")
            save_message(cur, body)
            fields = (
                dict(id=row["id"], target=row["target"])
                if table == "outbox"
                else dict(retries=row["retries"], due=row["due"])
            )
            cur.execute(*insert(table, dict(message_id=body["messageId"], **fields)))
    # Old sequences can be ahead of MAX(id) after deletions or aborted transactions.
    seqs = cur.execute(
        "SELECT sequencename,last_value FROM pg_sequences WHERE schemaname='forma_previous'"
    ).fetchall()
    for seq, last in seqs:
        if last is None:
            continue
        if not cur.execute("SELECT to_regclass(%s) IS NOT NULL", ("public." + seq,)).fetchone()[0]:
            raise RuntimeError("Missing replacement sequence " + seq)
        cur.execute(
            "SELECT setval(%s,greatest(%s,coalesce(pg_sequence_last_value(%s::regclass),1)))",
            ("public." + seq, last, "public." + seq),
        )
    # Also support restored tables with explicit IDs above the old sequence's last value.
    identities = cur.execute("""SELECT table_name,column_name,pg_get_serial_sequence('public.'||table_name,column_name)
        FROM information_schema.columns WHERE table_schema='public' AND is_identity='YES'""").fetchall()
    if service == "commerce":
        identities.extend(
            [
                ("shipments", "delivery_id", "public.delivery_number"),
                ("payment_attempts", "payment_id", "public.payment_number"),
            ]
        )
    for table, field, seq in identities:
        cur.execute(
            sql.SQL(
                "SELECT setval(%s,greatest(max({}),coalesce(pg_sequence_last_value(%s::regclass),1))) "
                "FROM {} HAVING count(*)>0"
            ).format(sql.Identifier(field), sql.Identifier(table)),
            (seq, seq),
        )
    cur.execute(
        sql.SQL("DROP TABLE {}").format(
            sql.SQL(",").join(sql.Identifier("forma_previous", t) for t in moved)
        )
    )
    if service == "commerce" and "orders" in moved:
        cur.execute("DROP SEQUENCE forma_previous.delivery_number, forma_previous.payment_number")
    cur.execute("DROP SCHEMA forma_previous")
