import logging
import os
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from math import radians, sin, cos, asin, sqrt

import stripe
import uuid
from fastapi import File, UploadFile, APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import FileResponse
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
    TripParticipantLocation,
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
    ManualPaymentCreateRequest,
    PenaltyCheckoutResponse,
    BankDetailsRequest,
    BankDetailsResponse,
)
from booking_rules import estimate_booking_fare, calculate_match_score
from security import get_current_user, require_roles
from trip_locations import require_recent_participant_location, save_participant_location

# PAYMENT METHODS DRIVER CAN CONFIRM BY HAND
MANUAL_PAYMENT_METHODS = ("Cash", "Bank Transfer", "DuitNow QR","E-Wallet")

# BOOKING & MATCHMAKING

router = APIRouter(
    prefix = "/api",
    tags = ["Module 3: Booking & Matchmaking"]
)

logger = logging.getLogger(__name__)
STRIPE_PAYMENT_METHOD = "Stripe Checkout"
LEGACY_STRIPE_PAYMENT_METHOD = "Stripe Card"

QR_UPLOAD_DIR = "uploads/duitnow_qr"
QR_ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
QR_MAX_BYTES = 2 * 1024 * 1024


def _stripe_test_key() -> str:
    api_key = os.getenv("STRIPE_SECRET_KEY", "")
    if not api_key.startswith("sk_test_"):
        raise HTTPException(
            status_code = status.HTTP_503_SERVICE_UNAVAILABLE,
            detail = "Stripe sandbox is not configured. Set STRIPE_SECRET_KEY to a Stripe test key.",
        )
    return api_key


