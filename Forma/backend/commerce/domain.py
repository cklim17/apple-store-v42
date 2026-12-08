from shared.contracts import Problem


def ensure_quantity(product: dict, quantity: int):
    if not product["active"]:
        raise Problem(409, f"Товар «{product['name']}» скрыт из каталога")
    available = product["stock"] - product["reserved"]
    if quantity > available:
        raise Problem(409, f"«{product['name']}»: доступно {available} шт.")


def require_state(order, *states):
    if order["state"] not in states:
        raise Problem(409, "Действие недоступно в текущем состоянии заказа")


def snapshot(product, quantity):
    return {
        "id": product["id"],
        "name": product["name"],
        "price": product["price"],
        "quantity": quantity,
        "image": product.get("image", ""),
    }


def total(lines):
    return sum(line["price"] * line["quantity"] for line in lines)


DELIVERY_STEPS = ("new", "accepted", "handed", "transit", "delivered")
