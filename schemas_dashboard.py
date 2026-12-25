from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class PassengerSummary(BaseModel):
    completed_trips: int
    upcoming_bookings: int
    cancelled_bookings: int
    distance_travelled_km: float


class DriverSummary(BaseModel):
    completed_trips: int
    upcoming_trips: int
    cancelled_trips: int
    distance_driven_km: float


class PersonalDashboardResponse(BaseModel):
    user_id: int
    role:str
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    as_passenger: PassengerSummary
    as_driver: Optional[DriverSummary] = None


class BookingHistoryItem(BaseModel):
    booking_id: int
    trip_id: int
    origin:  str
    destination: str
    departure_datetime: datetime
    seats_booked: int
    estimated_fare: float
    finalized_fare: Optional[float] = None
    trip_status: str
    driver_arrived_at: Optional[datetime] = None
    booking_status: str
    payment_status: str


class DriverTripItem(BaseModel):
    trip_id: int
    origin: str
    destination: str
    departure_datetime: datetime
    status: str
    total_seats: int
    seats_occupied: int
    passenger_count: int
    total_fare: float
    fare_per_passenger: float
    distance_km: Optional[float] = None


class DriverEarningsResponse(BaseModel):
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    trips_count: int
    total_expected_fare: float
    payments_received: float
    outstanding_balance: float


class TrendPoint(BaseModel):
    date:date
    trips_offered: int
    bookings_completed: int


class AdminOverviewResponse(BaseModel):
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    trips_offered: int
    passengers_matched: int
    seats_occupied: int
    completed_bookings: int
    cancelled_bookings: int
    shared_distance_km: float
    trends: List[TrendPoint]


class ReviewCreateRequest(BaseModel):
    rating: int = Field(..., ge=1, le=5)
    comment: str = Field(..., min_length=1, max_length=1000)

    @field_validator("comment")
    @classmethod
    def normalize_comment(cls, value: str) -> str:
        comment = value.strip()
        if not comment:
            raise ValueError("A review comment is required.")
        return comment


class ReviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    review_id: int
    booking_id: int
    passenger_id: int
    driver_id: int
    rating: int
    comment: str
    flagged_at: Optional[datetime] = None
    created_at: datetime


class AdminReviewResponse(ReviewResponse):
    passenger_name: str
    driver_name: str


class ReviewFlagRequest(BaseModel):
    reason: str = Field(..., min_length=1, max_length=255)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        reason = value.strip()
        if not reason:
            raise ValueError("A moderation reason is required.")
        return reason

