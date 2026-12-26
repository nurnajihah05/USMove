import json
import os
from datetime import datetime, timedelta
from decimal import Decimal
from math import asin, cos, radians, sin, sqrt
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from database import get_db
from models import (
    Booking,
    BookingStatus,
    DriverLocation,
    TripParticipantLocation,
    Trip,
    TripStatus,
    User,
    UserRole,
    VerificationStatus,
)
from schemas_module2 import (
    DriverLocationResponse,
    DriverLocationUpdateRequest,
    TripCreateRequest,
    TripResponse,
    TripStatusRequest,
)
from booking_rules import (
    cancel_trip_bookings,
    complete_trip_bookings,
    estimate_booking_fare,
    finalize_trip_fares,
    reject_pending_bookings,
    calculate_match_score,
)
from security import get_current_user, require_roles
from campus_routes import campus_location_names, route_distance_km
from trip_locations import require_recent_participant_location, save_participant_location


router = APIRouter(prefix="/api/trips", tags=["Module 2: Trip Management & Search"])

# Automatic trip progress from the driver's live GPS (only for trips with map coordinates)
ARRIVAL_RADIUS_M = 150     # driver this close to the pickup point -> "driver arrived"
DEPARTURE_RADIUS_M = 300   # after arriving, driver this far from the pickup -> trip started
DESTINATION_RADIUS_M = 150 # during the trip, driver this close to the destination -> completed
MAX_GPS_ERROR_M = 100      # ignore rough positions (e.g. laptop Wi-Fi location) for automatic steps


