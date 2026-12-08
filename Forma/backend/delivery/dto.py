from typing import Literal

from pydantic import Field
from shared.provider_event import ProviderEvent


class Status(ProviderEvent):
    kind: Literal["delivery"]
    seq: int = Field(ge=1, le=4)
    status: Literal["accepted", "handed", "transit", "delivered"]
