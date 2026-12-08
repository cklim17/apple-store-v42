from typing import Literal

from pydantic import Field
from shared.provider_event import ProviderEvent


class Result(ProviderEvent):
    kind: Literal["payment", "refund"]
    amount: int = Field(strict=True, gt=0)
    currency: Literal["RUB"]
    status: Literal["pending", "succeeded", "declined"]
    url: str | None = None
    original_payment: str | None = None
