import unittest
from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (
    Booking,
    BookingStatus,
    DriverLocation,
    Trip,
    TripStatus,
    User,
    UserRole,
)
from module2_trip import (
    get_driver_location,
    stop_driver_location_sharing,
    update_driver_location,
    update_trip_status,
)
from module3_booking import cancel_booking
from schemas_module2 import DriverLocationUpdateRequest, TripStatusRequest
from schemas_module3 import BookingCancellationRequest


class DriverLocationTests(unittest.TestCase):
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
        self.passenger = User(
            full_name="Confirmed Passenger",
            email="passenger@student.usm.my",
            password_hash="unused",
            role=UserRole.PASSENGER,
            is_verified=True,
        )
        self.other_passenger = User(
            full_name="Other Passenger",
            email="other@student.usm.my",
            password_hash="unused",
            role=UserRole.PASSENGER,
            is_verified=True,
        )
        self.trip = Trip(
            driver=self.driver,
            origin="USM Library",
            destination="Sungai Dua",
            departure_datetime=datetime.now() + timedelta(days=1),
            total_seats=2,
            available_seats=1,
            total_fare=Decimal("10.00"),
            status=TripStatus.ACTIVE,
        )
        self.booking = Booking(
            trip=self.trip,
            passenger=self.passenger,
            seats_booked=1,
            estimated_fare=Decimal("5.00"),
            status=BookingStatus.CONFIRMED,
        )
        self.db.add_all([self.driver, self.passenger, self.other_passenger, self.trip, self.booking])
        self.db.commit()
        self.db.refresh(self.trip)
        self.db.refresh(self.booking)
        self.payload = DriverLocationUpdateRequest(
            latitude=5.3535,
            longitude=100.3012,
            accuracy_m=10,
        )

    def test_driver_location_is_visible_only_to_driver_and_confirmed_passenger(self):
        location = update_driver_location(self.trip.trip_id, self.payload, self.db, self.driver)

        self.assertEqual(location.latitude, self.payload.latitude)
        self.assertEqual(
            get_driver_location(self.trip.trip_id, self.db, self.passenger).longitude,
            self.payload.longitude,
        )
        with self.assertRaises(HTTPException) as raised:
            get_driver_location(self.trip.trip_id, self.db, self.other_passenger)
        self.assertEqual(raised.exception.status_code, 403)

    def test_location_sharing_requires_a_confirmed_booking(self):
        self.booking.status = BookingStatus.PENDING
        self.db.commit()

        with self.assertRaises(HTTPException) as raised:
            update_driver_location(self.trip.trip_id, self.payload, self.db, self.driver)

        self.assertEqual(raised.exception.status_code, 403)

    def test_cancelling_the_last_confirmed_booking_removes_shared_location(self):
        update_driver_location(self.trip.trip_id, self.payload, self.db, self.driver)

        cancel_booking(
            self.booking.booking_id,
            BookingCancellationRequest(reason="Cancelled by passenger"),
            self.db,
            self.passenger,
        )

        self.assertIsNone(
            self.db.query(DriverLocation)
            .filter(DriverLocation.trip_id == self.trip.trip_id)
            .first()
        )

    def test_driver_can_stop_sharing_and_trip_cancellation_clears_location(self):
        update_driver_location(self.trip.trip_id, self.payload, self.db, self.driver)
        stop_driver_location_sharing(self.trip.trip_id, self.db, self.driver)
        self.assertIsNone(
            self.db.query(DriverLocation)
            .filter(DriverLocation.trip_id == self.trip.trip_id)
            .first()
        )

        update_driver_location(self.trip.trip_id, self.payload, self.db, self.driver)
        update_trip_status(
            self.trip.trip_id,
            TripStatusRequest(status=TripStatus.CANCELLED),
            self.db,
            self.driver,
        )
        self.assertIsNone(
            self.db.query(DriverLocation)
            .filter(DriverLocation.trip_id == self.trip.trip_id)
            .first()
        )

    def test_trip_cancellation_accepts_legacy_american_spelling(self):
        result = update_trip_status(
            self.trip.trip_id,
            TripStatusRequest.model_validate({"status": "Canceled"}),
            self.db,
            self.driver,
        )

        self.assertEqual(result.status, TripStatus.CANCELLED)

    def test_stale_location_is_not_returned(self):
        location = update_driver_location(self.trip.trip_id, self.payload, self.db, self.driver)
        location.updated_at = datetime.utcnow() - timedelta(seconds=91)
        self.db.commit()

        with self.assertRaises(HTTPException) as raised:
            get_driver_location(self.trip.trip_id, self.db, self.passenger)

        self.assertEqual(raised.exception.status_code, 404)
        self.assertIsNone(
            self.db.query(DriverLocation)
            .filter(DriverLocation.trip_id == self.trip.trip_id)
            .first()
        )


if __name__ == "__main__":
    unittest.main()