def meters_between(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    lat1, lng1, lat2, lng2 = map(radians, (lat1, lng1, lat2, lng2))
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * 1000 * asin(sqrt(a))


def auto_progress_trip(
    db: Session, trip: Trip, latitude: float, longitude: float, accuracy_m: float | None = None
) -> str | None:
    """Move the trip forward from the driver's position. Returns the change made, if any."""
    if accuracy_m is None or accuracy_m > MAX_GPS_ERROR_M:
        return None  # not precise enough to decide arrival / departure / finish
    has_pickup = trip.origin_lat is not None and trip.origin_lng is not None
    has_destination = trip.destination_lat is not None and trip.destination_lng is not None

    if trip.status == TripStatus.ACTIVE and has_pickup:
        to_pickup = meters_between(latitude, longitude, trip.origin_lat, trip.origin_lng)
        if trip.arrived_at is None and to_pickup <= ARRIVAL_RADIUS_M:
            trip.arrived_at = datetime.utcnow()
            return "arrived"
        if trip.arrived_at is not None and to_pickup >= DEPARTURE_RADIUS_M:
            trip.status = TripStatus.ONGOING
            reject_pending_bookings(trip)
            finalize_trip_fares(trip)
            return "started"

    if trip.status == TripStatus.ONGOING and has_destination:
        to_destination = meters_between(latitude, longitude, trip.destination_lat, trip.destination_lng)
        if to_destination <= DESTINATION_RADIUS_M:
            trip.status = TripStatus.COMPLETED
            complete_trip_bookings(trip)
            return "completed"
    return None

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
    "Al-Malik Khalid Mosque": (5.3641, 100.3002),
    "Azman Hashim USM Sport": (5.3544, 100.2943),
    "BHEPA": (5.3593, 100.3021),
    "Bakti Basketball Court": (5.3570, 100.3007),
    "CIMB Bank USM": (5.3572, 100.3054),
    "Cafeteria Aman (K09)": (5.3543, 100.2968),
    "Cafeteria Cahaya Gemilang (H33)": (5.3607, 100.3034),
    "Cafeteria Damai (K10)": (5.3543, 100.2961),
    "Cafeteria Desasiswa Restu Saujana (M07)": (5.3566, 100.2891),
    "Cafeteria Desasiswa Tekun (M09)": (5.3564, 100.2913),
    "Cafeteria Fajar Harapan": (5.3550, 100.2996),
    "Cafeteria Indah Kembara (L05)": (5.3559, 100.2953),
    "Cafeteria Indah Kembara (L10)": (5.3568, 100.2956),
    "Chancellory Building USM": (5.3584, 100.3058),
    "Coop Mart": (5.3569, 100.3045),
    "DK ABC": (5.3584, 100.3043),
    "DK DEF": (5.3557, 100.3064),
    "DK STUV": (5.3566, 100.3012),
    "DTSP": (5.3569, 100.3033),
    "Desasiswa Aman Damai (K01)": (5.3549, 100.2970),
    "Desasiswa Aman Damai (K03)": (5.3542, 100.2968),
    "Desasiswa Aman Damai (K06)": (5.3547, 100.2960),
    "Desasiswa Aman Damai (K07)": (5.3542, 100.2962),
    "Desasiswa Bakti Fajar Permai (H10)": (5.3580, 100.3011),
    "Desasiswa Bakti Fajar Permai (H13)": (5.3586, 100.3007),
    "Desasiswa Bakti Fajar Permai (H16)": (5.3602, 100.3015),
    "Desasiswa Cahaya Gemilang (H34)": (5.3629, 100.3040),
    "Desasiswa Fajar Harapan (F25)": (5.3564, 100.3001),
    "Desasiswa Indah Kembara (L06)": (5.3583, 100.2961),
    "Desasiswa Indah Kembara (L07)": (5.3583, 100.2961),
    "Desasiswa Indah Kembara (L11)": (5.3567, 100.2952),
    "Desasiswa Indah Kembara (L12)": (5.3572, 100.2952),
    "Desasiswa Restu (M01)": (5.3569, 100.2889),
    "Desasiswa Restu (M02)": (5.3584, 100.2891),
    "Desasiswa Saujana (M03)": (5.3566, 100.2891),
    "Desasiswa Saujana (M04)": (5.3566, 100.2891),
    "Desasiswa Tekun (M05)": (5.3565, 100.2918),
    "Desasiswa Tekun (M06)": (5.3565, 100.2918),
    "Development & Facilities Management Department": (5.3576, 100.2972),
    "Dewan Utama Desasiswa (DUD)": (5.3595, 100.2907),
    "Dewan Utama Pelajar (DUP)": (5.3586, 100.2937),
    "Eureka Complex USM": (5.3563, 100.3025),
    "Galeri Arkeologi USM": (5.3633, 100.3060),
    "Graduate School of Business": (5.3580, 100.3066),
    "H51 International House": (5.3612, 100.3015),
    "Institute of Postgraduate Studies": (5.3590, 100.3038),
    "KOMCA": (5.3618, 100.3027),
    "Kolam Renang USM": (5.3609, 100.3070),
    "Kompleks Sukan USM": (5.3597, 100.3084),
    "Lecture Hall Z": (5.3555, 100.3049),
    "Lecture Theatre G-R": (5.3604, 100.3019),
    "Lotus’s Sungai Dua": (5.3558, 100.2953),
    "Maybank USM": (5.3606, 100.3058),
    "Muzium & Galeri Tuanku Fauziah": (5.3647, 100.3070),
    "Padang Kawad": (5.3610, 100.2940),
    "Penerbit USM": (5.3575, 100.3065),
    "Pusat Kajian Pengurusan Pembangunan Islam": (5.3594, 100.3067),
    "Pusat Sejahtera": (5.3612, 100.3029),
    "SC Mart": (5.3603, 100.3002),
    "School of Biological Sciences": (5.3577, 100.3013),
    "School of Chemical Sciences": (5.3569, 100.3006),
    "School of Computer Sciences": (5.3515, 100.3025),
    "School of Educational Studies": (5.3564, 100.3046),
    "School of Housing Building and Planning (HBP)": (5.3567, 100.3069),
    "School of Humanities": (5.3607, 100.3029),
    "School of Industrial Technology": (5.3578, 100.3020),
    "School of Language Literacies Translation (Sollat)": (5.3572, 100.3065),
    "School of Management": (5.3552, 100.3046),
    "School of Pharmaceutical Sciences": (5.3576, 100.2987),
    "School of Physics": (5.3586, 100.3023),
    "School of Social Sciences": (5.3616, 100.3046),
    "Security Department (JK)": (5.3557, 100.2974),
    "Taman Pekaka Apartment": (5.3517, 100.2944),
    "Terminal Sungai Nibong": (5.3435, 100.3005),
    "The Drum HBP": (5.3570, 100.3058),
    "USM International Mobility Centre": ((5.3579, 100.3050)),
    "USM Library Hamzah Sendut ": (5.3584, 100.3032),
}

