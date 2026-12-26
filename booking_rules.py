# Shared fare and trip-lifecycle for M2 & M3
from  decimal import Decimal, ROUND_HALF_UP

from models import Booking, BookingStatus, Payment, PaymentStatus, Trip

MONEY = Decimal("0.01")
SHARING_STATUSES = (BookingStatus.CONFIRMED, BookingStatus.COMPLETED)

def _money(value: Decimal) -> Decimal:
    return value.quantize(MONEY, rounding = ROUND_HALF_UP)

def confirmed_seat_count(trip: Trip) -> int:
    return sum(b.seats_booked for b in trip.bookings if b.status in SHARING_STATUSES)

def fare_per_passenger(trip: Trip) -> Decimal:
    # Current fare per passenger: total fare / confirmed passengers (min 1)
    sharing = confirmed_seat_count(trip) or 1
    return _money(Decimal(str(trip.total_fare)) / Decimal(sharing))

def estimate_booking_fare(trip: Trip, seats: int) -> Decimal:
    # estimate fare for a new booking as if it joined the confirmed passengers
    sharing = confirmed_seat_count(trip) + seats
    return _money(Decimal(str(trip.total_fare)) / Decimal(sharing) * Decimal(seats))

def finalize_trip_fares(trip: Trip) -> None:
    # Lock each confirmed booking's fare based on the final passenger count
    sharing = confirmed_seat_count(trip)
    if not sharing:
        return
    per_seat = Decimal(str(trip.total_fare)) / Decimal(sharing)
    for booking in trip.bookings:
        if booking.status == BookingStatus.CONFIRMED:
            booking.finalized_fare = _money(per_seat * booking.seats_booked)

def reject_pending_bookings(trip: Trip) -> None:
    for booking in trip.bookings:
        if booking.status == BookingStatus.PENDING:
            booking.status = BookingStatus.REJECTED

def complete_trip_bookings(trip: Trip) -> None:
    for booking in trip.bookings:
        if booking.status == BookingStatus.CONFIRMED:
            booking.status = BookingStatus.COMPLETED

def cancel_trip_bookings(db, trip: Trip) -> None:
    # Driver cancelled the trip: cancel bookings and fail their pending payments
    for booking in trip.bookings:
        if booking.status in (BookingStatus.PENDING, BookingStatus.CONFIRMED):
            booking.status = BookingStatus.CANCELLED
            db.query(Payment).filter(
                Payment.booking_id == booking.booking_id,
                Payment.status == PaymentStatus.PENDING,
            ).update({Payment.status: PaymentStatus.FAILED}, synchronize_session = False)

MATCH_WEIGHTS = {"pickup": 0.35, "destination": 0.35, "time": 0.30}

def calculate_match_score(
    pickup_distance_km,
    destination_distance_km,
    time_difference_seconds,
    pickup_radius_km,
    destination_radius_km,
    window_seconds,
):
    """Weighted multi-criteria match score from 0 to 100."""
    pickup_score = max(0.0, 1 - pickup_distance_km / pickup_radius_km)
    destination_score = max(0.0, 1 - destination_distance_km / destination_radius_km)
    time_score = max(0.0, 1 - time_difference_seconds / window_seconds)
    return round(
        (
            MATCH_WEIGHTS["pickup"] * pickup_score
            + MATCH_WEIGHTS["destination"] * destination_score
            + MATCH_WEIGHTS["time"] * time_score
        ) * 100,
        2,
    )