from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel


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


