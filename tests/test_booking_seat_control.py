import unittest
from datetime import datetime
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import BookingStatus, Trip, TripStatus, User, UserRole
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
            available_seats=2,
            total_fare=Decimal("10.00"),
            status=TripStatus.ACTIVE,
        )
        self.db.add_all([self.driver, *passengers, trip])
        self.db.commit()
        self.db.refresh(trip)
        self.trip = trip
        self.passengers = passengers

    def test_request_reserves_requested_seats_and_rejection_releases_them(self):
        booking = create_booking(
            BookingCreateRequest(
                trip_id=self.trip.trip_id,
                seats_booked=2,
                latitude=5.3535,
                longitude=100.3012,
                accuracy_m=10,
            ),
            self.db,
            self.passengers[0],
        )
        self.db.refresh(self.trip)
        self.assertEqual(self.trip.available_seats, 0)

        with self.assertRaises(HTTPException) as raised:
            create_booking(
                BookingCreateRequest(
                    trip_id=self.trip.trip_id,
                    seats_booked=1,
                    latitude=5.3535,
                    longitude=100.3012,
                    accuracy_m=10,
                ),
                self.db,
                self.passengers[1],
            )

        self.assertEqual(raised.exception.status_code, 409)

        decide_booking(
            booking.booking_id,
            BookingDecisionRequest(action="reject"),
            self.db,
            self.driver,
        )
        self.db.refresh(self.trip)
        self.db.refresh(booking)
        self.assertEqual(self.trip.available_seats, 2)
        self.assertEqual(booking.status, BookingStatus.REJECTED)

    def test_acceptance_does_not_deduct_reserved_seats_twice(self):
        booking = create_booking(
            BookingCreateRequest(
                trip_id=self.trip.trip_id,
                seats_booked=1,
                latitude=5.3535,
                longitude=100.3012,
                accuracy_m=10,
            ),
            self.db,
            self.passengers[0],
        )

        self.assertEqual(booking.estimated_fare, Decimal("10.00"))
        self.db.refresh(self.trip)
        self.assertEqual(self.trip.available_seats, 1)

        decide_booking(
            booking.booking_id,
            BookingDecisionRequest(
                action="accept",
                latitude=5.3535,
                longitude=100.3012,
                accuracy_m=10,
            ),
            self.db,
            self.driver,
        )
        self.db.refresh(self.trip)
        self.assertEqual(self.trip.available_seats, 1)

        cancel_booking(
            booking.booking_id,
            BookingCancellationRequest(reason="Cancelled by passenger"),
            self.db,
            self.passengers[0],
        )
        self.db.refresh(self.trip)
        self.assertEqual(self.trip.available_seats, 2)

    def test_passenger_cancellation_releases_pending_seats(self):
        booking = create_booking(
            BookingCreateRequest(
                trip_id=self.trip.trip_id,
                seats_booked=2,
                latitude=5.3535,
                longitude=100.3012,
                accuracy_m=10,
            ),
            self.db,
            self.passengers[0],
        )

        cancel_booking(
            booking.booking_id,
            BookingCancellationRequest(reason="Cancelled by passenger"),
            self.db,
            self.passengers[0],
        )

        self.db.refresh(self.trip)
        self.assertEqual(self.trip.available_seats, 2)

    def test_booking_response_includes_passenger_and_driver_names(self):
        booking = create_booking(
            BookingCreateRequest(
                trip_id=self.trip.trip_id,
                seats_booked=1,
                latitude=5.3535,
                longitude=100.3012,
                accuracy_m=10,
            ),
            self.db,
            self.passengers[0],
        )
        response = BookingResponse.model_validate(booking)

        self.assertEqual(response.passenger_name, "Passenger 0")
        self.assertEqual(response.driver_name, "Test Driver")


if __name__ == "__main__":
    unittest.main()
