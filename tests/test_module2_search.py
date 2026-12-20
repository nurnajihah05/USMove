import unittest
from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (
    DriverDocument,
    Trip,
    TripStatus,
    User,
    UserRole,
    Vehicle,
    VerificationStatus,
)
from module2_trip import SUPPORTED_LOCATIONS, create_trip, fare_per_passenger, recommend_trips, search_trips
from schemas_module2 import TripCreateRequest

# Use places the app currently allows (from campus_routes.csv), so tests pass with any route list
PLACE_A, PLACE_B, PLACE_C = SUPPORTED_LOCATIONS[:3]


class Module2SearchTests(unittest.TestCase):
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

        driver = User(
            full_name="Test Driver",
            email="driver@student.usm.my",
            password_hash="unused",
            role=UserRole.DRIVER,
            is_verified=True,
        )
        self.trip = Trip(
            driver=driver,
            origin=PLACE_A,
            destination=PLACE_B,
            departure_datetime=datetime.now().replace(second=0, microsecond=0) + timedelta(days=2),
            total_seats=4,
            available_seats=4,
            total_fare=Decimal("10.00"),
            status=TripStatus.ACTIVE,
        )
        self.db.add(self.trip)
        self.db.commit()
        self.db.refresh(self.trip)

    def test_listed_per_passenger_fare_matches_booking_fare(self):
        self.assertEqual(fare_per_passenger(self.trip), Decimal("2.50"))

    def test_approved_driver_can_publish_a_trip_to_the_database(self):
        driver = User(
            full_name="Approved Driver",
            email="approved-driver@student.usm.my",
            password_hash="unused",
            role=UserRole.DRIVER,
            is_verified=True,
            vehicle=Vehicle(
                car_model="Test Car",
                licence_plate="TEST123",
                max_seats=3,
            ),
            documents=DriverDocument(
                driving_licence_path="licence.pdf",
                road_tax_path="roadtax.pdf",
                status=VerificationStatus.APPROVED,
            ),
        )
        self.db.add(driver)
        self.db.commit()
        payload = TripCreateRequest(
            origin=PLACE_C,
            destination=PLACE_A,
            departure_datetime=datetime.now() + timedelta(days=1),
            available_seats=3,
            total_fare=Decimal("12.00"),
        )

        published = create_trip(payload, self.db, driver)

        self.assertEqual(published.driver_id, driver.user_id)
        self.assertEqual(published.available_seats, 3)
        self.assertEqual(published.estimated_fare_per_passenger, Decimal("4.00"))
        self.assertIsNotNone(self.db.get(Trip, published.trip_id))

    def test_search_filters_by_date_and_departure_time(self):
        date = self.trip.departure_datetime.strftime("%Y-%m-%d")
        time = self.trip.departure_datetime.strftime("%H:%M")

        trips = search_trips(
            pickup=PLACE_A,
            destination=PLACE_B,
            date=date,
            preferred_time=time,
            seats_needed=1,
            db=self.db,
        )

        self.assertEqual([trip.trip_id for trip in trips], [self.trip.trip_id])

    def test_preferred_time_requires_a_date(self):
        with self.assertRaises(HTTPException) as raised:
            search_trips(
                pickup=None,
                destination=None,
                date=None,
                preferred_time="08:30",
                seats_needed=1,
                db=self.db,
            )

        self.assertEqual(raised.exception.status_code, 400)

    def test_recommendations_rank_exact_route_first(self):
        trips = recommend_trips(
            pickup=PLACE_A,
            destination=PLACE_B,
            departure_datetime=self.trip.departure_datetime,
            seats_needed=1,
            db=self.db,
        )

        self.assertEqual(trips[0].trip_id, self.trip.trip_id)
        self.assertEqual(trips[0].match_score, 100.0)


if __name__ == "__main__":
    unittest.main()
