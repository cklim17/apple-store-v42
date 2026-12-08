from uuid import uuid4

from shared.rows import insert, snapshot_rows, present
from .queries import ORDERS, PRODUCTS
from shared.contracts import Problem
from shared.db import Outbox, fetch_all, fetch_one

from . import app as use


class PgStore:
    def __init__(self, db):
        self.db = db

    async def cart(self, user_id):
        await self.db.execute(
            "INSERT INTO carts(user_id) VALUES (%s) ON CONFLICT DO NOTHING", (user_id,)
        )
        cart = await fetch_one(
            self.db, "SELECT * FROM carts WHERE user_id=%s FOR UPDATE", (user_id,)
        )
        rows = await fetch_all(
            self.db,
            "SELECT product_id,quantity FROM cart_items WHERE user_id=%s ORDER BY product_id",
            (user_id,),
        )
        return dict(cart, items={str(r["product_id"]): r["quantity"] for r in rows})

    async def save_cart(self, cart):
        uid = cart["user_id"]
        items = cart["items"]
        ids = [int(k) for k in items]
        await self.db.execute(
            "DELETE FROM cart_items WHERE user_id=%s AND NOT (product_id=ANY(%s::bigint[]))",
            (uid, ids),
        )
        await self.db.execute(
            """
            INSERT INTO cart_items(user_id, product_id, quantity)
            SELECT %s,id,qty FROM unnest(%s::bigint[],%s::integer[]) AS i(id,qty)
            ON CONFLICT (user_id,product_id) DO UPDATE SET quantity=excluded.quantity
            WHERE cart_items.quantity<>excluded.quantity""",
            (uid, ids, list(items.values())),
        )
        await self.db.execute("UPDATE carts SET version=version+1 WHERE user_id=%s", (uid,))

    async def products(self, ids, lock=False):
        if lock:
            await self.db.execute(
                "SELECT id FROM products WHERE id=ANY(%s) ORDER BY id FOR UPDATE", (ids,)
            )
        rows = await fetch_all(self.db, PRODUCTS + " WHERE p.id=ANY(%s) ORDER BY p.id", (ids,))
        return {r["id"]: r for r in rows}

    async def inventory(self, items, reserved, physical=0):
        for line in sorted(items, key=lambda x: x["id"]):
            await self.db.execute(
                "UPDATE products SET reserved=reserved+%s,stock=stock+%s,version=version+1 WHERE id=%s",
                (reserved * line["quantity"], physical * line["quantity"], line["id"]),
            )

    async def new_order(self, user_id, items, total, address):
        order = await fetch_one(
            self.db,
            "INSERT INTO orders(user_id,total) VALUES(%s,%s) RETURNING id,deadline",
            (user_id, total),
        )
        await self.db.execute(
            """INSERT INTO shipments(order_id,shipment_id,delivery_id,seq,status,requested)
            VALUES(%s,%s,nextval('delivery_number'),0,'new',false)""",
            (order["id"], uuid4()),
        )
        await self.write_details(order["id"], address, items)
        return order

    async def write_details(self, oid, address, items):
        for stmt in snapshot_rows("order", "order_id", oid, address, items):
            await self.db.execute(*stmt)

    async def edit_details(self, order, address):
        oid = order["id"]
        await self.db.execute("DELETE FROM order_addresses WHERE order_id=%s", (oid,))
        await self.db.execute("DELETE FROM order_items WHERE order_id=%s", (oid,))
        await self.write_details(oid, address, order["items"])
        await self.db.execute(
            "UPDATE orders SET total=%s,version=version+1 WHERE id=%s", (order["total"], oid)
        )

    async def order(self, order_id, *, lock=True):
        if lock:
            await self.db.execute("SELECT id FROM orders WHERE id=%s FOR UPDATE", (order_id,))
        row = await fetch_one(self.db, ORDERS + " WHERE o.id=%s", (order_id,))
        if not row:
            raise Problem(404, "Заказ не найден")
        return row

    async def payment_number(self) -> int:
        row = await fetch_one(self.db, "SELECT nextval('payment_number') AS id")
        return row["id"]

    async def save_order(self, order):
        oid = order["id"]
        await self.db.execute(
            "UPDATE orders SET state=%s,version=version+1 WHERE id=%s", (order["state"], oid)
        )
        ship = order["shipment"]
        await self.db.execute(
            """UPDATE shipments SET seq=%s,status=%s,requested=%s,external_id=%s WHERE order_id=%s""",
            (ship["seq"], ship["status"], ship["requested"], ship["external_id"], oid),
        )
        for t in order["attempts"].values():
            await self.db.execute(
                *insert(
                    "payment_attempts",
                    dict(
                        id=t["id"],
                        order_id=oid,
                        payment_id=t["payment_id"],
                        created_at=t["created_at"],
                        status=t["status"],
                        refund_state=t["refund"],
                        external_id=t.get("external_id"),
                        payment_url=t.get("url"),
                        confirmed_at=t.get("confirmed_at"),
                        event_id=t.get("event_id"),
                        refund_id=t.get("refund_id"),
                    ),
                    """ON CONFLICT(id) DO UPDATE SET status=excluded.status,refund_state=excluded.refund_state,
                   external_id=excluded.external_id,payment_url=excluded.payment_url,
                   confirmed_at=excluded.confirmed_at,event_id=excluded.event_id,refund_id=excluded.refund_id""",
                )
            )

    async def prior(self, uid, key, fingerprint):
        await self.db.execute(
            "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (str(uid) + key,)
        )
        row = await fetch_one(
            self.db, "SELECT * FROM operations WHERE user_id=%s AND key=%s", (uid, key)
        )
        if row and row["fingerprint"] != fingerprint:
            raise Problem(409, "Ключ запроса уже использован для другой операции")
        if row:
            return present(
                dict(
                    id=row["result_order_id"],
                    deadline=row["result_deadline"],
                    attempt_id=row["result_attempt_id"],
                    payment_id=row["result_payment_id"],
                    adjusted=row["adjusted"],
                )
            )
        return None

    async def remember(self, uid, key, fingerprint, result, action):
        await self.db.execute(
            *insert(
                "operations",
                dict(
                    user_id=uid,
                    key=key,
                    action=action,
                    fingerprint=fingerprint,
                    result_order_id=result.get("id"),
                    result_deadline=result.get("deadline"),
                    result_attempt_id=result.get("attempt_id"),
                    result_payment_id=result.get("payment_id"),
                    adjusted=result.get("adjusted"),
                ),
            )
        )

    async def catalog(self, q, category, minimum, maximum, available, page, cursor):
        where = ["active"]
        params = []
        if q:
            where.append("strpos(lower(name), lower(%s)) > 0")
            params.append(q)
        for condition, value in [
            ("category_id=%s", category),
            ("price>=%s", minimum),
            ("price<=%s", maximum),
        ]:
            if value is not None:
                where.append(condition)
                params.append(value)
        if available:
            where.append("stock>reserved")
        condition = " AND ".join(where)
        metadata = {}
        if cursor is None:
            count = await fetch_one(
                self.db, "SELECT count(*) AS n FROM products WHERE " + condition, params
            )
            metadata = {"total": count["n"], "page": page or 1}
        else:
            condition += " AND id > %s"
            params.append(cursor)
        query = PRODUCTS + " WHERE " + condition + " ORDER BY id LIMIT 21"
        if page and page > 1:
            query += " OFFSET %s"
            params.append((page - 1) * 20)
        rows = await fetch_all(self.db, query, params)
        items = rows[:20]
        return {
            "items": [public_product(p) for p in items],
            "next_cursor": str(items[-1]["id"]) if len(rows) > 20 else None,
            **metadata,
        }

    async def categories(self):
        return await fetch_all(
            self.db, "SELECT * FROM categories WHERE archived_at IS NULL ORDER BY id"
        )

    async def orders(self, user_id=None):
        if user_id is not None:
            return await fetch_all(
                self.db,
                ORDERS
                + """ WHERE o.user_id=%s
                AND (o.archived_at IS NULL OR o.state='completed') ORDER BY o.id DESC""",
                (user_id,),
            )
        return await fetch_all(self.db, ORDERS + " WHERE o.archived_at IS NULL ORDER BY o.id DESC")

    async def stock_list(self):
        rows = await fetch_all(self.db, PRODUCTS + " WHERE p.archived_at IS NULL ORDER BY p.id")
        return [dict(row, available=row["stock"] - row["reserved"]) for row in rows]

    async def create_category(self, name):
        return await fetch_one(
            self.db, "INSERT INTO categories(name) VALUES(%s) RETURNING *", (name,)
        )

    async def change_category(self, cid, version, name=None):
        if name is None:
            category = await fetch_one(
                self.db,
                "SELECT version FROM categories WHERE id=%s AND archived_at IS NULL FOR UPDATE",
                (cid,),
            )
            if not category or category["version"] != version:
                raise Problem(409, "Категория изменилась")
            assigned = await fetch_one(
                self.db,
                "SELECT 1 FROM products WHERE category_id=%s AND archived_at IS NULL LIMIT 1",
                (cid,),
            )
            if assigned:
                raise Problem(409, "Перенесите товары в другую категорию или архивируйте их")
            row = await fetch_one(
                self.db,
                "UPDATE categories SET archived_at=now(),version=version+1 WHERE id=%s RETURNING id",
                (cid,),
            )
        else:
            row = await fetch_one(
                self.db,
                """UPDATE categories SET name=%s,version=version+1
                WHERE id=%s AND version=%s AND archived_at IS NULL RETURNING *""",
                (name, cid, version),
            )
        if not row:
            raise Problem(409, "Категория изменилась")
        return row

    async def save_product(self, pid, data):
        category = await fetch_one(
            self.db,
            "SELECT id FROM categories WHERE id=%s AND archived_at IS NULL FOR SHARE",
            (data.category_id,),
        )
        if not category:
            raise Problem(409, "Выберите действующую категорию")
        values = (
            data.category_id,
            data.sku,
            data.name,
            data.description,
            data.image,
            data.price,
            data.stock,
            data.active,
        )
        if pid is None:
            row = await fetch_one(
                self.db,
                """INSERT INTO products(category_id,sku,name,description,image,price,stock,active)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
                values,
            )
            return await self.set_specs(row, data.specs)
        row = (await self.products([pid], lock=True)).get(pid)
        if not row:
            raise Problem(404, "Товар не найден")
        if row["archived_at"] or row["version"] != data.version:
            raise Problem(409, "Товар изменился. Откройте актуальную версию")
        if data.stock < row["reserved"]:
            raise Problem(409, f"На складе уже зарезервировано {row['reserved']} шт.")
        row = await fetch_one(
            self.db,
            """UPDATE products SET category_id=%s,sku=%s,name=%s,description=%s,
            image=%s,price=%s,stock=%s,active=%s,version=version+1 WHERE id=%s RETURNING *""",
            (*values, pid),
        )
        return await self.set_specs(row, data.specs)

    async def set_specs(self, row, specs):
        await self.db.execute("DELETE FROM product_specs WHERE product_id=%s", (row["id"],))
        names = sorted(specs)
        await self.db.execute(
            "INSERT INTO spec_keys(name) SELECT unnest(%s::text[]) ON CONFLICT DO NOTHING", (names,)
        )
        await self.db.execute(
            """INSERT INTO product_specs(product_id,spec_id,value)
            SELECT %s,k.id,s.value FROM unnest(%s::text[],%s::text[]) AS s(name,value)
            JOIN spec_keys k ON k.name=s.name""",
            (row["id"], names, [specs[n] for n in names]),
        )
        return dict(row, specs=specs)


def public_product(p):
    return {
        k: v
        for k, v in dict(p, available=p["stock"] - p["reserved"]).items()
        if k not in {"stock", "reserved", "version", "active", "archived_at"}
    }


async def consume(db, events, body):
    await use.apply_event(PgStore(db), events, body["type"], body["data"])


async def tick(pool, _client):
    async with pool.connection() as db:
        orders = await fetch_all(
            db,
            """SELECT id FROM orders WHERE state='awaiting' AND deadline<=clock_timestamp()
            ORDER BY id LIMIT 32 FOR UPDATE SKIP LOCKED""",
        )
        repo = PgStore(db)
        for header in orders:
            order = await repo.order(header["id"])
            await use.cancel(repo, Outbox(db), order)
            await repo.save_order(order)
