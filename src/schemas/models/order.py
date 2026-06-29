from datetime import datetime
from decimal import Decimal
from pydantic import BaseModel, Field
from typing import Optional

from src.config.constants import OrderStatus


class Order(BaseModel):
    customer_id: str = Field(..., description="customer ID")
    order_id: str = Field(..., description="order ID")
    amount: Optional[Decimal] = Field(..., description="order amount")
    delivery_address: str = Field(..., description="delivery address")
    delivery_coordinates: tuple[float, float] = Field(
        ...,
        description="deliver address coordinates as [longitude, latitude]",
        examples=[[-112.1129, 36.0544]]
    )
    warehouse_id: Optional[str] = Field(..., description="warehouse ID")
    status: Optional[OrderStatus] = Field(..., description="order status")
    order_items: Optional[dict[str, int]] = Field(..., description="Order Items", default=None)
    payment_id: Optional[str] = Field(..., description="payment information")
    created_at: datetime = Field(..., description="When the order was created (not necessarily fulfilled).")



