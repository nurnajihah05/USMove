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
    mark_trip_arrived,
    stop_driver_location_sharing,
    update_passenger_location,
    update_driver_location,
    update_trip_status,
)
from module3_booking import cancel_booking
from schemas_module2 import DriverLocationUpdateRequest, TripStatusRequest
from schemas_module3 import BookingCancellationRequest
from trip_locations import save_participant_location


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
            origin_lat=5.3535,
            origin_lng=100.3012,
            destination_lat=5.3571,
            destination_lng=100.2963,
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
        save_participant_location(
            self.db,
            self.trip.trip_id,
            self.passenger.user_id,
            5.3535,
            100.3012,
            10,
        )
        save_participant_location(
            self.db,
            self.trip.trip_id,
            self.driver.user_id,
            5.3571,
            100.2963,
            10,
        )
        self.db.commit()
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

    def test_driver_can_mark_arrival_without_pickup_geofence(self):
        result = mark_trip_arrived(self.trip.trip_id, self.db, self.driver)

        self.assertIsNotNone(result.arrived_at)

        other_trip = Trip(
            driver=self.driver,
            origin="USM Library",
            destination="Queensbay",
            origin_lat=5.3535,
            origin_lng=100.3012,
            destination_lat=5.3340,
            destination_lng=100.3067,
            departure_datetime=datetime.now() + timedelta(days=1),
            total_seats=1,
            available_seats=1,
            total_fare=Decimal("10.00"),
            status=TripStatus.ACTIVE,
        )
        self.db.add(other_trip)
        self.db.flush()
        self.db.add(
            Booking(
                trip=other_trip,
                passenger=self.other_passenger,
                seats_booked=1,
                estimated_fare=Decimal("10.00"),
                status=BookingStatus.CONFIRMED,
            )
        )
        save_participant_location(
            self.db,
            other_trip.trip_id,
            self.driver.user_id,
            5.3571,
            100.2963,
            10,
        )
        self.db.commit()
        result = mark_trip_arrived(other_trip.trip_id, self.db, self.driver)
        self.assertIsNotNone(result.arrived_at)

    def test_passenger_location_endpoint_accepts_confirmed_participant(self):
        location = update_passenger_location(
            self.trip.trip_id,
            self.payload,
            self.db,
            self.passenger,
        )
        self.assertEqual(location.latitude, self.payload.latitude)

    def test_cancelling_the_last_confirmed_booking_removes_shared_location(self):
        # driver still on the way (about 1 km from the pickup), so no arrival penalty applies
        on_the_way = DriverLocationUpdateRequest(latitude=5.3620, longitude=100.3080, accuracy_m=10)
        update_driver_location(self.trip.trip_id, on_the_way, self.db, self.driver)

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

class AutomaticTripProgressTests(unittest.TestCase):
    """Driver GPS moves the trip forward: arrived -> started -> completed."""

    setUp = DriverLocationTests.setUp  # same trip, driver and confirmed booking

    def drive_to(self, latitude, longitude):
        return update_driver_location(
            self.trip.trip_id,
            DriverLocationUpdateRequest(latitude=latitude, longitude=longitude, accuracy_m=10),
            self.db,
            self.driver,
        )

    def test_far_from_pickup_changes_nothing(self):
        result = self.drive_to(5.3620, 100.3080)
        self.db.refresh(self.trip)
        self.assertIsNone(result.auto_change)
        self.assertIsNone(self.trip.arrived_at)
        self.assertEqual(self.trip.status, TripStatus.ACTIVE)

    def test_reaching_pickup_marks_driver_arrived(self):
        result = self.drive_to(5.3536, 100.3013)  # about 15 m from the pickup
        self.db.refresh(self.trip)
        self.assertEqual(result.auto_change, "arrived")
        self.assertIsNotNone(self.trip.arrived_at)
        self.assertEqual(self.trip.status, TripStatus.ACTIVE)

    def test_driving_off_after_arrival_starts_the_trip(self):
        self.drive_to(5.3536, 100.3013)
        result = self.drive_to(5.3560, 100.2990)  # about 370 m away from the pickup
        self.db.refresh(self.trip)
        self.assertEqual(result.auto_change, "started")
        self.assertEqual(self.trip.status, TripStatus.ONGOING)

    def test_rough_laptop_location_is_ignored(self):
        result = update_driver_location(
            self.trip.trip_id,
            DriverLocationUpdateRequest(latitude=5.3536, longitude=100.3013, accuracy_m=800),
            self.db,
            self.driver,
        )
        self.db.refresh(self.trip)
        self.assertIsNone(result.auto_change)
        self.assertIsNone(self.trip.arrived_at)

    def test_moving_away_without_arriving_does_not_start(self):
        result = self.drive_to(5.3560, 100.2990)
        self.db.refresh(self.trip)
        self.assertIsNone(result.auto_change)
        self.assertEqual(self.trip.status, TripStatus.ACTIVE)

    def test_reaching_destination_completes_trip_and_bookings(self):
        self.drive_to(5.3536, 100.3013)
        self.drive_to(5.3560, 100.2990)
        result = self.drive_to(5.3571, 100.2964)  # at the destination
        self.db.refresh(self.trip)
        self.db.refresh(self.booking)
        self.assertEqual(result.auto_change, "completed")
        self.assertEqual(self.trip.status, TripStatus.COMPLETED)
        self.assertEqual(self.booking.status, BookingStatus.COMPLETED)
        self.assertIsNone(
            self.db.query(DriverLocation)
            .filter(DriverLocation.trip_id == self.trip.trip_id)
            .first()
        )
