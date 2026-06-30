from pydantic import BaseModel, Field, field_validator
from src.utils.validation_utils import validate_coordinates

class Warehouse(BaseModel):
    warehouse_id: str = Field(..., description="Warehouse ID")
    address: str = Field(..., description="Warehouse Address")
    location: tuple[float, float] = Field(
        ...,
        description="Warehouse address coordinates as [longitude, latitude]",
        examples=[[-112.1129, 36.0544]]
    )

    @field_validator("location")
    @classmethod
    def validate_coordinates(cls, v: tuple[float, float]) -> tuple[float, float]:
        return validate_coordinates(v)