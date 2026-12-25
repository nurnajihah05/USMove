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
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    accuracy_m: Optional[float] = Field(None, ge=0)

# DRIVER BOOKING RESPONSE
class BookingDecisionRequest(BaseModel):
    action: Literal["accept", "reject"]
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    accuracy_m: Optional[float] = Field(None, ge=0)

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
    passenger_name: str
    driver_name: str
    seats_booked: int
    estimated_fare: Decimal
    finalized_fare: Optional[Decimal] = None
    status: BookingStatus
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    trip_arrived_at: Optional[datetime] = None
    cancellation_requested_at: Optional[datetime] = None


class PenaltyCheckoutResponse(BaseModel):
    requires_penalty: bool = True
    penalty_amount: Decimal
    checkout_url: str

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
    payment_type: str = "Fare"
    reference: Optional[str] = None
    recorded_at: Optional[datetime] = None
    created_at: Optional[datetime] = None

# SMART TRIP MATCHMAKING REQUEST
class TripMatchRequest(BaseModel):
    pickup_lat: float = Field(..., ge = -90, le = 90)
    pickup_lng: float = Field(..., ge = -180, le = 180)

    destination_lat: float = Field(..., ge = -90, le = 90)
    destination_lng: float = Field(..., ge = -180, le = 180)

    preferred_departure_datetime: datetime

    seats_needed: int = Field(..., ge = 1, le = 7)

    pickup_radius_km: float = Field(default = 2.0, gt = 0, le = 50)
    destination_radius_km: float = Field(default = 3.0, gt = 0, le = 50)
    departure_window_hours: float = Field(default = 2.0, gt = 0, le = 24)

# SMART TRIP MATCHMAKING RESPONSE
class TripMatchResponse(BaseModel):
    model_config = ConfigDict(from_attributes = True)

    trip_id: int
    driver_id: int

    origin: str
    destination: str

    departure_datetime: datetime

    total_seats: int
    available_seats: int
    
    total_fare: Decimal
    estimated_fare_per_seat: Decimal

    pickup_distance_km: float
    destination_distance_km: float

    time_difference_minutes: float
    match_score: float

# MANUAL PAYMENT REQUEST
class ManualPaymentCreateRequest(BaseModel):
    method: Literal[
        "Cash",
        "Bank Transfer",
        "DuitNow QR",
        "E-Wallet"
    ]
    reference: Optional[str] = Field(default = None, max_length = 100)

# DRIVER BANK DETAILS
class BankDetailsRequest(BaseModel):
    bank_name: str = Field(min_length = 2, max_length = 60)
    bank_account_number: str = Field(min_length = 6, max_length = 30, pattern = r"^[0-9 -]+$")
    bank_account_holder: str = Field(min_length = 2, max_length = 120)

class BankDetailsResponse(BaseModel):
    model_config = ConfigDict(from_attributes = True)

    bank_name: Optional[str] = None
    bank_account_number: Optional[str] = None
    bank_account_holder: Optional[str] = None