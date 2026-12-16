from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timezone
from math import radians, sin, cos, asin, sqrt

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from database import get_db
from models import (
    User,
    UserRole,
    Trip,
    TripStatus,
    Booking,
    BookingStatus,
    DriverLocation,
    Payment,
    PaymentStatus,
)
from schemas_module3 import (
    BookingCreateRequest,
    BookingDecisionRequest,
    BookingCancellationRequest,
    BookingResponse,
    PaymentCreateRequest,
    PaymentResponse,
    TripMatchRequest,
    TripMatchResponse,
    ManualPaymentCreateRequest
)
from booking_rules import estimate_booking_fare
from security import get_current_user, require_roles

# BOOKING & MATCHMAKING

router = APIRouter(
    prefix = "/api",
    tags = ["Module 3: Booking & Matchmaking"]
)

# HAVERSINE DISTANCE CALCULATION

def calculate_distance_km(lat1, lng1, lat2, lng2):
    lat1, lng1, lat2, lng2 = map(radians, [lat1, lng1, lat2, lng2])
    dlat = lat2 - lat1
    dlng = lng2 - lng1

    a = (
        sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlng / 2) ** 2
    )

    return 6371 * 2 * asin(sqrt(a))

# PASSENGER SUBMITS BOOKING REQUEST

@router.post(
    "/bookings",
    response_model = BookingResponse,
    status_code = status.HTTP_201_CREATED
)
def create_booking(
    payload: BookingCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_roles([UserRole.PASSENGER])
    )
):
    trip = (
        db.query(Trip).filter(Trip.trip_id == payload.trip_id).first()
    )

    if not trip:
        raise HTTPException(
            status_code = status.HTTP_404_NOT_FOUND,
            detail = "Trip not found."
        )

    if trip.status != TripStatus.ACTIVE:
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = "This trip is not available for booking."
        )

    if trip.driver_id == current_user.user_id:
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = "You cannot book your own trip."
        )

    if trip.available_seats < payload.seats_booked:
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = "Insufficient available seats for this request."
        )

    # Estimated fare if this booking joins the confirmed passengers
    estimated_fare = estimate_booking_fare(trip, payload.seats_booked)

    booking = Booking(
        trip_id = trip.trip_id,
        passenger_id = current_user.user_id,
        seats_booked = payload.seats_booked,
        estimated_fare = estimated_fare,
        status = BookingStatus.PENDING
    )

    try:
        db.add(booking)
        db.commit()
        db.refresh(booking)

    except Exception:
        db.rollback()
        raise HTTPException(
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail = "Unable to create booking. Please try again."
        )

    # IMPORTANT:
    # Seats are NOT deducted at this stage.
    return booking

# PASSENGER VIEWS OWN BOOKINGS

@router.get(
    "/bookings/my",
    response_model = list[BookingResponse]
)

def view_my_booking(
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_roles([UserRole.PASSENGER])
    )
):
    bookings = (
        db.query(Booking)
        .filter(Booking.passenger_id == current_user.user_id)
        .order_by(Booking.created_at.desc())
        .all()
    )

    return bookings

# DRIVER VIEWS BOOKING REQUESTS

@router.get(
    "/bookings/driver",
    response_model = list[BookingResponse]
)

def view_driver_bookings(
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_roles([UserRole.DRIVER])
    )
):
    bookings = (
        db.query(Booking)
        .join(Trip, Booking.trip_id == Trip.trip_id)
        .filter(Trip.driver_id == current_user.user_id)
        .order_by(Booking.created_at.desc())
        .all()
    )

    return bookings

# DRIVER ACCEPTS OR REJECTS BOOKING

@router.patch(
    "/bookings/{booking_id}/decision",
    response_model = BookingResponse
)

