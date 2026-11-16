"""Проверки учебного примера, не приёмочные испытания магазина."""
import unittest
from decimal import Decimal
from src.order_total_example import calculate_total

class TotalExampleTests(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(calculate_total([]), Decimal("0.00"))
    def test_decimal_arithmetic(self):
        self.assertEqual(calculate_total([("0.10", 3), ("12.50", 2)]), Decimal("25.30"))
    def test_invalid_quantity(self):
        for quantity in (0, -1, 1.5, True):
            with self.subTest(quantity=quantity), self.assertRaises(ValueError):
                calculate_total([("1.00", quantity)])
    def test_invalid_price(self):
        for price in ("-1", "NaN", "Infinity"):
            with self.subTest(price=price), self.assertRaises(ValueError):
                calculate_total([(price, 1)])

if __name__ == "__main__":
    unittest.main()