# Use the places from campus_routes.csv when it has routes (keeps the list above otherwise)
if campus_location_names():
    SUPPORTED_LOCATIONS = campus_location_names()

EARTH_RADIUS_KM = 6371.0


def haversine_km(origin: str, destination: str) -> float:
    if origin not in LOCATION_COORDINATES or destination not in LOCATION_COORDINATES:
        return 0.0
    lat1, lng1 = LOCATION_COORDINATES[origin]
    lat2, lng2 = LOCATION_COORDINATES[destination]
    lat1, lng1, lat2, lng2 = map(radians, (lat1, lng1, lat2, lng2))
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(a))


def location_distance_km(origin: str, destination: str) -> float:
    # DB01 measured route first (campus_routes.csv), straight-line estimate otherwise
    if origin == destination:
        return 0.0
    measured = route_distance_km(origin, destination)
    if measured is not None:
        return measured
    if origin in LOCATION_COORDINATES and destination in LOCATION_COORDINATES:
        return haversine_km(origin, destination)
    return 999.0  # no route and no coordinates: treat as far away


missing_coordinates = [name for name in SUPPORTED_LOCATIONS if name not in LOCATION_COORDINATES]
if missing_coordinates:
    print(f"{len(missing_coordinates)} places have no coordinates in LOCATION_COORDINATES (map and nearby search will skip them).")


def fare_per_passenger(trip: Trip) -> Decimal:
    return estimate_booking_fare(trip, 1)


def trip_response(trip: Trip, match_score: float | None = None) -> TripResponse:
    vehicle = trip.driver.vehicle if trip.driver else None
    reviews = [
        review for review in (trip.driver.reviews_received if trip.driver else [])
        if review.flagged_at is None
    ]
    return TripResponse(
        trip_id=trip.trip_id,
        driver_id=trip.driver_id,
        driver_name=trip.driver.full_name if trip.driver else "Unknown Driver",
        vehicle_model=vehicle.car_model if vehicle else None,
        vehicle_plate=vehicle.licence_plate if vehicle else None,
        origin=trip.origin,
        destination=trip.destination,
        origin_lat=trip.origin_lat,
        origin_lng=trip.origin_lng,
        destination_lat=trip.destination_lat,
        destination_lng=trip.destination_lng,
        departure_datetime=trip.departure_datetime,
        total_seats=trip.total_seats,
        available_seats=trip.available_seats,
        total_fare=trip.total_fare,
        estimated_fare_per_passenger=fare_per_passenger(trip),
        status=trip.status,
        arrived_at=trip.arrived_at,
        driver_rating_average=(
            round(sum(review.rating for review in reviews) / len(reviews), 2)
            if reviews
            else None
        ),
        driver_review_count=len(reviews),
        match_score=match_score,
        created_at=trip.created_at,
    )


@router.get("/locations")
def get_locations():
    return {"locations": SUPPORTED_LOCATIONS}


