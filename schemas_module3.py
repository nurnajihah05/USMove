from datetime import datetime
from decimal import Decimal
from typing import Optional, Literal
from pydantic import BaseModel, Field, ConfigDict
from models import BookingStatus, PaymentStatus

# BOOKING REQUEST
class BookingCreateRequest(BaseModel):
    trip_id: int = Field(..., gt = 0)
    seats_booked: int = Field(
        ...,
        gt = 0,
        le = 7,
        description = "Number of seats requested"
    )

# DRIVER BOOKING RESPONSE
class BookingDecisionRequest(BaseModel):
    action: Literal["accept", "reject"]

# BOOKING CANCELLATION
class BookingCancellationRequest(BaseModel):
    reason: Optional[str] = Field(
        default = None,
        max_length = 255
    )

# BOOKING RESPONSE
class BookingResponse(BaseModel):
    model_config = ConfigDict(from_attributes = True)
    booking_id: int
    trip_id: int
    passenger_id: int
    seats_booked: int
    estimated_fare: Decimal
    finalized_fare: Optional[Decimal] = None
    status: BookingStatus
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

# PAYMENT REQUEST
class PaymentCreateRequest(BaseModel):
    method: Literal[
        "Cash",
        "Debit Card",
        "E-Wallet",
        "Online Banking"
    ]

# PAYMENT RESPONSE
class PaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes = True)

    payment_id: int
    booking_id: int
    amount: Decimal
    method: str
    status: PaymentStatus
    recorded_at: Optional[datetime] = None
    created_at: Optional[datetime] = None