def decide_booking(
    booking_id: int,
    payload: BookingDecisionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_roles([UserRole.DRIVER])
    )
):
    booking = (
        db.query(Booking)
        .filter(Booking.booking_id == booking_id)
        .first()
    )

    if not booking:
        raise HTTPException(
            status_code = status.HTTP_404_NOT_FOUND,
            detail = "Booking not found."
        )

    trip = (
        db.query(Trip)
        .filter(Trip.trip_id == booking.trip_id)
        .first()
    )

    if not trip or trip.driver_id != current_user.user_id:
        raise HTTPException(
            status_code = status.HTTP_403_FORBIDDEN,
            detail = "You are not authorised to manage this booking."
        )

    if booking.status !=  BookingStatus.PENDING:
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = "Only pending bookings can be processed."
        )

    if payload.action == "reject":

        updated = (
            db.query(Booking)
            .filter(
                Booking.booking_id == booking_id,
                Booking.status == BookingStatus.PENDING
            )
            .update(
                {Booking.status: BookingStatus.REJECTED},
                synchronize_session = False
            )
        )

        if updated != 1:
            db.rollback()
            raise HTTPException(
                status_code = status.HTTP_409_CONFLICT,
                detail = "This booking has already been processed."
            )

    else:
        # Check if trip is still active
        if trip.status != TripStatus.ACTIVE:
            raise HTTPException(
                status_code = status.HTTP_400_BAD_REQUEST,
                detail = "This trip is no longer active."
            )

        # Atomically deduct seats only if enough seats remain.
        # This conditional update is important for preventing overbooking when multiple requests are processed.

        seats_updated = (
            db.query(Trip)
            .filter(
                Trip.trip_id == trip.trip_id,
                Trip.status == TripStatus.ACTIVE,
                Trip.available_seats >= booking.seats_booked
            )
            .update(
                {
                    Trip.available_seats:
                    Trip.available_seats - booking.seats_booked
                },
                synchronize_session = False
            )
        )

        if seats_updated != 1:
            db.rollback()
            raise HTTPException(
                status_code = status.HTTP_409_CONFLICT,
                detail = "Insufficient seats. This booking cannot be accepted."
            )

        # Confirm booking only if it is still pending
        booking_updated = (
            db.query(Booking)
            .filter(
                Booking.booking_id == booking_id,
                Booking.status == BookingStatus.PENDING
            )
            .update(
                {Booking.status: BookingStatus.CONFIRMED},
                synchronize_session = False
            )
        )

        if booking_updated != 1:
            db.rollback()
            raise HTTPException(
                status_code = status.HTTP_409_CONFLICT,
                detail = "This booking has already been processed."
            )

    try:
        db.commit()
        db.refresh(booking)

    except Exception:
        db.rollback()
        raise HTTPException(
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail = "Unable to process booking selection."
        )

    return booking

# PASSENGER OR DRIVER CANCELS BOOKING

@router.patch(
    "/bookings/{booking_id}/cancel",
    response_model = BookingResponse
)

def cancel_booking(
    booking_id: int,
    payload: BookingCancellationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    booking = (
        db.query(Booking)
        .filter(Booking.booking_id == booking_id)
        .first()
    )

    if not booking:
        raise HTTPException(
            status_code = status.HTTP_404_NOT_FOUND,
            detail = "Booking not found."
        )

    trip = (
        db.query(Trip)
        .filter(Trip.trip_id == booking.trip_id)
        .first()
    )

    if not trip:
        raise HTTPException(
            status_code = status.HTTP_404_NOT_FOUND,
            detail = "Associated trip not found."
        )

    is_passenger = booking.passenger_id == current_user.user_id

    is_driver = (
        trip.driver_id == current_user.user_id
        and current_user.role == UserRole.DRIVER
    )

    if not is_passenger and not is_driver:
        raise HTTPException(
            status_code = status.HTTP_403_FORBIDDEN,
            detail = "You are not authorised to cancel this booking."
        )

    if booking.status not in (
        BookingStatus.PENDING,
        BookingStatus.CONFIRMED
    ):
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = "This booking cannot be cancelled."
        )

    if trip.status != TripStatus.ACTIVE:
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = "Bookings cannot be cancelled once the trip has started."
        )

    was_confirmed = booking.status == BookingStatus.CONFIRMED

    # Update booking only if it has not already been processed
    updated = (
        db.query(Booking)
        .filter(
            Booking.booking_id == booking_id,
            Booking.status == booking.status
        )
        .update(
            {Booking.status: BookingStatus.CANCELLED},
            synchronize_session = False
        )
    )

    if updated != 1:
        db.rollback()
        raise HTTPException(
            status_code = status.HTTP_409_CONFLICT,
            detail = "Booking status changed. Please refresh and try again."
        )

    # Restore seats only if the booking was confirmed.
    if was_confirmed:
        db.query(Trip).filter(
            Trip.trip_id == trip.trip_id
        ).update(
            {
                Trip.available_seats:
                Trip.available_seats + booking.seats_booked
            },
            synchronize_session = False
        )
        another_confirmed_booking = (
            db.query(Booking)
            .filter(
                Booking.trip_id == trip.trip_id,
                Booking.booking_id != booking_id,
                Booking.status == BookingStatus.CONFIRMED,
            )
            .first()
        )
        if not another_confirmed_booking:
            db.query(DriverLocation).filter(
                DriverLocation.trip_id == trip.trip_id
            ).delete(synchronize_session=False)

    try:
        db.commit()
        db.refresh(booking)

    except Exception:
        db.rollback()
        raise HTTPException(
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail = "Unable to cancel booking."
        )

    return booking


