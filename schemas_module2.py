from datetime import datetime
from decimal import Decimal
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator

from models import TripStatus


class TripCreateRequest(BaseModel):
    origin: str = Field(..., min_length=2, max_length=255)
    destination: str = Field(..., min_length=2, max_length=255)
    departure_datetime: datetime
    available_seats: int = Field(..., ge=1, le=7)
    total_fare: Decimal = Field(..., ge=0, max_digits=10, decimal_places=2)

    @model_validator(mode="after")
    def validate_route(self):
        if self.origin.strip().lower() == self.destination.strip().lower():
            raise ValueError("Origin and destination must be different.")
        return self


class TripStatusRequest(BaseModel):
    status: TripStatus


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
    match_score: Optional[float] = None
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
