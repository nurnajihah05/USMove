from collections import defaultdict
from datetime import date, datetime, time
from math import asin, cos, radians, sin, sqrt
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database import get_db
from models import (
    Booking,
    BookingStatus,
    CampusRoute,
    PaymentStatus,
    Review,
    Trip,
    TripStatus,
    User,
    UserRole,
)
from schemas_dashboard import (
    AdminOverviewResponse,
    AdminReviewResponse,
    BookingHistoryItem,
    DriverEarningsResponse,
    DriverSummary,
    DriverTripItem,
    PassengerSummary,
    PersonalDashboardResponse,
    ReviewCreateRequest,
    ReviewFlagRequest,
    ReviewResponse,
    TrendPoint,
)
from security import get_current_user, require_roles
from campus_routes import DEFAULT_CAMPUS_ROUTES  # DB01 route list lives in campus_routes.py

router = APIRouter(prefix="/api/dashboard", tags=["Module 4: Dashboard"])
reviews_router = APIRouter(prefix="/api", tags=["Module 4: Reviews and moderation"])

EARTH_RADIUS_KM = 6371.0
COUNTED_BOOKING_STATUSES = (BookingStatus.CONFIRMED, BookingStatus.COMPLETED)
UPCOMING_BOOKING_STATUSES = (BookingStatus.PENDING, BookingStatus.CONFIRMED)
UPCOMING_TRIP_STATUSES = (TripStatus.ACTIVE, TripStatus.ONGOING)



# ==============================================================================
# Helpers
# ==============================================================================
def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    lat1, lng1, lat2, lng2 = map(radians, (lat1, lng1, lat2, lng2))
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(sqrt(a))


def date_bounds(start_date: Optional[date], end_date: Optional[date]):
    if start_date and end_date and end_date < start_date:
        raise HTTPException(status_code=400, detail="End date cannot be before start date.")
    start_dt = datetime.combine(start_date, time.min) if start_date else None
    end_dt = datetime.combine(end_date, time.max) if end_date else None
    return start_dt, end_dt


def trip_distance(db: Session, trip: Trip) -> Optional[float]:
    # DB01: predefined route first, in either direction
    route = (
        db.query(CampusRoute)
        .filter(or_(
            and_(CampusRoute.origin == trip.origin, CampusRoute.destination == trip.destination),
            and_(CampusRoute.origin == trip.destination, CampusRoute.destination == trip.origin),
        ))
        .first()
    )
    if route:
        return route.distance_km

    # DB02: haversine fallback, only when coordinates exist
    coords = (trip.origin_lat, trip.origin_lng, trip.destination_lat, trip.destination_lng)
    if any(c is None for c in coords):
        return None
    return round(haversine_km(*coords), 2)


def fare_per_passenger(total_fare: float, passenger_count: int) -> float:
    # Equal split among confirmed passengers; before any booking, show the full fare
    return round(total_fare / passenger_count, 2) if passenger_count else round(total_fare, 2)


def booking_fare(booking: Booking) -> float:
    fare = booking.finalized_fare if booking.finalized_fare is not None else booking.estimated_fare
    return float(fare)


def payment_status(booking: Booking) -> str:
    if not booking.payments:
        return "Unpaid"
    return booking.payments[-1].status.value


def filter_trips(query, start_dt: Optional[datetime], end_dt: Optional[datetime]):
    if start_dt:
        query = query.filter(Trip.departure_datetime >= start_dt)
    if end_dt:
        query = query.filter(Trip.departure_datetime <= end_dt)
    return query


def passenger_bookings(db: Session, user: User, start_dt, end_dt) -> List[Booking]:
    query = (
        db.query(Booking)
        .join(Trip, Booking.trip_id == Trip.trip_id)
        .filter(Booking.passenger_id == user.user_id)
    )
    return filter_trips(query, start_dt, end_dt).all()


def driver_trips(db: Session, user: User, start_dt, end_dt) -> List[Trip]:
    query = db.query(Trip).filter(Trip.driver_id == user.user_id)
    return filter_trips(query, start_dt, end_dt).order_by(Trip.departure_datetime.desc()).all()


