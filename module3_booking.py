from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timezone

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
)
from security import get_current_user, require_roles

# BOOKING & MATCHMAKING

router = APIRouter(
    prefix = "/api",
    tags = ["Module 3: Booking & Matchmaking"]
)

# M3-UC01: PASSENGER SUBMITS BOOKING REQUEST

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

    # Calculate estimated fare based on equal seat sharing
    estimated_fare = (
        Decimal(str(trip.total_fare)) / Decimal(str(trip.total_seats)) * Decimal(payload.seats_booked)
    ).quantize(Decimal("0.01"), rounding = ROUND_HALF_UP)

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

# M3-UC02: PASSENGER VIEWS OWN BOOKINGS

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

# M3-UC03: DRIVER VIEWS BOOKING REQUESTS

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

# M3-UC04: DRIVER ACCEPTS OR REJECTS BOOKING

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

# M3-UC05: PASSENGER OR DRIVER CANCELS BOOKING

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