def _stripe_checkout_enabled() -> bool:
    return (
        os.getenv("STRIPE_SECRET_KEY", "").startswith("sk_test_")
        and bool(os.getenv("STRIPE_WEBHOOK_SECRET"))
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

    if payload.latitude is None or payload.longitude is None:
        raise HTTPException(
            status_code=400,
            detail="Enable location permission to request a seat on an active trip.",
        )

    # Estimated fare if this booking joins the confirmed passengers
    estimated_fare = estimate_booking_fare(trip, payload.seats_booked)

    # Reserve seats with a conditional update so concurrent requests cannot overbook.
    seats_updated = (
        db.query(Trip)
        .filter(
            Trip.trip_id == trip.trip_id,
            Trip.status == TripStatus.ACTIVE,
            Trip.available_seats >= payload.seats_booked,
        )
        .update(
            {
                Trip.available_seats:
                Trip.available_seats - payload.seats_booked
            },
            synchronize_session = False,
        )
    )

    if seats_updated != 1:
        db.rollback()
        raise HTTPException(
            status_code = status.HTTP_409_CONFLICT,
            detail = "Insufficient available seats. Refresh and try again."
        )

    booking = Booking(
        trip_id = trip.trip_id,
        passenger_id = current_user.user_id,
        seats_booked = payload.seats_booked,
        estimated_fare = estimated_fare,
        status = BookingStatus.PENDING
    )
    save_participant_location(
        db,
        trip.trip_id,
        current_user.user_id,
        payload.latitude,
        payload.longitude,
        payload.accuracy_m,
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

        db.query(Trip).filter(
            Trip.trip_id == trip.trip_id
        ).update(
            {
                Trip.available_seats:
                Trip.available_seats + booking.seats_booked
            },
            synchronize_session = False
        )

    else:
        # Check if trip is still active
        if trip.status != TripStatus.ACTIVE:
            raise HTTPException(
                status_code = status.HTTP_400_BAD_REQUEST,
                detail = "This trip is no longer active."
            )

        if payload.latitude is None or payload.longitude is None:
            raise HTTPException(
                status_code=400,
                detail="Enable location permission before accepting an active booking.",
            )
        save_participant_location(
            db,
            trip.trip_id,
            current_user.user_id,
            payload.latitude,
            payload.longitude,
            payload.accuracy_m,
        )

        # Confirm a pending booking; its seats were reserved when it was requested.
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


def _create_cancellation_penalty_checkout(
    booking: Booking,
    trip: Trip,
    penalty_amount: Decimal,
    db: Session,
) -> dict:
    api_key = _stripe_test_key()
    if not os.getenv("STRIPE_WEBHOOK_SECRET"):
        raise HTTPException(
            status_code=503,
            detail="Stripe webhook is not configured. Set STRIPE_WEBHOOK_SECRET before accepting test payments.",
        )

    pending_payment = (
        db.query(Payment)
        .filter(
            Payment.booking_id == booking.booking_id,
            Payment.payment_type == "Cancellation penalty",
            Payment.status == PaymentStatus.PENDING,
        )
        .order_by(Payment.created_at.desc())
        .first()
    )
    if pending_payment and not pending_payment.stripe_checkout_session_id:
        raise HTTPException(
            status_code=409,
            detail="The cancellation penalty checkout is being prepared; try again shortly.",
        )
    if pending_payment and pending_payment.stripe_checkout_session_id:
        stripe.api_key = api_key
        try:
            session = stripe.checkout.Session.retrieve(
                pending_payment.stripe_checkout_session_id
            )
        except stripe.StripeError as error:
            logger.exception(
                "Could not retrieve cancellation checkout for payment %s",
                pending_payment.payment_id,
            )
            raise HTTPException(
                status_code=502,
                detail="Stripe could not retrieve the pending cancellation checkout.",
            ) from error
        if session.status == "open":
            return {
                "requires_penalty": True,
                "penalty_amount": pending_payment.amount,
                "checkout_url": session.url,
            }
        if session.status != "expired":
            raise HTTPException(
                status_code=409,
                detail="The cancellation penalty payment is still processing.",
            )
        pending_payment.status = PaymentStatus.FAILED
        booking.cancellation_requested_at = None
        db.commit()

    payment = Payment(
        booking_id=booking.booking_id,
        amount=penalty_amount,
        method=STRIPE_PAYMENT_METHOD,
        payment_type="Cancellation penalty",
        status=PaymentStatus.PENDING,
    )
    booking.cancellation_requested_at = datetime.utcnow()
    db.add(payment)
    db.commit()
    db.refresh(payment)

    stripe.api_key = api_key
    app_url = os.getenv("APP_BASE_URL", "http://127.0.0.1:8000/app").rstrip("/")
    try:
        checkout_session = stripe.checkout.Session.create(
            mode="payment",
            line_items=[{
                "price_data": {
                    "currency": "myr",
                    "product_data": {
                        "name": f"Cancellation penalty for booking #{booking.booking_id}"
                    },
                    "unit_amount": int(
                        (penalty_amount * 100).quantize(Decimal("1"))
                    ),
                },
                "quantity": 1,
            }],
            metadata={
                "payment_id": str(payment.payment_id),
                "booking_id": str(booking.booking_id),
            },
            payment_intent_data={
                "metadata": {
                    "payment_id": str(payment.payment_id),
                    "booking_id": str(booking.booking_id),
                },
            },
            success_url=(
                f"{app_url}?stripe_checkout=penalty_paid"
                f"&payment_id={payment.payment_id}"
            ),
            cancel_url=(
                f"{app_url}?stripe_checkout=cancelled"
                f"&payment_id={payment.payment_id}"
            ),
        )
    except stripe.StripeError as error:
        logger.exception(
            "Could not create cancellation checkout for payment %s",
            payment.payment_id,
        )
        payment.status = PaymentStatus.FAILED
        booking.cancellation_requested_at = None
        db.commit()
        raise HTTPException(
            status_code=502,
            detail="Stripe could not start the cancellation penalty checkout.",
        ) from error

    payment.stripe_checkout_session_id = checkout_session.id
    db.commit()
    return {
        "requires_penalty": True,
        "penalty_amount": penalty_amount,
        "checkout_url": checkout_session.url,
    }


def _delete_participant_location_if_idle(
    db: Session,
    trip_id: int,
    user_id: int,
) -> None:
    active_booking = (
        db.query(Booking.booking_id)
        .filter(
            Booking.trip_id == trip_id,
            Booking.passenger_id == user_id,
            Booking.status.in_([BookingStatus.PENDING, BookingStatus.CONFIRMED]),
        )
        .first()
    )
    if active_booking is None:
        db.query(TripParticipantLocation).filter(
            TripParticipantLocation.trip_id == trip_id,
            TripParticipantLocation.user_id == user_id,
        ).delete(synchronize_session=False)


# PASSENGER OR DRIVER CANCELS BOOKING

@router.patch(
    "/bookings/{booking_id}/cancel",
    response_model = BookingResponse | PenaltyCheckoutResponse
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

    if booking.cancellation_requested_at and is_driver:
        raise HTTPException(
            status_code=409,
            detail="The passenger's cancellation penalty is processing; retry after it completes.",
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

    require_recent_participant_location(db, trip.trip_id, current_user.user_id)

    if is_passenger and booking.status == BookingStatus.CONFIRMED and trip.arrived_at:
        fare = booking.finalized_fare if booking.finalized_fare is not None else booking.estimated_fare
        penalty_amount = (Decimal(str(fare)) * Decimal("0.25")).quantize(
            Decimal("0.01"),
            rounding=ROUND_HALF_UP,
        )
        if penalty_amount > 0:
            return _create_cancellation_penalty_checkout(
                booking=booking,
                trip=trip,
                penalty_amount=penalty_amount,
                db=db,
            )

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

    # Both pending and confirmed bookings hold seats.
    db.query(Trip).filter(
        Trip.trip_id == trip.trip_id
    ).update(
        {
            Trip.available_seats:
            Trip.available_seats + booking.seats_booked
        },
        synchronize_session = False
    )
    booking.cancellation_requested_at = None
    _delete_participant_location_if_idle(
        db,
        trip.trip_id,
        booking.passenger_id,
    )

    if booking.status == BookingStatus.CONFIRMED:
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
            db.query(TripParticipantLocation).filter(
                TripParticipantLocation.trip_id == trip.trip_id,
                TripParticipantLocation.user_id == trip.driver_id,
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

        fare_per_seat = estimate_booking_fare(trip, 1)

        # weighted score (0-100): pickup 35%, destination 35%, time 30%
        match_score = calculate_match_score(
            pickup_distance,
            destination_distance,
            time_difference,
            payload.pickup_radius_km,
            payload.destination_radius_km,
            payload.departure_window_hours * 3600, 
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

    if booking.status != BookingStatus.COMPLETED:
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = "You can pay after the ride is completed."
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

    reference = (payload.reference or "").strip() or None

    if payload.method == "Bank Transfer" and not reference:
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = "Please enter your bank transfer reference."
        )

    if payload.method == "DuitNow QR":
        trip = (
            db.query(Trip)
            .filter(Trip.trip_id == booking.trip_id)
            .first()
        )
        driver = (
            db.query(User)
            .filter(User.user_id == trip.driver_id)
            .first()
            if trip else None
        )
        qr_path = driver.duitnow_qr_path if driver else None

        if not qr_path or not os.path.isfile(qr_path):
            raise HTTPException(
                status_code = status.HTTP_400_BAD_REQUEST,
                detail = "This driver hasn't uploaded a DuitNow QR yet. Please choose another payment method."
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
        reference = reference,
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


@router.get("/payments/stripe/config")
def stripe_checkout_config():
    return {"enabled": _stripe_checkout_enabled()}


@router.post("/bookings/{booking_id}/payments/checkout")
def create_stripe_checkout(
    booking_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.PASSENGER])),
):
    api_key = _stripe_test_key()
    if not os.getenv("STRIPE_WEBHOOK_SECRET"):
        raise HTTPException(
            status_code = status.HTTP_503_SERVICE_UNAVAILABLE,
            detail = "Stripe webhook is not configured. Set STRIPE_WEBHOOK_SECRET before accepting test payments.",
        )

    booking = db.query(Booking).filter(Booking.booking_id == booking_id).first()
    if not booking:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found.")
    if booking.passenger_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You are not authorised to pay for this booking.")
    if booking.status != BookingStatus.COMPLETED:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="You can pay after the ride is completed.")

    existing_payment = (
        db.query(Payment)
        .filter(
            Payment.booking_id == booking_id,
            Payment.status.in_([PaymentStatus.PENDING, PaymentStatus.RECORDED]),
        )
        .first()
    )
    if existing_payment:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A pending or completed payment already exists.")

    amount = booking.finalized_fare if booking.finalized_fare is not None else booking.estimated_fare
    amount_minor = int((Decimal(str(amount)) * 100).quantize(Decimal("1")))
    if amount_minor < 1:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Stripe requires a payment amount greater than zero.")

    payment = Payment(
        booking_id=booking.booking_id,
        amount=amount,
        method=STRIPE_PAYMENT_METHOD,
        status=PaymentStatus.PENDING,
    )
    db.add(payment)
    db.commit()
    db.refresh(payment)

    stripe.api_key = api_key
    app_url = os.getenv("APP_BASE_URL", "http://127.0.0.1:8000/app").rstrip("/")
    try:
        checkout_session = stripe.checkout.Session.create(
            mode="payment",
            line_items=[{
                "price_data": {
                    "currency": "myr",
                    "product_data": {"name": f"USMove booking #{booking.booking_id}"},
                    "unit_amount": amount_minor,
                },
                "quantity": 1,
            }],
            metadata={
                "payment_id": str(payment.payment_id),
                "booking_id": str(booking.booking_id),
            },
            payment_intent_data={
                "metadata": {
                    "payment_id": str(payment.payment_id),
                    "booking_id": str(booking.booking_id),
                },
            },
            success_url=f"{app_url}?stripe_checkout=success",
            cancel_url=f"{app_url}?stripe_checkout=cancelled&payment_id={payment.payment_id}",
        )
    except stripe.StripeError as error:
        logger.exception("Could not create Stripe Checkout session for payment %s", payment.payment_id)
        payment.status = PaymentStatus.FAILED
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Stripe could not start checkout. Please try again.",
        ) from error

    payment.stripe_checkout_session_id = checkout_session.id
    db.commit()
    return {"checkout_url": checkout_session.url}


@router.post("/payments/stripe/{payment_id}/cancel")
def cancel_stripe_checkout(
    payment_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.PASSENGER])),
):
    payment = db.query(Payment).filter(Payment.payment_id == payment_id).first()
    if not payment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Payment not found.")

    booking = db.query(Booking).filter(Booking.booking_id == payment.booking_id).first()
    if not booking or booking.passenger_id != current_user.user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="You are not authorised to cancel this checkout.")
    if payment.method not in (STRIPE_PAYMENT_METHOD, LEGACY_STRIPE_PAYMENT_METHOD):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This payment is not a Stripe checkout.")
    if payment.status != PaymentStatus.PENDING:
        return {"status": payment.status.value}
    if not payment.stripe_checkout_session_id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Stripe checkout session is not available.")

    stripe.api_key = _stripe_test_key()
    try:
        checkout_session = stripe.checkout.Session.retrieve(payment.stripe_checkout_session_id)
        if checkout_session.status == "open":
            checkout_session = stripe.checkout.Session.expire(payment.stripe_checkout_session_id)
    except stripe.StripeError as error:
        logger.exception("Could not cancel Stripe Checkout session for payment %s", payment_id)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Stripe could not cancel checkout. Please refresh payment status.",
        ) from error

    if checkout_session.status == "expired":
        payment.status = PaymentStatus.FAILED
        if payment.payment_type == "Cancellation penalty":
            booking.cancellation_requested_at = None
        db.commit()
    return {"status": payment.status.value}


