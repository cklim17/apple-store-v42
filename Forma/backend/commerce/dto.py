from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Discriminator, Field, StringConstraints, Tag

Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)
]
Short = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)
]
Key = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
Value = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)
]
Amount = Annotated[int, Field(strict=True, gt=0, le=10**11)]
MAX_QUANTITY = 1_000_000
Quantity = Annotated[int, Field(strict=True, ge=1, le=MAX_QUANTITY)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CartItem(Input):
    quantity: Quantity


class Recipient(Input):
    recipient: Text
    phone: str = Field(pattern=r"^\+[0-9]{8,15}$")


class Address(Recipient):
    city: Text
    street: Text
    house: Short
    apartment: str | None = Field(default=None, min_length=1, max_length=20)
    postal: str | None = Field(default=None, pattern=r"^[0-9]{6}$")


class PickupPoint(Input):
    id: str = Field(pattern=r"^[a-zA-Z0-9._:-]{1,160}$")
    city: Text
    full_address: str = Field(min_length=1, max_length=500)


class PickupAddress(Recipient):
    pickup_point: PickupPoint


def address_kind(value):
    if isinstance(value, PickupAddress) or (
        isinstance(value, dict) and "pickup_point" in value
    ):
        return "pickup"
    return "courier"


DeliveryAddress = Annotated[
    Annotated[Address, Tag("courier")] | Annotated[PickupAddress, Tag("pickup")],
    Discriminator(address_kind),
]


class Command(Input):
    key: UUID


class Fulfillment(Command):
    action: Literal["process", "ship"]


class CartMerge(Command):
    items: dict[Annotated[int, Field(gt=0, le=2**63 - 1)], Quantity] = Field(
        min_length=1, max_length=100
    )


class Checkout(Command):
    version: int = Field(gt=0)
    prices: dict[int, Amount]
    address: DeliveryAddress


OrderItems = Annotated[dict[Annotated[int, Field(gt=0, le=2**63 - 1)], Quantity], Field(min_length=1, max_length=50)]


class StaffOrder(Command):
    user_id: int = Field(gt=0, le=2**63 - 1)
    items: OrderItems
    address: DeliveryAddress


class OrderEdit(Input):
    version: int = Field(gt=0)
    address: DeliveryAddress
    items: OrderItems | None = None


class Category(Input):
    name: Key
    version: int | None = Field(default=None, gt=0)


class Product(Input):
    sku: str = Field(min_length=1, max_length=64)
    category_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=5000)
    specs: dict[Key, Value] = Field(max_length=60)
    image: str = Field(
        default="", max_length=2000, pattern=r"^(|/products/[\w.-]+|https://[^\s]+)$"
    )
    price: Amount
    stock: int = Field(strict=True, ge=0, le=1000000)
    active: bool = False
    version: int | None = Field(default=None, gt=0)