@router.get("/geocode")
def geocode_trip_location(
    latitude: float | None = Query(None, ge=-90, le=90),
    longitude: float | None = Query(None, ge=-180, le=180),
    address: str | None = Query(None, min_length=2, max_length=255),
    _current_user: User = Depends(require_roles([UserRole.DRIVER])),
):
    has_coordinates = latitude is not None or longitude is not None
    if (latitude is None) != (longitude is None) or has_coordinates == (address is not None):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either an address or both latitude and longitude.",
        )

    api_key = os.getenv("GOOGLE_GEOCODING_API_KEY") or os.getenv("GOOGLE_MAPS_API_KEY")
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google Geocoding is not configured.",
        )

    query = {}
    if address is not None:
        query["address.addressLines"] = address
        query["regionCode"] = "MY"
        endpoint = "https://geocode.googleapis.com/v4/geocode/address"
    else:
        endpoint = f"https://geocode.googleapis.com/v4/geocode/location/{latitude},{longitude}"

    try:
        request = Request(
            f"{endpoint}?{urlencode(query)}",
            headers={"X-Goog-Api-Key": api_key},
        )
        with urlopen(request, timeout=10) as response:
            data = json.loads(response.read())
    except HTTPError as error:
        try:
            error_data = json.loads(error.read())
            detail = error_data.get("error", {}).get("message", "Google Geocoding rejected the request.")
        except (json.JSONDecodeError, UnicodeDecodeError):
            detail = "Google Geocoding rejected the request."
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Google Geocoding error: {detail}",
        ) from error
    except URLError as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Could not connect to Google Geocoding.",
        ) from error
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Google Geocoding returned an invalid response.",
        ) from error

    results = data.get("results", [])
    if not results:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No named location was found. Try selecting a nearby map place or searching by address.",
        )

    result = results[0]
    location = result.get("location", {})
    label = result.get("formattedAddress")
    if not label or location.get("latitude") is None or location.get("longitude") is None:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Google Geocoding did not return a named location.",
        )
    return {
        "label": label,
        "latitude": location["latitude"],
        "longitude": location["longitude"],
    }


@router.post("", response_model=TripResponse, status_code=status.HTTP_201_CREATED)
def create_trip(
        payload: TripCreateRequest,
        db: Session = Depends(get_db),
        current_user: User = Depends(require_roles([UserRole.DRIVER])),
):
    has_coordinates = payload.origin_lat is not None
    if not has_coordinates and (
        payload.origin not in SUPPORTED_LOCATIONS
        or payload.destination not in SUPPORTED_LOCATIONS
    ):
        raise HTTPException(
            status_code=400,
            detail="Select both trip locations on the map.",
        )
    if payload.departure_datetime <= datetime.now():
        raise HTTPException(status_code=400, detail="Departure date and time must be in the future.")
    if not current_user.vehicle:
        raise HTTPException(status_code=400, detail="Register a vehicle before publishing a trip.")
    if not current_user.documents or current_user.documents.status != VerificationStatus.APPROVED:
        raise HTTPException(status_code=403, detail="Your driver documents must be approved before publishing trips.")
    if payload.available_seats > current_user.vehicle.max_seats:
        raise HTTPException(status_code=400, detail="Available seats cannot exceed your vehicle capacity.")

    origin_coordinates = (
        (payload.origin_lat, payload.origin_lng)
        if has_coordinates
        else LOCATION_COORDINATES.get(payload.origin)
    )
    destination_coordinates = (
        (payload.destination_lat, payload.destination_lng)
        if has_coordinates
        else LOCATION_COORDINATES.get(payload.destination)
    )
    if origin_coordinates is None or destination_coordinates is None:
        raise HTTPException(
            status_code=400,
            detail="Select both trip locations on the map to enable location-based safety.",
        )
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
    selected_date = None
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
        if not selected_date:
            raise HTTPException(
                status_code=400,
                detail="Date is required when filtering by preferred time.",
            )
        try:
            selected_time = datetime.strptime(preferred_time, "%H:%M").time()
        except ValueError:
            raise HTTPException(status_code=400, detail="Preferred time must use HH:MM format.")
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
        pickup_distance = location_distance_km(pickup, trip.origin)
        destination_distance = location_distance_km(destination, trip.destination)
        time_difference = abs((trip.departure_datetime - departure_datetime).total_seconds()) / 3600

        same_destination = destination.lower() == trip.destination.lower()
        score = calculate_match_score(
            pickup_distance,
            0.0 if same_destination else destination_distance,
            time_difference * 3600,
            pickup_radius_km = 15,
            destination_radius_km = 15,
            window_seconds = 6 * 3600,
        )
        if score <= 0:
            continue  # far away and at a very different time: not worth suggesting
        reasons = [
            place_reason("pickup", pickup, trip.origin, pickup_distance),
            place_reason("destination", destination, trip.destination, destination_distance),
            time_reason(trip.departure_datetime - departure_datetime),
        ]
        ranked.append((score, trip, reasons))

    ranked.sort(key=lambda item: item[0], reverse=True)
    results = []
    for score, trip, reasons in ranked[:20]:
        response = trip_response(trip, score)
        response.match_label = match_label(score)
        response.match_reasons = reasons
        results.append(response)
    return results