@router.post(
    "/bookings/{booking_id}/payments",
    response_model=PaymentResponse,
    status_code=status.HTTP_201_CREATED,
)
def record_booking_payment(
    booking_id: int,
    payload: PaymentCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.PASSENGER])),
):
    booking = db.query(Booking).filter(Booking.booking_id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found.")
    if booking.passenger_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You are not authorised to pay for this booking.")
    if booking.status != BookingStatus.CONFIRMED:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Only confirmed bookings can be paid.")
    if payload.method != "Cash":
        raise HTTPException(
            status_code=status.HTTP_501_NOT_IMPLEMENTED,
            detail="Electronic payments are not configured. Cash is the only supported payment method.",
        )
    existing_payment = (
        db.query(Payment)
        .filter(
            Payment.booking_id == booking_id,
            Payment.status.in_([PaymentStatus.PENDING, PaymentStatus.RECORDED]),
        )
        .first()
    )
    if existing_payment:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A payment is already recorded for this booking.")

    payment = Payment(
        booking_id=booking_id,
        amount=booking.finalized_fare if booking.finalized_fare is not None else booking.estimated_fare,
        method=payload.method,
        status=PaymentStatus.RECORDED,
        recorded_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    try:
        db.add(payment)
        db.commit()
        db.refresh(payment)
    except Exception:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to record payment. Please try again.",
        )
    return payment

# SMART TRIP MATCHMAKING

@router.post(
    "/trips/matches",
    response_model = list[TripMatchResponse]
)

def find_matching_trips(
    payload: TripMatchRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_roles([UserRole.PASSENGER])
    )
):

    trips = (
        db.query(Trip)
        .filter(
            Trip.status == TripStatus.ACTIVE,
            Trip.available_seats >= payload.seats_needed,
            Trip.driver_id != current_user.user_id,
            Trip.origin_lat.isnot(None),
            Trip.origin_lng.isnot(None),
            Trip.destination_lat.isnot(None),
            Trip.destination_lng.isnot(None),
        )
        .all()
    )

    matches = []

    for trip in trips:
        time_difference = abs(
            (trip.departure_datetime - payload.preferred_departure_datetime).total_seconds()
        )

        if time_difference > payload.departure_window_hours * 3600:
            continue

        pickup_distance = calculate_distance_km(
            payload.pickup_lat, payload.pickup_lng,
            trip.origin_lat, trip.origin_lng
        )

        destination_distance = calculate_distance_km(
            payload.destination_lat, payload.destination_lng,
            trip.destination_lat, trip.destination_lng
        )

        if pickup_distance > payload.pickup_radius_km:
            continue
        if destination_distance > payload.destination_radius_km:
            continue

        fare_per_seat = (
            Decimal(str(trip.total_fare)) / Decimal(str(trip.total_seats))
        ).quantize(Decimal("0.01"), rounding = ROUND_HALF_UP)

        # weighted score (0-100): pickup 35%, destination 35%, time 30%
        pickup_score = 1 - pickup_distance / payload.pickup_radius_km
        destination_score = 1 - destination_distance / payload.destination_radius_km
        time_score = 1 - time_difference / (payload.departure_window_hours * 3600)
        match_score = round(
            (0.35 * pickup_score + 0.35 * destination_score + 0.30 * time_score) * 100, 2
        )

        matches.append({
            "trip_id": trip.trip_id,
            "driver_id": trip.driver_id,
            "origin": trip.origin,
            "destination": trip.destination,
            "departure_datetime": trip.departure_datetime,
            "total_seats": trip.total_seats,
            "available_seats": trip.available_seats,
            "total_fare": trip.total_fare,
            "estimated_fare_per_seat": fare_per_seat,
            "pickup_distance_km": round(pickup_distance, 2),
            "destination_distance_km": round(destination_distance, 2),
            "time_difference_minutes": round(time_difference / 60, 1),
            "match_score": match_score
        })

    matches.sort(key = lambda trip: trip["match_score"], reverse = True)

    return matches

# PASSENGER SUBMITS MANUAL PAYMENT

@router.post(
    "/bookings/{booking_id}/payments/manual",
    response_model = PaymentResponse,
    status_code = status.HTTP_201_CREATED
)

