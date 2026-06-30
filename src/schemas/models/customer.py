from pydantic import BaseModel, Field, field_validator

from src.utils.validation_utils import validate_coordinates


class Customer(BaseModel):
    customer_id: str = Field(..., description="customer ID")
    name: str = Field(..., description="Full customer name")
    address: str = Field(..., description="Saved customer address")
    location: tuple[float, float] = Field(
        ...,
        description="Customer address coordinates as [longitude, latitude]",
        examples=[[-112.1129, 36.0544]]
    )

    @field_validator("location")
    @classmethod
    def validate_coordinates(cls, v: tuple[float, float]) -> tuple[float, float]:
        return validate_coordinates(v)
