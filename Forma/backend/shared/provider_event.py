from pydantic import AwareDatetime, BaseModel, Field


class ProviderEvent(BaseModel):
    """Fields shared by the payment and delivery adapters."""

    event_id: str = Field(min_length=1, max_length=150)
    key: str = Field(min_length=1, max_length=150)
    order_id: int = Field(gt=0)
    external_id: str = Field(min_length=1, max_length=150)
    time: AwareDatetime
