"""QA-03 using actual PostgreSQL inside the Commerce container."""

import asyncio
from uuid import uuid4

from commerce.adapters import PgStore
from commerce.app import checkout
from commerce.dto import Checkout
from shared.db import connect, fetch_one


class InterruptedCheckout(Exception):
    pass


class InterruptibleStore(PgStore):
    def __init__(self, db, interrupt_after):
        super().__init__(db)
        self.interrupt_after = interrupt_after

    def interrupt(self, stage):
        if self.interrupt_after == stage:
            raise InterruptedCheckout

    async def inventory(self, *args, **kwargs):
        await super().inventory(*args, **kwargs)
        self.interrupt("reserve")

    async def new_order(self, *args, **kwargs):
        order = await super().new_order(*args, **kwargs)
        self.interrupt("order")
        return order

    async def save_cart(self, *args, **kwargs):
        await super().save_cart(*args, **kwargs)
        self.interrupt("cart")


async def main():
    async with connect() as db, db.transaction(force_rollback=True):
        repo = PgStore(db)
        marker = uuid4().hex
        category = await repo.create_category("QA-03-" + marker)
        product = await fetch_one(
            db,
            """INSERT INTO products(category_id,sku,name,description,price,stock,active)
                   VALUES(%s,%s,'QA-03','Тест транзакции',100,1,true) RETURNING id""",
            (category["id"], marker),
        )
        item = product["id"]
        uid = int(marker[:12], 16)
        cart = await repo.cart(uid)
        cart["items"][str(item)] = 1
        await repo.save_cart(cart)
        before = await repo.cart(uid)
        snapshot = await fetch_one(
            db, "SELECT count(*) AS n FROM orders WHERE user_id!=%s", (uid,)
        )
        for stage in ("reserve", "order", "cart"):
            transaction = Checkout(
                key=uuid4(),
                version=before["version"],
                prices={item: 100},
                address={
                    "city": "Город",
                    "street": "Улица",
                    "house": "1",
                    "recipient": "Тест",
                    "phone": "+79990000000",
                },
            )
            try:
                async with db.transaction():
                    await checkout(InterruptibleStore(db, stage), uid, transaction)
            except InterruptedCheckout:
                pass
            else:
                raise AssertionError(f"checkout was not interrupted after {stage}")
            assert await repo.cart(uid) == before
            row = (await repo.products([item]))[item]
            assert (row["stock"], row["reserved"]) == (1, 0)
            assert not await repo.orders(uid)
            assert not await fetch_one(
                db, "SELECT 1 FROM operations WHERE key=%s", (transaction.key,)
            )
            assert snapshot == await fetch_one(
                db, "SELECT count(*) AS n FROM orders WHERE user_id!=%s", (uid,)
            )
            print(f"QA-03 rollback after {stage}: OK", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