# ==============================================================================
# DB03: Personal activity summaries
# ==============================================================================
def passenger_summary(db: Session, bookings: List[Booking], now: datetime) -> PassengerSummary:
    completed = [b for b in bookings if b.status == BookingStatus.COMPLETED]
    upcoming = [
        b for b in bookings
        if b.status in UPCOMING_BOOKING_STATUSES and b.trip.departure_datetime >= now
    ]
    cancelled = [b for b in bookings if b.status == BookingStatus.CANCELLED]
    distance = sum(trip_distance(db, b.trip) or 0.0 for b in completed)
    return PassengerSummary(
        completed_trips=len(completed),
        upcoming_bookings=len(upcoming),
        cancelled_bookings=len(cancelled),
        distance_travelled_km=round(distance, 2),
    )


def driver_summary(db: Session, trips: List[Trip], now: datetime) -> DriverSummary:
    completed = [t for t in trips if t.status == TripStatus.COMPLETED]
    upcoming = [t for t in trips if t.status in UPCOMING_TRIP_STATUSES and t.departure_datetime >= now]
    cancelled = [t for t in trips if t.status == TripStatus.CANCELLED]
    distance = sum(trip_distance(db, t) or 0.0 for t in completed)
    return DriverSummary(
        completed_trips=len(completed),
        upcoming_trips=len(upcoming),
        cancelled_trips=len(cancelled),
        distance_driven_km=round(distance, 2),
    )


@router.get("/personal", response_model=PersonalDashboardResponse)
def personal_dashboard(
        start_date: Optional[date] = Query(None),
        end_date: Optional[date] = Query(None),
        db: Session = Depends(get_db),
        current_user: User = Depends(get_current_user),
):
    start_dt, end_dt = date_bounds(start_date, end_date)
    now = datetime.now()

    as_driver = None
    if current_user.role == UserRole.DRIVER:
        as_driver = driver_summary(db, driver_trips(db, current_user, start_dt, end_dt), now)

    return PersonalDashboardResponse(
        user_id=current_user.user_id,
        role=current_user.role.value,
        start_date=start_date,
        end_date=end_date,
        as_passenger=passenger_summary(
            db, passenger_bookings(db, current_user, start_dt, end_dt), now
        ),
        as_driver=as_driver,
    )


# ==============================================================================
# DB04: Passenger booking and fare history
# ==============================================================================
@router.get("/passenger/bookings", response_model=List[BookingHistoryItem])
def passenger_booking_history(
        start_date: Optional[date] = Query(None),
        end_date: Optional[date] = Query(None),
        db: Session = Depends(get_db),
        current_user: User = Depends(require_roles([UserRole.PASSENGER, UserRole.DRIVER])),
):
    start_dt, end_dt = date_bounds(start_date, end_date)
    bookings = passenger_bookings(db, current_user, start_dt, end_dt)
    bookings.sort(key=lambda b: b.trip.departure_datetime, reverse=True)

    return [
        BookingHistoryItem(
            booking_id=b.booking_id,
            trip_id=b.trip_id,
            origin=b.trip.origin,
            destination=b.trip.destination,
            departure_datetime=b.trip.departure_datetime,
            seats_booked=b.seats_booked,
            estimated_fare=float(b.estimated_fare),
            finalized_fare=float(b.finalized_fare) if b.finalized_fare is not None else None,
            trip_status=b.trip.status.value,
            driver_arrived_at=b.trip.arrived_at,
            booking_status=b.status.value,
            payment_status=payment_status(b),
        )
        for b in bookings
    ]


