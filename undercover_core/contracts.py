"""Request types shared by FastAPI and the agent."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

Concurrency = Annotated[int, Field(strict=True, ge=1, le=25)]
Benefit = Literal[
    "trip_cancellation",
    "trip_interruption",
    "trip_delay",
    "baggage_delay",
    "baggage",
    "passport",
    "emergency_medical",
]


class RunStart(BaseModel):
    concurrency: Concurrency
    dataset: Literal["queue", "evaluation", "held_out"]
    tiny: bool


class Review(BaseModel):
    approved: bool
    reason: str


class Actor(BaseModel):
    handler_id: str


class Resolve(Actor, Review):
    pass


class Line(BaseModel):
    """One covered item or expense on a claim."""

    description: str = Field(description="What the item or expense is")
    amount: float = Field(
        ge=0, allow_inf_nan=False, description="Total claimed for the line in USD"
    )
    quantity: int = Field(
        default=1, ge=1, description="Number of items. A pair or set counts as one."
    )
    kind: Literal[
        "item", "electronics", "cash", "expense", "hotel", "meals_without_receipts"
    ] = Field(
        description=(
            "item: a belonging, or a pair or set that counts as one item. "
            "electronics: phone, tablet, laptop, camera, lens, e-reader or smartwatch. "
            "cash: cash that was lost or stolen. "
            "expense: other receipted costs such as medical bills, meals or fees. "
            "hotel: a hotel during a trip delay. "
            "meals_without_receipts: meals during a trip delay with no receipts."
        )
    )
    nights: int = Field(
        default=0, ge=0, description="For a hotel, the number of nights"
    )
    hours: float = Field(
        default=0,
        ge=0,
        description="For meals without receipts, the length of the delay in hours",
    )
