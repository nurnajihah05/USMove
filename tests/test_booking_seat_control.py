import unittest
from datetime import datetime
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import Booking, BookingStatus, Trip, TripStatus, User, UserRole
from module3_booking import cancel_booking, create_booking, decide_booking
from schemas_module3 import (
    BookingCancellationRequest,
    BookingCreateRequest,
    BookingDecisionRequest,
    BookingResponse,
)


class BookingSeatControlTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=engine)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(engine.dispose)
        self.addCleanup(self.db.close)

        self.driver = User(
            full_name="Test Driver",
            email="driver@student.usm.my",
            password_hash="unused",
            role=UserRole.DRIVER,
            is_verified=True,
        )
        passengers = [
            User(
                full_name=f"Passenger {index}",
                email=f"passenger{index}@student.usm.my",
                password_hash="unused",
                role=UserRole.PASSENGER,
                is_verified=True,
            )
            for index in range(2)
        ]
        trip = Trip(
            driver=self.driver,
            origin="USM Library",
            destination="Sungai Dua",
            departure_datetime=datetime(2027, 1, 1, 8),
            total_seats=2,
            available_seats=1,
            total_fare=Decimal("10.00"),
            status=TripStatus.ACTIVE,
        )
        bookings = [
            Booking(
                trip=trip,
                passenger=passenger,
                seats_booked=1,
                estimated_fare=Decimal("5.00"),
                status=BookingStatus.PENDING,
            )
            for passenger in passengers
        ]
        self.db.add_all([self.driver, *passengers, trip, *bookings])
        self.db.commit()
        self.db.refresh(trip)
        self.db.refresh(bookings[0])
        self.db.refresh(bookings[1])
        self.trip = trip
        self.bookings = bookings

    def test_only_one_request_can_be_accepted_for_the_last_seat(self):
        decide_booking(
            self.bookings[0].booking_id,
            BookingDecisionRequest(action="accept"),
            self.db,
            self.driver,
        )

        with self.assertRaises(HTTPException) as raised:
            decide_booking(
                self.bookings[1].booking_id,
                BookingDecisionRequest(action="accept"),
                self.db,
                self.driver,
            )

        self.db.refresh(self.trip)
        self.db.refresh(self.bookings[1])
        self.assertEqual(raised.exception.status_code, 409)
        self.assertEqual(self.trip.available_seats, 0)
        self.assertEqual(self.bookings[1].status, BookingStatus.PENDING)

    def test_booking_acceptance_and_cancellation_update_seats_and_fare(self):
        booking = create_booking(
            BookingCreateRequest(trip_id=self.trip.trip_id, seats_booked=1),
            self.db,
            self.bookings[0].passenger,
        )

        self.assertEqual(booking.estimated_fare, Decimal("10.00"))

        decide_booking(
            booking.booking_id,
            BookingDecisionRequest(action="accept"),
            self.db,
            self.driver,
        )
        self.db.refresh(self.trip)
        self.assertEqual(self.trip.available_seats, 0)

        cancel_booking(
            booking.booking_id,
            BookingCancellationRequest(reason="Cancelled by passenger"),
            self.db,
            self.bookings[0].passenger,
        )
        self.db.refresh(self.trip)
        self.assertEqual(self.trip.available_seats, 1)

    def test_booking_response_includes_passenger_and_driver_names(self):
        response = BookingResponse.model_validate(self.bookings[0])

        self.assertEqual(response.passenger_name, "Passenger 0")
        self.assertEqual(response.driver_name, "Test Driver")


if __name__ == "__main__":
    unittest.main()