def _finalize_penalty_cancellation(payment: Payment, db: Session) -> None:
    booking = db.query(Booking).filter(Booking.booking_id == payment.booking_id).first()
    if (
        not booking
        or booking.status != BookingStatus.CONFIRMED
        or booking.cancellation_requested_at is None
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The booking is no longer awaiting a paid cancellation penalty.",
        )

    trip = db.query(Trip).filter(Trip.trip_id == booking.trip_id).first()
    if not trip:
        raise HTTPException(status_code=404, detail="Associated trip not found.")

    updated = (
        db.query(Booking)
        .filter(
            Booking.booking_id == booking.booking_id,
            Booking.status == BookingStatus.CONFIRMED,
            Booking.cancellation_requested_at.isnot(None),
        )
        .update(
            {
                Booking.status: BookingStatus.CANCELLED,
                Booking.cancellation_requested_at: None,
            },
            synchronize_session=False,
        )
    )
    if updated != 1:
        raise HTTPException(status_code=409, detail="Booking cancellation was already processed.")

    db.query(Trip).filter(Trip.trip_id == trip.trip_id).update(
        {Trip.available_seats: Trip.available_seats + booking.seats_booked},
        synchronize_session=False,
    )
    _delete_participant_location_if_idle(
        db,
        trip.trip_id,
        booking.passenger_id,
    )
    another_confirmed_booking = (
        db.query(Booking)
        .filter(
            Booking.trip_id == trip.trip_id,
            Booking.booking_id != booking.booking_id,
            Booking.status == BookingStatus.CONFIRMED,
        )
        .first()
    )
    if not another_confirmed_booking:
        db.query(DriverLocation).filter(
            DriverLocation.trip_id == trip.trip_id
        ).delete(synchronize_session=False)
        db.query(TripParticipantLocation).filter(
            TripParticipantLocation.trip_id == trip.trip_id,
            TripParticipantLocation.user_id == trip.driver_id,
        ).delete(synchronize_session=False)


