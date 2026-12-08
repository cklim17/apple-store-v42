from typing import Protocol

from shared.contracts import Jobs


class PaymentLedger(Jobs, Protocol):
    """Attempts and refunds are uniquely identified by (kind, operation key)."""

    async def latest_refund(self, attempt: str) -> dict: ...
