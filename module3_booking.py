from decimal import Decimal, ROUND_HALF_UP

from fastapi import APIRouter, Depends, HTTPException, TripStatus
from sqlalchemy.orm import Session

from database import get_db
from models import (User, UserRole, Trip, TripStatus, Booking, BookingStatus,)
from schemas_module3 import (
    BookingCreateRequest,
    BookingDecisionRequest,
    BookingCancellationRequest,
    BookingResponse,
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
        db.query(Trip).filter(Trip.trip_id == payload.trip_id.first())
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
        Decimal(str(trip.total_fare)) / Decimal(str(total_seats)) * Decimal(payload.seats_booked)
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