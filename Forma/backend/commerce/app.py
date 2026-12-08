import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

from shared.contracts import Actor, Events, Problem
from shared.permissions import Permission

from .domain import DELIVERY_STEPS, ensure_quantity, require_state, snapshot, total
from .dto import MAX_QUANTITY, CartMerge, Checkout, StaffOrder
from .ports import Store


async def cart_view(repo: Store, uid: int):
    cart = await repo.cart(uid)
    products = await repo.products(list(map(int, cart["items"])))
    lines = []
    for key, quantity in cart["items"].items():
        p = products[int(key)]
        lines.append(
            dict(
                snapshot(p, quantity),
                available=p["stock"] - p["reserved"],
                active=p["active"],
            )
        )
    return {"version": cart["version"], "items": lines, "total": total(lines)}


async def set_item(repo: Store, uid: int, pid: int, quantity: int | None):
    cart = await repo.cart(uid)
    if quantity is None:
        cart["items"].pop(str(pid), None)
    else:
        p = (await repo.products([pid])).get(pid)
        if not p:
            raise Problem(404, "Товар не найден")
        ensure_quantity(p, quantity)
        cart["items"][str(pid)] = quantity
    await repo.save_cart(cart)
    return await cart_view(repo, uid)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


async def merge_cart(repo: Store, uid: int, data: CartMerge):
    cart = await repo.cart(uid)
    key = str(data.key)
    fingerprint = digest(["cart/merge", data.items])
    previous = await repo.prior(uid, key, fingerprint)
    if previous is None:
        products = await repo.products(list(data.items))
        adjusted = False
        changed = False
        for pid, requested in data.items.items():
            product = products.get(pid)
            current = cart["items"].get(str(pid), 0)
            available = (
                product["stock"] - product["reserved"]
                if product and product["active"]
                else 0
            )
            added = max(0, min(requested, min(available, MAX_QUANTITY) - current))
            if added:
                cart["items"][str(pid)] = current + added
                changed = True
            adjusted |= added < requested
        if changed:
            await repo.save_cart(cart)
        previous = {"adjusted": adjusted}
        await repo.remember(uid, key, fingerprint, previous, "merge")
    return {"cart": await cart_view(repo, uid), **previous}


async def checkout(repo: Store, uid: int, data: Checkout):
    cart = await repo.cart(uid)
    key = str(data.key)
    fingerprint = digest(data.model_dump(mode="json"))
    if prior := await repo.prior(uid, key, fingerprint):
        return prior
    if not cart["items"] or cart["version"] != data.version:
        raise Problem(409, "Состав корзины изменился. Проверьте заказ ещё раз")
    products = await repo.products(list(map(int, cart["items"])), lock=True)
    if data.prices != {pid: p["price"] for pid, p in products.items()}:
        raise Problem(409, "Цена изменилась. Подтвердите обновлённую сумму")
    items = {int(pid): qty for pid, qty in cart["items"].items()}
    result = await reserve_order(repo, uid, products, items, data.address.model_dump())
    cart["items"].clear()
    await repo.save_cart(cart)
    await repo.remember(uid, key, fingerprint, result, "checkout")
    return result


async def reserve_order(repo: Store, uid: int, products, items, address):
    if products.keys() != items.keys():
        raise Problem(409, "Один из товаров больше недоступен")
    lines = []
    for pid, product in products.items():
        ensure_quantity(product, items[pid])
        lines.append(snapshot(product, items[pid]))
    await repo.inventory(lines, reserved=1)
    order = await repo.new_order(uid, lines, total(lines), address)
    return {"id": order["id"], "deadline": order["deadline"].isoformat()}


async def staff_checkout(repo: Store, staff_id: int, data: StaffOrder):
    key = str(data.key)
    fingerprint = digest(["staff-order", data.model_dump(mode="json")])
    if prior := await repo.prior(staff_id, key, fingerprint):
        return prior
    products = await repo.products(list(data.items), lock=True)
    result = await reserve_order(repo, data.user_id, products, data.items, data.address.model_dump())
    await repo.remember(staff_id, key, fingerprint, result, "staff_checkout")
    return result


async def revise_order_items(repo: Store, order, items):
    current = {line["id"]: line for line in order["items"]}
    if items == {pid: line["quantity"] for pid, line in current.items()}:
        return
    if order["state"] != "awaiting" or order["attempts"] or order["deadline"] <= datetime.now(UTC):
        raise Problem(409, "Состав можно изменить только до первой попытки оплаты")
    ids = current.keys() | items.keys()
    products = await repo.products(list(ids), lock=True)
    if products.keys() != ids:
        raise Problem(409, "Один из товаров больше недоступен")
    release, add = [], []
    for pid, product in products.items():
        delta = items.get(pid, 0) - current.get(pid, {}).get("quantity", 0)
        if delta > 0:
            ensure_quantity(product, delta)
            add.append({"id": pid, "quantity": delta})
        elif delta < 0:
            release.append({"id": pid, "quantity": -delta})
    await repo.inventory(release, reserved=-1)
    await repo.inventory(add, reserved=1)
    order["items"] = [
        dict(current[pid], quantity=qty) if pid in current else snapshot(products[pid], qty)
        for pid, qty in items.items()
    ]
    order["total"] = total(order["items"])


async def refund(order, attempt, events):
    if attempt["refund"] != "none":
        return
    attempt["refund"] = "requested"
    payload = {
        "order_id": order["id"],
        "attempt_id": attempt["id"],
        "external_id": attempt["external_id"],
        "amount": order["total"],
        "currency": "RUB",
    }
    if "payment_id" in attempt:
        payload["payment_id"] = attempt["payment_id"]
    await events.emit("payments", "RefundRequested", attempt["id"], payload)