# ==============================================================================
# DB05: Driver published trips and passenger counts
# ==============================================================================
@router.get("/driver/trips", response_model=List[DriverTripItem])
def driver_trip_summary(
        start_date: Optional[date] = Query(None),
        end_date: Optional[date] = Query(None),
        db: Session = Depends(get_db),
        current_user: User = Depends(require_roles([UserRole.DRIVER])),
):
    start_dt, end_dt = date_bounds(start_date, end_date)
    items: List[DriverTripItem] = []

    for trip in driver_trips(db, current_user, start_dt, end_dt):
        confirmed = [b for b in trip.bookings if b.status in COUNTED_BOOKING_STATUSES]
        total_fare = float(trip.total_fare)
        items.append(DriverTripItem(
            trip_id=trip.trip_id,
            origin=trip.origin,
            destination=trip.destination,
            departure_datetime=trip.departure_datetime,
            status=trip.status.value,
            total_seats=trip.total_seats,
            seats_occupied=sum(b.seats_booked for b in confirmed),
            passenger_count=len(confirmed),
            total_fare=round(total_fare, 2),
            fare_per_passenger=fare_per_passenger(total_fare, len(confirmed)),
            distance_km=trip_distance(db, trip),
        ))
    return items


# ==============================================================================
# DB06: Driver expected fare and recorded payments
# ==============================================================================
@router.get("/driver/earnings", response_model=DriverEarningsResponse)
def driver_earnings(
        start_date: Optional[date] = Query(None),
        end_date: Optional[date] = Query(None),
        db: Session = Depends(get_db),
        current_user: User = Depends(require_roles([UserRole.DRIVER])),
):
    start_dt, end_dt = date_bounds(start_date, end_date)
    trips = driver_trips(db, current_user, start_dt, end_dt)

    bookings = [b for t in trips for b in t.bookings if b.status in COUNTED_BOOKING_STATUSES]
    expected = sum(booking_fare(b) for b in bookings)
    received = sum(
        float(p.amount)
        for b in bookings
        for p in b.payments
        if p.status == PaymentStatus.RECORDED
    )
    return DriverEarningsResponse(
        start_date=start_date,
        end_date=end_date,
        trips_count=len(trips),
        total_expected_fare=round(expected, 2),
        payments_received=round(received, 2),
        outstanding_balance=round(expected - received, 2),
    )


# ==============================================================================
# DB07: Administrative campus-wide overview
# ==============================================================================
@router.get("/admin/overview", response_model=AdminOverviewResponse)
def admin_overview(
        start_date: Optional[date] = Query(None),
        end_date: Optional[date] = Query(None),
        db: Session = Depends(get_db),
        current_user: User = Depends(require_roles([UserRole.ADMIN])),
):
    start_dt, end_dt = date_bounds(start_date, end_date)
    trips = filter_trips(db.query(Trip), start_dt, end_dt).all()
    bookings = [b for t in trips for b in t.bookings]

    counted = [b for b in bookings if b.status in COUNTED_BOOKING_STATUSES]
    completed = [b for b in bookings if b.status == BookingStatus.COMPLETED]
    cancelled = [b for b in bookings if b.status == BookingStatus.CANCELLED]

    # Shared distance: trip distance for each completed passenger booking
    shared_distance = sum(trip_distance(db, b.trip) or 0.0 for b in completed)

    # Daily trend, grouped by departure date
    daily = defaultdict(lambda: {"trips": 0, "completed": 0})
    for t in trips:
        daily[t.departure_datetime.date()]["trips"] += 1
    for b in completed:
        daily[b.trip.departure_datetime.date()]["completed"] += 1

    return AdminOverviewResponse(
        start_date=start_date,
        end_date=end_date,
        trips_offered=len(trips),
        passengers_matched=len({b.passenger_id for b in counted}),
        seats_occupied=sum(b.seats_booked for b in counted),
        completed_bookings=len(completed),
        cancelled_bookings=len(cancelled),
        shared_distance_km=round(shared_distance, 2),
        trends=[
            TrendPoint(date=d, trips_offered=v["trips"], bookings_completed=v["completed"])
            for d, v in sorted(daily.items())
        ],
    )


# ==============================================================================
# DB08: Passenger driver reviews and administrator moderation
# ==============================================================================
def record_review_warning(driver: User) -> None:
    driver.warning_count += 1


