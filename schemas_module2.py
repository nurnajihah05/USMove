from datetime import datetime
from decimal import Decimal
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from models import TripStatus


class TripCreateRequest(BaseModel):
    origin: str = Field(..., min_length=2, max_length=255)
    destination: str = Field(..., min_length=2, max_length=255)
    origin_lat: Optional[float] = Field(None, ge=-90, le=90)
    origin_lng: Optional[float] = Field(None, ge=-180, le=180)
    destination_lat: Optional[float] = Field(None, ge=-90, le=90)
    destination_lng: Optional[float] = Field(None, ge=-180, le=180)
    departure_datetime: datetime
    available_seats: int = Field(..., ge=1, le=7)
    total_fare: Decimal = Field(..., ge=0, max_digits=10, decimal_places=2)

    @model_validator(mode="after")
    def validate_route(self):
        coordinates = (
            self.origin_lat,
            self.origin_lng,
            self.destination_lat,
            self.destination_lng,
        )
        if any(value is not None for value in coordinates) and any(
            value is None for value in coordinates
        ):
            raise ValueError("Provide coordinates for both trip locations.")

        if all(value is None for value in coordinates):
            same_location = self.origin.strip().lower() == self.destination.strip().lower()
        else:
            same_location = (
                self.origin_lat == self.destination_lat
                and self.origin_lng == self.destination_lng
            )
        if same_location:
            raise ValueError("Origin and destination must be different.")
        return self


class TripStatusRequest(BaseModel):
    status: TripStatus
    # Driver's current position, sent with Start/Complete trip so the location check passes
    latitude: Optional[float] = Field(None, ge=-90, le=90)
    longitude: Optional[float] = Field(None, ge=-180, le=180)
    accuracy_m: Optional[float] = Field(None, ge=0)

    @field_validator("status", mode="before")
    @classmethod
    def accept_legacy_canceled_spelling(cls, value):
        if isinstance(value, str) and value.casefold() == "canceled":
            return TripStatus.CANCELLED
        return value


class TripResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    trip_id: int
    driver_id: int
    driver_name: str
    vehicle_model: Optional[str] = None
    vehicle_plate: Optional[str] = None
    origin: str
    destination: str
    origin_lat: Optional[float] = None
    origin_lng: Optional[float] = None
    destination_lat: Optional[float] = None
    destination_lng: Optional[float] = None
    departure_datetime: datetime
    total_seats: int
    available_seats: int
    total_fare: Decimal
    estimated_fare_per_passenger: Decimal
    status: TripStatus
    arrived_at: Optional[datetime] = None
    driver_rating_average: Optional[float] = None
    driver_review_count: int = 0
    match_score: Optional[float] = None
    match_label: Optional[str] = None
    match_reasons: list[str] = []
    created_at: Optional[datetime] = None


class DriverLocationUpdateRequest(BaseModel):
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    accuracy_m: Optional[float] = Field(None, ge=0)


class DriverLocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    trip_id: int
    latitude: float
    longitude: float
    accuracy_m: Optional[float] = None
    updated_at: datetime
    trip_status: Optional[str] = None  # set when the driver shares their location
    auto_change: Optional[str] = None  # "arrived", "started" or "completed" when GPS moved the trip forward