def match_label(score: float) -> str:
    if score >= 75:
        return "Great match"
    if score >= 50:
        return "Good match"
    return "Possible match"


def place_reason(kind: str, wanted: str, offered: str, distance_km: float) -> str:
    if wanted.lower() == offered.lower():
        return f"Same {kind}"
    if distance_km >= 999:
        return f"Different {kind} area"
    if distance_km < 1:
        return f"{kind.capitalize()} {round(distance_km * 1000, -1):.0f}m from yours"
    return f"{kind.capitalize()} {distance_km:.1f}km from yours"


def time_reason(difference: timedelta) -> str:
    minutes = round(difference.total_seconds() / 60)
    if abs(minutes) <= 5:
        return "Leaves at your time"
    days = round(abs(minutes) / 1440)
    if abs(minutes) >= 1440 - 90:
        return f"Leaves {days} day{'s' if days != 1 else ''} {'later' if minutes > 0 else 'earlier'} than you want"
    hours, mins = divmod(abs(minutes), 60)
    gap = f"{hours}h {mins}min" if hours and mins else (f"{hours}h" if hours else f"{mins}min")
    return f"Leaves {gap} {'later' if minutes > 0 else 'earlier'} than you want"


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


@router.post("/{trip_id}/location", response_model=DriverLocationResponse)
def update_driver_location(
        trip_id: int,
        payload: DriverLocationUpdateRequest,
        db: Session = Depends(get_db),
        current_user: User = Depends(require_roles([UserRole.DRIVER])),
):
    trip = db.query(Trip).filter(Trip.trip_id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found.")
    if trip.driver_id != current_user.user_id:
        raise HTTPException(status_code=403, detail="Only this trip's driver can share its location.")
    if trip.status not in (TripStatus.ACTIVE, TripStatus.ONGOING):
        raise HTTPException(status_code=400, detail="Location sharing is only available for active trips.")
    has_confirmed_booking = (
        db.query(Booking)
        .filter(
            Booking.trip_id == trip_id,
            Booking.status == BookingStatus.CONFIRMED,
            )
        .first()
    )
    if not has_confirmed_booking:
        raise HTTPException(
            status_code=403,
            detail="A confirmed booking is required before sharing your location.",
        )

    save_participant_location(
        db,
        trip_id,
        current_user.user_id,
        payload.latitude,
        payload.longitude,
        payload.accuracy_m,
    )

    location = db.query(DriverLocation).filter(DriverLocation.trip_id == trip_id).first()
    if location:
        location.latitude = payload.latitude
        location.longitude = payload.longitude
        location.accuracy_m = payload.accuracy_m
        location.updated_at = datetime.utcnow()
    else:
        location = DriverLocation(
            trip_id=trip_id,
            driver_id=current_user.user_id,
            latitude=payload.latitude,
            longitude=payload.longitude,
            accuracy_m=payload.accuracy_m,
        )
        db.add(location)

    db.flush()
    change = auto_progress_trip(db, trip, payload.latitude, payload.longitude, payload.accuracy_m)
    if change == "completed":
        response = DriverLocationResponse(
            trip_id=trip_id,
            latitude=payload.latitude,
            longitude=payload.longitude,
            accuracy_m=payload.accuracy_m,
            updated_at=location.updated_at or datetime.utcnow(),
            trip_status=trip.status.value,
            auto_change=change,
        )
        # same clean-up as completing the trip by hand
        db.query(DriverLocation).filter(DriverLocation.trip_id == trip_id).delete(synchronize_session=False)
        db.query(TripParticipantLocation).filter(
            TripParticipantLocation.trip_id == trip_id
        ).delete(synchronize_session=False)
        db.commit()
        return response

    db.commit()
    db.refresh(location)
    location.trip_status = trip.status.value  # read by DriverLocationResponse
    location.auto_change = change
    return location


@router.post("/{trip_id}/participant-location", response_model=DriverLocationResponse)
def update_passenger_location(
        trip_id: int,
        payload: DriverLocationUpdateRequest,
        db: Session = Depends(get_db),
        current_user: User = Depends(require_roles([UserRole.PASSENGER])),
):
    trip = db.query(Trip).filter(Trip.trip_id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found.")
    if trip.status not in (TripStatus.ACTIVE, TripStatus.ONGOING):
        raise HTTPException(status_code=400, detail="Location is only required for active trips.")
    has_active_booking = (
        db.query(Booking)
        .filter(
            Booking.trip_id == trip_id,
            Booking.passenger_id == current_user.user_id,
            Booking.status.in_([BookingStatus.PENDING, BookingStatus.CONFIRMED]),
        )
        .first()
    )
    if not has_active_booking:
        raise HTTPException(status_code=403, detail="An active booking is required to share location.")

    location = save_participant_location(
        db,
        trip_id,
        current_user.user_id,
        payload.latitude,
        payload.longitude,
        payload.accuracy_m,
    )
    db.commit()
    db.refresh(location)
    return location


@router.delete("/{trip_id}/participant-location")
def clear_passenger_location(
        trip_id: int,
        db: Session = Depends(get_db),
        current_user: User = Depends(require_roles([UserRole.PASSENGER])),
):
    db.query(TripParticipantLocation).filter(
        TripParticipantLocation.trip_id == trip_id,
        TripParticipantLocation.user_id == current_user.user_id,
    ).delete(synchronize_session=False)
    db.commit()
    return {"message": "Location sharing stopped."}


@router.post("/{trip_id}/arrived", response_model=TripResponse)
def mark_trip_arrived(
        trip_id: int,
        db: Session = Depends(get_db),
        current_user: User = Depends(require_roles([UserRole.DRIVER])),
):
    trip = db.query(Trip).filter(Trip.trip_id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found.")
    if trip.driver_id != current_user.user_id:
        raise HTTPException(status_code=403, detail="Only this trip's driver can mark arrival.")
    if trip.status != TripStatus.ACTIVE:
        raise HTTPException(status_code=400, detail="Arrival can only be marked before the trip starts.")

    has_confirmed_booking = (
        db.query(Booking)
        .filter(
            Booking.trip_id == trip_id,
            Booking.status == BookingStatus.CONFIRMED,
        )
        .first()
    )
    if not has_confirmed_booking:
        raise HTTPException(status_code=400, detail="A confirmed booking is required before marking arrival.")

    require_recent_participant_location(db, trip_id, current_user.user_id)
    trip.arrived_at = trip.arrived_at or datetime.utcnow()
    db.commit()
    db.refresh(trip)
    return trip_response(trip)


@router.get("/{trip_id}/location", response_model=DriverLocationResponse)
def get_driver_location(
        trip_id: int,
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user),
):
    trip = db.query(Trip).filter(Trip.trip_id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found.")

    is_trip_driver = current_user.user_id == trip.driver_id
    has_confirmed_booking = (
        db.query(Booking)
        .filter(
            Booking.trip_id == trip_id,
            Booking.passenger_id == current_user.user_id,
            Booking.status == BookingStatus.CONFIRMED,
            )
        .first()
    )
    if not is_trip_driver and not has_confirmed_booking:
        raise HTTPException(
            status_code=403,
            detail="Only this trip's driver and confirmed passengers can view the location.",
        )

    location = db.query(DriverLocation).filter(DriverLocation.trip_id == trip_id).first()
    if not location:
        raise HTTPException(status_code=404, detail="The driver is not currently sharing their location.")
    if datetime.utcnow() - location.updated_at > timedelta(seconds=90):
        db.delete(location)
        db.commit()
        raise HTTPException(status_code=404, detail="The driver's location is no longer current.")
    return location


@router.delete("/{trip_id}/location")
def stop_driver_location_sharing(
        trip_id: int,
        db: Session = Depends(get_db),
        current_user: User = Depends(require_roles([UserRole.DRIVER])),
):
    trip = db.query(Trip).filter(Trip.trip_id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found.")
    if trip.driver_id != current_user.user_id:
        raise HTTPException(status_code=403, detail="Only this trip's driver can stop location sharing.")

    db.query(DriverLocation).filter(DriverLocation.trip_id == trip_id).delete(
        synchronize_session=False
    )
    db.query(TripParticipantLocation).filter(
        TripParticipantLocation.trip_id == trip_id,
        TripParticipantLocation.user_id == current_user.user_id,
    ).delete(synchronize_session=False)
    db.commit()
    return {"message": "Location sharing stopped."}


@router.patch("/{trip_id}/status", response_model=TripResponse)
def update_trip_status(
        trip_id: int,
        payload: TripStatusRequest,
        db: Session = Depends(get_db),
        current_user: User = Depends(require_roles([UserRole.DRIVER])),
):
    trip = db.query(Trip).filter(Trip.trip_id == trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Trip not found.")
    if trip.driver_id != current_user.user_id:
        raise HTTPException(status_code=403, detail="You are not authorised to manage this trip.")
    if trip.status == TripStatus.COMPLETED:
        raise HTTPException(status_code=400, detail="A completed trip cannot be changed.")
    pending_cancellation = (
        db.query(Booking.booking_id)
        .filter(
            Booking.trip_id == trip_id,
            Booking.cancellation_requested_at.isnot(None),
        )
        .first()
    )
    if pending_cancellation:
        raise HTTPException(
            status_code=409,
            detail="A passenger cancellation penalty is processing; the trip cannot be changed yet.",
        )
    if (
        payload.status in (TripStatus.ONGOING, TripStatus.COMPLETED)
        and payload.latitude is not None
        and payload.longitude is not None
    ):
        save_participant_location(
            db,
            trip_id,
            current_user.user_id,
            payload.latitude,
            payload.longitude,
            payload.accuracy_m,
        )
        db.flush()  # make the new position visible to the location check below
    if payload.status == TripStatus.ONGOING:
        if trip.arrived_at is None:
            raise HTTPException(status_code=400, detail="Mark arrival at the pickup point before starting the trip.")
        require_recent_participant_location(db, trip_id, current_user.user_id)
    if payload.status == TripStatus.COMPLETED:
        require_recent_participant_location(db, trip_id, current_user.user_id)
    trip.status = payload.status

    if payload.status == TripStatus.CANCELLED:
        cancel_trip_bookings(db, trip)

    if payload.status in (TripStatus.ONGOING, TripStatus.COMPLETED):
        reject_pending_bookings(trip)
        finalize_trip_fares(trip)

    if payload.status == TripStatus.COMPLETED:
        complete_trip_bookings(trip)

    if payload.status in (TripStatus.CANCELLED, TripStatus.COMPLETED):
        db.query(DriverLocation).filter(DriverLocation.trip_id == trip_id).delete(
            synchronize_session=False
        )
        db.query(TripParticipantLocation).filter(
            TripParticipantLocation.trip_id == trip_id
        ).delete(synchronize_session=False)

    db.commit()
    db.refresh(trip)
    return trip_response(trip)