@reviews_router.post(
    "/bookings/{booking_id}/review",
    response_model=ReviewResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_booking_review(
    booking_id: int,
    payload: ReviewCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.PASSENGER])),
):
    booking = db.query(Booking).filter(Booking.booking_id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found.")
    if booking.passenger_id != current_user.user_id:
        raise HTTPException(status_code=403, detail="Only the passenger can review this booking.")
    if booking.status != BookingStatus.COMPLETED:
        raise HTTPException(status_code=400, detail="Reviews are available after the trip is completed.")
    if db.query(Review.review_id).filter(Review.booking_id == booking_id).first():
        raise HTTPException(status_code=409, detail="A review has already been submitted for this booking.")

    trip = db.query(Trip).filter(Trip.trip_id == booking.trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Associated trip not found.")

    review = Review(
        booking_id=booking.booking_id,
        passenger_id=current_user.user_id,
        driver_id=trip.driver_id,
        rating=payload.rating,
        comment=payload.comment,
    )
    db.add(review)
    try:
        db.flush()
        if payload.rating <= 2:
            record_review_warning(trip.driver)
        db.commit()
        db.refresh(review)
    except IntegrityError as error:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="A review has already been submitted for this booking.",
        ) from error

    return review


@reviews_router.get("/reviews/my", response_model=list[ReviewResponse])
def list_my_reviews(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.PASSENGER])),
):
    return (
        db.query(Review)
        .filter(Review.passenger_id == current_user.user_id)
        .order_by(Review.created_at.desc())
        .all()
    )


@reviews_router.get("/reviews/driver/{driver_id}", response_model=list[ReviewResponse])
def list_driver_reviews(
    driver_id: int,
    db: Session = Depends(get_db),
    _current_user: User = Depends(get_current_user),
):
    return (
        db.query(Review)
        .filter(
            Review.driver_id == driver_id,
            Review.flagged_at.is_(None),
        )
        .order_by(Review.created_at.desc())
        .all()
    )


@reviews_router.get("/admin/reviews", response_model=list[AdminReviewResponse])
def list_reviews_for_moderation(
    db: Session = Depends(get_db),
    _admin: User = Depends(require_roles([UserRole.ADMIN])),
):
    reviews = (
        db.query(Review)
        .filter(Review.flagged_at.is_(None))
        .order_by(Review.created_at.asc())
        .all()
    )
    return [
        {
            "review_id": review.review_id,
            "booking_id": review.booking_id,
            "passenger_id": review.passenger_id,
            "driver_id": review.driver_id,
            "rating": review.rating,
            "comment": review.comment,
            "flagged_at": review.flagged_at,
            "created_at": review.created_at,
            "passenger_name": review.passenger.full_name,
            "driver_name": review.driver.full_name,
        }
        for review in reviews
    ]


@reviews_router.patch("/admin/reviews/{review_id}/flag", response_model=ReviewResponse)
def flag_review(
    review_id: int,
    payload: ReviewFlagRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles([UserRole.ADMIN])),
):
    review = db.query(Review).filter(Review.review_id == review_id).first()
    if not review:
        raise HTTPException(status_code=404, detail="Review not found.")
    if review.flagged_at is not None:
        raise HTTPException(status_code=409, detail="This review has already been flagged.")

    driver = db.query(User).filter(User.user_id == review.driver_id).first()
    if not driver:
        raise HTTPException(status_code=404, detail="Reviewed driver not found.")

    review.flagged_by_admin_id = admin.user_id
    review.flagged_at = datetime.utcnow()
    review.flag_reason = payload.reason
    if review.rating > 2:
        record_review_warning(driver)

    db.commit()
    db.refresh(review)
    return review


# ==============================================================================
# Startup seeding for the campus route table (DB01)
# ==============================================================================
def seed_campus_routes(db: Session) -> None:
    for entry in DEFAULT_CAMPUS_ROUTES:
        if len(entry) != 3:
            print(f"Skipping invalid campus route entry: {entry!r}")
            continue
        origin, destination, km = entry
        exists = (
            db.query(CampusRoute)
            .filter(CampusRoute.origin == origin, CampusRoute.destination == destination)
            .first()
        )
        if not exists:
            db.add(CampusRoute(origin=origin, destination=destination, distance_km=km))
    db.commit()