from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from math import asin, cos, radians, sin, sqrt

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from database import get_db
from models import (
    Booking,
    BookingStatus,
    Trip,
    TripStatus,
    User,
    UserRole,
    VerificationStatus,
)
from booking_rules import (
    cancel_trip_bookings,
    complete_trip_bookings,
    fare_per_passenger,
    finalize_trip_fares,
    reject_pending_bookings,
)
from schemas_module2 import TripCreateRequest, TripResponse, TripStatusRequest
from security import require_roles


router = APIRouter(prefix="/api/trips", tags=["Module 2: Trip Management & Search"])

SUPPORTED_LOCATIONS = [
    "Desasiswa Bakti",
    "Desasiswa Fajar Harapan",
    "Desasiswa Restu",
    "Desasiswa Saujana",
    "Desasiswa Tekun",
    "USM Main Gate",
    "USM Library",
    "School of Computer Sciences",
    "Engineering Campus",
    "Sungai Dua",
    "Queensbay",
]

LOCATION_COORDINATES = {
    "Desasiswa Bakti": (5.3634, 100.3023),
    "Desasiswa Fajar Harapan": (5.3567, 100.3008),
    "Desasiswa Restu": (5.3578, 100.2934),
    "Desasiswa Saujana": (5.3599, 100.2985),
    "Desasiswa Tekun": (5.3538, 100.3051),
    "USM Main Gate": (5.3562, 100.3011),
    "USM Library": (5.3535, 100.3012),
    "School of Computer Sciences": (5.3515, 100.3025),
    "Engineering Campus": (5.1459, 100.4995),
    "Sungai Dua": (5.3571, 100.2963),
    "Queensbay": (5.3340, 100.3067),
}

EARTH_RADIUS_KM = 6371.0

ALLOWED_TRANSITIONS = {
    TripStatus.ACTIVE: {TripStatus.ONGOING, TripStatus.CANCELLED},
    TripStatus.ONGOING: {TripStatus.COMPLETED, TripStatus.CANCELLED},
    TripStatus.COMPLETED: set(),
    TripStatus.CANCELLED: set(),
}

def haversine_km(origin: str, destination: str) -> float:
    if origin not in LOCATION_COORDINATES or destination not in LOCATION_COORDINATES:
        return 0.0
    lat1, lng1 = LOCATION_COORDINATES[origin]
    lat2, lng2 = LOCATION_COORDINATES[destination]
    lat1, lng1, lat2, lng2 = map(radians, (lat1, lng1, lat2, lng2))
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(a))

def trip_response(trip: Trip, match_score: float | None = None) -> TripResponse:
    vehicle = trip.driver.vehicle if trip.driver else None
    return TripResponse(
        trip_id=trip.trip_id,
        driver_id=trip.driver_id,
        driver_name=trip.driver.full_name if trip.driver else "Unknown Driver",
        vehicle_model=vehicle.car_model if vehicle else None,
        vehicle_plate=vehicle.licence_plate if vehicle else None,
        origin=trip.origin,
        destination=trip.destination,
        departure_datetime=trip.departure_datetime,
        total_seats=trip.total_seats,
        available_seats=trip.available_seats,
        total_fare=trip.total_fare,
        estimated_fare_per_passenger=fare_per_passenger(trip),
        status=trip.status,
        match_score=match_score,
        created_at=trip.created_at,
    )

@router.get("/locations")
def get_locations():
    return {"locations": SUPPORTED_LOCATIONS}

@router.post("", response_model=TripResponse, status_code=status.HTTP_201_CREATED)
def create_trip(
    payload: TripCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.DRIVER])),
):
    if payload.origin not in SUPPORTED_LOCATIONS or payload.destination not in SUPPORTED_LOCATIONS:
        raise HTTPException(status_code=400, detail="Origin and destination must be supported USM locations.")
    if payload.departure_datetime <= datetime.now():
        raise HTTPException(status_code=400, detail="Departure date and time must be in the future.")
    if not current_user.vehicle:
        raise HTTPException(status_code=400, detail="Register a vehicle before publishing a trip.")
    if not current_user.documents or current_user.documents.status != VerificationStatus.APPROVED:
        raise HTTPException(status_code=403, detail="Your driver documents must be approved before publishing trips.")
    if payload.available_seats > current_user.vehicle.max_seats:
        raise HTTPException(status_code=400, detail="Available seats cannot exceed your vehicle capacity.")

    origin_coordinates = LOCATION_COORDINATES[payload.origin]
    destination_coordinates = LOCATION_COORDINATES[payload.destination]
    trip = Trip(
        driver_id=current_user.user_id,
        origin=payload.origin,
        destination=payload.destination,
        origin_lat=origin_coordinates[0],
        origin_lng=origin_coordinates[1],
        destination_lat=destination_coordinates[0],
        destination_lng=destination_coordinates[1],
        departure_datetime=payload.departure_datetime,
        total_seats=payload.available_seats,
        available_seats=payload.available_seats,
        total_fare=payload.total_fare,
        status=TripStatus.ACTIVE,
    )
    db.add(trip)
    db.commit()
    db.refresh(trip)
    return trip_response(trip)

