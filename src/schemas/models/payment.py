from datetime import datetime
from decimal import Decimal
from pydantic import BaseModel, Field
from typing import Optional

from src.config.constants import PaymentStatus


class Payment(BaseModel):
    payment_id: Optional[str] = Field(..., description="The payment ID")
    customer_id: str = Field(..., description="The customer ID")
    external_payment_id: Optional[str] = Field(..., description="The payment ID as returned from the external payment service", default=None)
    status: PaymentStatus = Field(..., description="Payment status")
    amount: Optional[Decimal] = Field(..., description="Payment amount")
    description: Optional[str] = Field(..., description="Payment description")
    created_at: Optional[datetime] = Field(..., description="When the payment was created (not necessarily settled).")
