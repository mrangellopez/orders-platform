from pydantic import BaseModel, Field, field_validator
from typing import List, Optional
from uuid import uuid4, UUID


class Inventory(BaseModel):
    warehouse_id: str = Field(..., description="Warehouse ID")
    product_id: str = Field(..., description="Product ID")
    quantity: int = Field(..., description="Quantity of product in inventory")
