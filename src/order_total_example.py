"""Учебный пример. Не является реализацией интернет-магазина."""
from decimal import Decimal

def calculate_total(items):
    total = Decimal("0.00")
    for price, quantity in items:
        price = Decimal(str(price))
        if not price.is_finite() or price < 0:
            raise ValueError("price must be finite and non-negative")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
            raise ValueError("quantity must be a positive integer")
        total += price * quantity
    return total.quantize(Decimal("0.01"))
