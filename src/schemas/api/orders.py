from datetime import datetime
from decimal import Decimal
from pydantic import BaseModel, Field, field_validator
from typing import Optional

from src.config.constants import OrderStatus
from src.schemas.models.order import Order
import src.utils.validation_utils as ValidationUtils

class CreateOrderRequest(BaseModel):
    customer_id: str = Field(..., description="The ID of the customer placing the order")
    delivery_address: Optional[str] = Field(..., description="The delivery address; If none provide, use customer default address.")
    card_number: str = Field(..., description="16-digit Card Number to be used for the order")
    order_items: dict[str, int] = Field(..., description="Order Items")

    @field_validator("order_items")
    @classmethod
    def validate_order_items(cls, v: dict[str, int]) -> dict[str, int]:
        return ValidationUtils.validate_order_items(v)

    @field_validator("card_number")
    @classmethod
    def validate_card_number(cls, v: str) -> str:
        return ValidationUtils.validate_card_number(v)


class ListOrdersOrder(BaseModel):
    order_id: str = Field(..., description="order ID")
    amount: Optional[Decimal] = Field(..., description="order amount")
    delivery_address: str = Field(..., description="delivery address")
    warehouse_id: Optional[str] = Field(..., description="warehouse ID")
    status: Optional[OrderStatus] = Field(..., description="order status")
    payment_id: Optional[str] = Field(..., description="payment information")
    created_at: datetime = Field(..., description="When the order was created (not necessarily fulfilled).")

class ListOrdersResponse(BaseModel):
    customer_id: str = Field(..., description="customer ID")
    orders: list[ListOrdersOrder] = Field(..., description="List of orders")
    pagination_token: Optional[str] = Field(None, description="The next pagination token")