@router.get("", response_model=list[TripResponse])
def search_trips(
    pickup: str | None = Query(None),
    destination: str | None = Query(None),
    date: str | None = Query(None),
    preferred_time: str | None = Query(None),
    seats_needed: int = Query(1, ge=1, le=7),
    db: Session = Depends(get_db),
):
    query = db.query(Trip).filter(
        Trip.status == TripStatus.ACTIVE,
        Trip.available_seats >= seats_needed,
        Trip.departure_datetime >= datetime.now(),
    )
    if pickup:
        query = query.filter(Trip.origin == pickup)
    if destination:
        query = query.filter(Trip.destination == destination)
    if date:
        try:
            selected_date = datetime.strptime(date, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(status_code=400, detail="Date must use YYYY-MM-DD format.")
        query = query.filter(
            Trip.departure_datetime >= datetime.combine(selected_date, datetime.min.time()),
            Trip.departure_datetime < datetime.combine(selected_date, datetime.min.time()) + timedelta(days=1),
        )
    if preferred_time:
        try:
            selected_time = datetime.strptime(preferred_time, "%H:%M").time()
        except ValueError:
            raise HTTPException(status_code=400, detail="Preferred time must use HH:MM format.")
        selected_date = locals().get("selected_date", datetime.today().date())
        preferred_datetime = datetime.combine(selected_date, selected_time)
        lower = preferred_datetime - timedelta(hours=2)
        upper = preferred_datetime + timedelta(hours=2)
        query = query.filter(
            Trip.departure_datetime >= lower,
            Trip.departure_datetime <= upper,
        )

    trips = query.order_by(Trip.departure_datetime.asc()).all()
    return [trip_response(trip) for trip in trips]

@router.get("/recommendations", response_model=list[TripResponse])
def recommend_trips(
    pickup: str = Query(...),
    destination: str = Query(...),
    departure_datetime: datetime = Query(...),
    seats_needed: int = Query(1, ge=1, le=7),
    db: Session = Depends(get_db),
):
    if pickup not in SUPPORTED_LOCATIONS or destination not in SUPPORTED_LOCATIONS:
        raise HTTPException(status_code=400, detail="Pickup and destination must be supported USM locations.")

    trips = db.query(Trip).filter(
        Trip.status == TripStatus.ACTIVE,
        Trip.available_seats >= seats_needed,
        Trip.departure_datetime >= datetime.now(),
    ).all()
    ranked = []
    for trip in trips:
        pickup_distance = haversine_km(pickup, trip.origin)
        destination_distance = haversine_km(destination, trip.destination)
        time_difference = abs((trip.departure_datetime - departure_datetime).total_seconds()) / 3600

        pickup_score = max(0.0, 1 - pickup_distance / 15)
        destination_score = 1.0 if destination.lower() == trip.destination.lower() else max(0.0, 1 - destination_distance / 15)
        time_score = max(0.0, 1 - time_difference / 6)
        score = round((0.35 * pickup_score + 0.35 * destination_score + 0.30 * time_score) * 100, 2)
        ranked.append((score, trip))

    ranked.sort(key=lambda item: item[0], reverse=True)
    return [trip_response(trip, score) for score, trip in ranked[:20]]

@router.get("/my", response_model=list[TripResponse])
def my_trips(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.DRIVER])),
):
    trips = db.query(Trip).filter(Trip.driver_id == current_user.user_id).order_by(Trip.departure_datetime.desc()).all()
    return [trip_response(trip) for trip in trips]

@router.get("/{trip_id}", response_model=TripResponse)
def get_trip(trip_id: int, db: Session = Depends(get_db)):
    trip = db.query(Trip).filter(Trip.trip_id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found.")
    return trip_response(trip)

@router.patch("/{trip_id}/status", response_model = TripResponse)
def update_trip_status(
    trip_id: int,
    payload: TripStatusRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.DRIVER])),
):
    trip = db.query(Trip).filter(Trip.trip_id == trip_id).first()
    if not trip:
        raise HTTPException(status_code = 404, detail = "Trip not found.")
    if trip.driver_id != current_user.user_id:
        raise HTTPException(status_code = 403, detail = "You are not authorised to manage this trip.")
    if payload.status not in ALLOWED_TRANSITIONS[trip.status]:
        raise HTTPException(status_code = 400, detail = f"A {trip.status.value} trip cannot be changed to {payload.status.value}.")
    
    if payload.status == TripStatus.ONGOING:
        reject_pending_bookings(trip)
        finalize_trip_fares(trip)
    elif payload.status == TripStatus.COMPLETED:
        complete_trip_bookings(trip)
    elif payload.status == TripStatus.CANCELLED:
        cancel_trip_bookings(db, trip)
    trip.status = payload.status

    db.commit()
    db.refresh(trip)
    return trip_response(trip)