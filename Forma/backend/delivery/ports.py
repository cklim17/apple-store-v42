from typing import Protocol

from shared.contracts import Jobs


class Shipments(Jobs, Protocol):
    """The stored cursor is the last contiguous carrier event for a shipment."""