async def cancel(repo: Store, events: Events, order):
    require_state(order, "awaiting", "paid")
    order["state"] = "cancelled"
    await repo.inventory(order["items"], reserved=-1)
    for attempt in order["attempts"].values():
        if attempt["status"] == "succeeded":
            await refund(order, attempt, events)


async def command(
    repo: Store, events: Events, who: Actor, oid: int, action: str, key: str
):
    staff = action in {"process", "ship"}
    permission = {
        "process": Permission.ORDERS_MANAGE,
        "ship": Permission.ORDERS_MANAGE,
        "pay": Permission.ORDERS_PAY_OWN,
        "cancel": Permission.ORDERS_CANCEL_OWN,
    }[action]
    if not who.can(permission):
        raise Problem(403, "Недостаточно прав")
    order = await repo.order(oid)
    if order.get("archived_at"):
        raise Problem(404, "Заказ не найден")
    if not staff and order["user_id"] != who.id:
        raise Problem(404, "Заказ не найден")
    fingerprint = digest([action, oid])
    if prior := await repo.prior(who.id, key, fingerprint):
        return prior
    result = {"id": oid}
    if action == "cancel":
        if order["state"] in {"processing", "shipped", "completed"}:
            raise Problem(409, "Обработка уже началась. Отменить заказ нельзя")
        await cancel(repo, events, order)
    elif action == "pay":
        require_state(order, "awaiting")
        if order["deadline"] <= datetime.now(UTC):
            raise Problem(409, "Срок оплаты истёк")
        attempt = next(
            (p for p in order["attempts"].values() if p["status"] == "pending"), None
        )
        if not attempt:
            aid = str(uuid4())
            attempt = {
                "id": aid,
                "payment_id": await repo.payment_number(),
                "created_at": datetime.now(UTC).isoformat(),
                "status": "pending",
                "refund": "none",
                "external_id": None,
                "url": None,
            }
            order["attempts"][aid] = attempt
            await events.emit(
                "payments",
                "PaymentRequested",
                aid,
                {
                    "order_id": oid,
                    "user_id": order["user_id"],
                    "attempt_id": aid,
                    "payment_id": attempt["payment_id"],
                    "amount": order["total"],
                    "currency": "RUB",
                    "deadline": order["deadline"].isoformat(),
                },
            )
        result["attempt_id"] = attempt["id"]
        if "payment_id" in attempt:
            result["payment_id"] = attempt["payment_id"]
    elif action == "process":
        require_state(order, "paid")
        order["state"] = "processing"
    elif action == "ship":
        require_state(order, "processing")
        ship = order["shipment"]
        if not ship["requested"]:
            ship["requested"] = True
            await events.emit(
                "delivery",
                "DeliveryRequested",
                ship["id"],
                {
                    "order_id": oid,
                    "shipment_id": ship["id"],
                    "delivery_id": ship["delivery_id"],
                    "items": order["items"],
                    "address": order["address"],
                },
            )
    else:
        raise Problem(404, "Неизвестное действие")
    await repo.save_order(order)
    await repo.remember(who.id, key, fingerprint, result, action)
    return result


async def apply_event(repo: Store, events: Events, kind: str, data: dict):
    if kind == "UserRegistered":
        await repo.cart(data["user_id"])
        return
    order = await repo.order(data["order_id"])
    if kind == "DeliveryChanged":
        ship = order["shipment"]
        seq = data["seq"]
        if data["shipment_id"] != ship["id"]:
            raise ValueError("Unexpected shipment")
        if "delivery_id" in data and data["delivery_id"] != ship.get("delivery_id"):
            raise ValueError("Delivery ID mismatch")
        if seq <= ship["seq"]:
            return
        if seq != ship["seq"] + 1 or DELIVERY_STEPS[seq] != data["status"]:
            raise ValueError("Delivery sequence gap")
        if seq == 2:
            require_state(order, "processing")
            await repo.inventory(order["items"], reserved=-1, physical=-1)
            order["state"] = "shipped"
        elif seq == 4:
            require_state(order, "shipped")
            order["state"] = "completed"
        ship.update(status=data["status"], seq=seq, external_id=data["external_id"])
    else:
        attempt = order["attempts"][data["attempt_id"]]
        if data["amount"] != order["total"] or data["currency"] != "RUB":
            raise ValueError("Payment amount or currency mismatch")
        if attempt["external_id"] not in (None, data["external_id"]):
            raise ValueError("Payment ID mismatch")
        if "payment_id" in data and data["payment_id"] != attempt.get("payment_id"):
            raise ValueError("Payment number mismatch")
        attempt["external_id"] = data["external_id"]
        if kind == "PaymentAttemptChanged":
            if attempt["status"] == "pending":
                attempt.update(status=data["status"], url=data.get("url"))
        elif kind == "PaymentSucceeded":
            if attempt["status"] == "succeeded":
                return
            attempt.update(status="succeeded", url=None)
            if "event_id" in data:
                attempt.update(
                    event_id=data["event_id"], confirmed_at=data["event_time"]
                )
            if order["state"] == "awaiting" and order["deadline"] > datetime.now(UTC):
                order["state"] = "paid"
            else:
                if order["state"] == "awaiting":
                    await cancel(repo, events, order)
                await refund(order, attempt, events)
        elif kind == "RefundChanged":
            if attempt["refund"] != "refunded":
                attempt["refund"] = data["status"]
                attempt["refund_id"] = data.get("refund_id")
        else:
            raise ValueError("Unknown event")
    await repo.save_order(order)