def create_manual_payment(
    booking_id: int,
    payload: ManualPaymentCreateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_roles([UserRole.PASSENGER])
    )
):
    
    booking = (
        db.query(Booking)
        .filter(Booking.booking_id == booking_id)
        .first()
    )

    if not booking:
        raise HTTPException(
            status_code = status.HTTP_404_NOT_FOUND,
            detail = "Booking not found."
        )

    if booking.passenger_id != current_user.user_id:
        raise HTTPException(
            status_code = status.HTTP_403_FORBIDDEN,
            detail = "You are not authorised to pay for this booking."
        )

    if booking.status not in (BookingStatus.CONFIRMED, BookingStatus.COMPLETED):
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = "Only confirmed bookings can receive payment."
        )

    existing_payment = (
        db.query(Payment)
        .filter(
            Payment.booking_id == booking_id,
            Payment.status.in_([
                PaymentStatus.PENDING,
                PaymentStatus.RECORDED
            ])
        )
        .first()
    )

    if existing_payment:
        raise HTTPException(
            status_code = status.HTTP_409_CONFLICT,
            detail = "A pending or completed payment already exists."
        )

    # amount comes from the server, never from the client
    payment_amount = (
        booking.finalized_fare
        if booking.finalized_fare is not None
        else booking.estimated_fare
    )

    payment = Payment(
        booking_id = booking.booking_id,
        amount = payment_amount,
        method = payload.method,
        status = PaymentStatus.PENDING
    )

    try:
        db.add(payment)
        db.commit()
        db.refresh(payment)

    except Exception:
        db.rollback()
        raise HTTPException(
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail = "Unable to create payment record."
        )
        
    
    return payment

# DRIVER CONFIRMS MANUAL PAYMENT

@router.patch(
    "/payments/{payment_id}/confirm",
    response_model = PaymentResponse
)

def confirm_manual_payment(
    payment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_roles([UserRole.DRIVER])
    )
):

    payment = (
        db.query(Payment)
        .filter(Payment.payment_id == payment_id)
        .first()
    )

    if not payment:
        raise HTTPException(
            status_code = status.HTTP_404_NOT_FOUND,
            detail = "Payment not found."
        )

    booking = (
        db.query(Booking)
        .filter(Booking.booking_id == payment.booking_id)
        .first()
    )

    if not booking:
        raise HTTPException(
            status_code = status.HTTP_404_NOT_FOUND,
            detail = "Associated booking not found."
        )

    trip = (
        db.query(Trip)
        .filter(Trip.trip_id == booking.trip_id)
        .first() 
    )

    if not trip or trip.driver_id != current_user.user_id:
        raise HTTPException(
            status_code = status.HTTP_403_FORBIDDEN,
            detail = "You are not authorised to confirm this payment."
        )

    if payment.method not in ("Cash", "Bank Transfer"):
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = "Only manual payments can be confirmed by the driver."
        )

    if payment.status != PaymentStatus.PENDING:
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = "Only pending payments can be confirmed."
        )

    payment.status = PaymentStatus.RECORDED
    payment.recorded_at = datetime.now(timezone.utc).replace(tzinfo = None)

    try:
        db.commit()
        db.refresh(payment)

    except Exception:
        db.rollback()
        raise HTTPException(
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail = "Unable to confirm payment."
        )

    return payment

# PASSENGER VEIWS PAYMENT DETAILS

@router.get(
    "/bookings/{booking_id}/payment",
    response_model = PaymentResponse
)

def view_booking_payment(
    booking_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_roles([UserRole.PASSENGER])
    )
):

    booking = (
        db.query(Booking)
        .filter(Booking.booking_id == booking_id)
        .first()
    )

    if not booking:
        raise HTTPException(
            status_code = status.HTTP_404_NOT_FOUND,
            detail = "Booking not found."
        )

    if booking.passenger_id != current_user.user_id:
        raise HTTPException(
            status_code = status.HTTP_403_FORBIDDEN,
            detail = "You are not authorised to view this payment."
        )

    payment = (
        db.query(Payment)
        .filter(Payment.booking_id == booking_id)
        .order_by(Payment.created_at.desc())
        .first()
    )

    if not payment:
        raise HTTPException(
            status_code = status.HTTP_404_NOT_FOUND,
            detail = "No payment record found for this booking."
        )

    return payment

# DRIVER VIEWS PAYMENT HISTORY

@router.get(
    "/payments/driver",
    response_model = list[PaymentResponse]
)

def view_driver_payments(
    db: Session = Depends(get_db),
    current_user: User = Depends(
        require_roles([UserRole.DRIVER])
    )
):

    payments = (
        db.query(Payment)
        .join(Booking, Payment.booking_id == Booking.booking_id)
        .join(Trip, Booking.trip_id == Trip.trip_id)
        .filter(Trip.driver_id == current_user.user_id)
        .order_by(Payment.created_at.desc())
        .all()
    )

    return payments