def _apply_stripe_checkout_event(event, db: Session) -> None:
    event_type = event["type"]
    if event_type not in (
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
        "checkout.session.expired",
        "checkout.session.async_payment_failed",
    ):
        return

    checkout_session = event["data"]["object"]
    metadata = checkout_session.get("metadata") or {}
    raw_payment_id = metadata.get("payment_id")
    if not raw_payment_id:
        logger.warning("Ignoring Stripe Checkout event without USMove payment metadata.")
        return

    try:
        payment_id = int(raw_payment_id)
    except (TypeError, ValueError):
        logger.warning("Ignoring Stripe Checkout event with invalid USMove payment metadata.")
        return

    payment = db.query(Payment).filter(Payment.payment_id == payment_id).first()
    if not payment:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stripe payment record not found.")
    if payment.method not in (STRIPE_PAYMENT_METHOD, LEGACY_STRIPE_PAYMENT_METHOD):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Stripe event does not match a Stripe payment.")
    if str(payment.booking_id) != str(metadata.get("booking_id", "")):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Stripe event booking does not match the payment.")
    if payment.stripe_checkout_session_id != checkout_session["id"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Stripe checkout session does not match the payment.")
    if payment.status != PaymentStatus.PENDING:
        return

    if event_type in (
        "checkout.session.completed",
        "checkout.session.async_payment_succeeded",
    ):
        if checkout_session.get("payment_status") != "paid":
            # Delayed methods can complete Checkout before funds are confirmed.
            return
        expected_amount = int((Decimal(str(payment.amount)) * 100).quantize(Decimal("1")))
        if (
            checkout_session.get("currency") != "myr"
            or checkout_session.get("amount_total") != expected_amount
        ):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Stripe payment details do not match the USMove payment.")
        payment.status = PaymentStatus.RECORDED
        payment.recorded_at = datetime.now(timezone.utc).replace(tzinfo=None)
        if payment.payment_type == "Cancellation penalty":
            _finalize_penalty_cancellation(payment, db)
    else:
        payment.status = PaymentStatus.FAILED
        if payment.payment_type == "Cancellation penalty":
            booking = db.query(Booking).filter(Booking.booking_id == payment.booking_id).first()
            if booking:
                booking.cancellation_requested_at = None

    db.commit()


@router.post("/payments/stripe/webhook")
async def stripe_checkout_webhook(
    request: Request,
    stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"),
    db: Session = Depends(get_db),
):
    webhook_secret = os.getenv("STRIPE_WEBHOOK_SECRET")
    if not webhook_secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Stripe webhook is not configured.")
    if not stripe_signature:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing Stripe-Signature header.")

    payload = await request.body()
    try:
        event = stripe.Webhook.construct_event(payload, stripe_signature, webhook_secret)
    except (ValueError, stripe.SignatureVerificationError) as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid Stripe webhook signature or payload.") from error

    _apply_stripe_checkout_event(event, db)
    return {"received": True}


def _sync_pending_stripe_payments(payments, db: Session) -> int:
    """Ask Stripe for the result of pending checkouts. Stripe's webhook cannot reach
    an app running on 127.0.0.1, so without this a paid checkout would stay Pending."""
    if not os.getenv("STRIPE_SECRET_KEY", "").startswith("sk_test_"):
        return 0
    stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
    updated = 0
    for payment in payments:
        if (
            payment.status != PaymentStatus.PENDING
            or payment.method not in (STRIPE_PAYMENT_METHOD, LEGACY_STRIPE_PAYMENT_METHOD)
            or not payment.stripe_checkout_session_id
        ):
            continue
        try:
            session = stripe.checkout.Session.retrieve(payment.stripe_checkout_session_id)
            session_data = session.to_dict() if hasattr(session, "to_dict") else dict(session)
            if session_data.get("status") == "complete" and session_data.get("payment_status") == "paid":
                event_type = "checkout.session.completed"
            elif session_data.get("status") == "expired":
                event_type = "checkout.session.expired"
            else:
                continue  # still open, or a delayed method that has not finished yet
            _apply_stripe_checkout_event({"type": event_type, "data": {"object": session_data}}, db)
            db.refresh(payment)
            updated += 1
        except Exception:
            db.rollback()
            logger.exception("Could not check Stripe checkout for payment %s", payment.payment_id)
    return updated


@router.post("/payments/stripe/sync")
def sync_stripe_payments(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update this user's pending Stripe payments (as passenger or as driver)."""
    pending = (
        db.query(Payment)
        .join(Booking, Payment.booking_id == Booking.booking_id)
        .join(Trip, Booking.trip_id == Trip.trip_id)
        .filter(
            Payment.status == PaymentStatus.PENDING,
            Payment.stripe_checkout_session_id.isnot(None),
            (Booking.passenger_id == current_user.user_id) | (Trip.driver_id == current_user.user_id),
        )
        .all()
    )
    return {"checked": len(pending), "updated": _sync_pending_stripe_payments(pending, db)}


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

    if payment.method not in MANUAL_PAYMENT_METHODS:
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

@router.put("/drivers/me/bank-details", response_model = BankDetailsResponse)
def save_bank_details(
    payload: BankDetailsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.DRIVER]))
):
    current_user.bank_name = payload.bank_name.strip()
    current_user.bank_account_number = payload.bank_account_number.strip()
    current_user.bank_account_holder = payload.bank_account_holder.strip()

    try:
        db.commit()
        db.refresh(current_user)

    except Exception:
        db.rollback()
        raise HTTPException(
            status_code = status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail = "Unable to save bank details."
        )

    return current_user

@router.get("/drivers/me/bank-details", response_model = BankDetailsResponse)
def view_my_bank_details(
    current_user: User = Depends(require_roles([UserRole.DRIVER]))
):
    return current_user

@router.get("/bookings/{booking_id}/bank-details", response_model = BankDetailsResponse)
def view_driver_bank_details(
    booking_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.PASSENGER]))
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
            detail = "You are not authorised to view this booking."
        )

    trip = db.query(Trip).filter(Trip.trip_id == booking.trip_id).first()
    driver = (
        db.query(User).filter(User.user_id == trip.driver_id).first()
        if trip else None
    )

    if not driver or not driver.bank_account_number:
        raise HTTPException(
            status_code = status.HTTP_404_NOT_FOUND,
            detail = "The driver has not added bank details yet."
        )

    return driver

@router.put("/drivers/me/duitnow-qr")
async def upload_duitnow_qr(
    qr_image: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.DRIVER]))
):
    ext = os.path.splitext(qr_image.filename or "")[1].lower()
    if ext not in QR_ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = "Upload a JPG, PNG or WebP image."
        )

    contents = await qr_image.read()
    if len(contents) == 0 or len(contents) > QR_MAX_BYTES:
        raise HTTPException(
            status_code = status.HTTP_400_BAD_REQUEST,
            detail = "The image must not be empty and must be 2 MB or smaller."
        )

    os.makedirs(QR_UPLOAD_DIR, exist_ok = True)
    path = f"{QR_UPLOAD_DIR}/user_{current_user.user_id}_{uuid.uuid4().hex[:8]}{ext}"
    with open(path, "wb") as file:
        file.write(contents)

    old_path = current_user.duitnow_qr_path
    current_user.duitnow_qr_path = path
    db.commit()

    if old_path and os.path.exists(old_path):
        try:
            os.remove(old_path)
        except OSError:
            pass

    return {"has_qr": True}

def _qr_file_response(path):
    if not path or not os.path.exists(path):
        raise HTTPException(
            status_code = status.HTTP_404_NOT_FOUND,
            detail = "No DuitNow QR has been uploaded."
        )
    return FileResponse(path)

@router.get("/drivers/me/duitnow-qr")
def view_my_duitnow_qr(
    current_user: User = Depends(require_roles([UserRole.DRIVER]))
):
    return _qr_file_response(current_user.duitnow_qr_path)

@router.get("/bookings/{booking_id}/duitnow-qr")
def view_driver_duitnow_qr(
    booking_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles([UserRole.PASSENGER]))
):
    booking = (
        db.query(Booking)
        .filter(
            Booking.booking_id == booking_id,
            Booking.passenger_id == current_user.user_id
        )
        .first()
    )
    if not booking:
        raise HTTPException(
            status_code = status.HTTP_404_NOT_FOUND,
            detail = "Booking not found."
        )

    trip = db.query(Trip).filter(Trip.trip_id == booking.trip_id).first()
    driver = (
        db.query(User).filter(User.user_id == trip.driver_id).first()
        if trip else None
    )
    return _qr_file_response(driver.duitnow_qr_path if driver else None)