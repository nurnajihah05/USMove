import unittest
from datetime import datetime, timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (
    Booking,
    BookingStatus,
    DriverDocument,
    Trip,
    TripStatus,
    User,
    UserRole,
    Vehicle,
    VerificationStatus,
)
from module2_trip import (
    SUPPORTED_LOCATIONS,
    create_trip,
    fare_per_passenger,
    geocode_trip_location,
    recommend_trips,
    search_trips,
)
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

    def test_listed_fare_matches_the_estimate_for_a_new_booking(self):
        self.assertEqual(fare_per_passenger(self.trip), Decimal("10.00"))

    def test_listed_fare_shares_total_with_confirmed_passengers(self):
        passenger = User(
            full_name="Confirmed Passenger",
            email="confirmed-passenger@student.usm.my",
            password_hash="unused",
            role=UserRole.PASSENGER,
            is_verified=True,
        )
        self.trip.bookings.append(
            Booking(
                passenger=passenger,
                seats_booked=1,
                estimated_fare=Decimal("10.00"),
                status=BookingStatus.CONFIRMED,
            )
        )

        self.assertEqual(fare_per_passenger(self.trip), Decimal("5.00"))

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
        self.assertEqual(published.estimated_fare_per_passenger, Decimal("12.00"))
        self.assertIsNotNone(self.db.get(Trip, published.trip_id))

    def test_driver_can_publish_a_trip_with_map_selected_locations(self):
        driver = User(
            full_name="Map Driver",
            email="map-driver@student.usm.my",
            password_hash="unused",
            role=UserRole.DRIVER,
            is_verified=True,
            vehicle=Vehicle(
                car_model="Test Car",
                licence_plate="MAP123",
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
            origin="Outside USM pickup",
            destination="Nearby student residence",
            origin_lat=5.367,
            origin_lng=100.299,
            destination_lat=5.372,
            destination_lng=100.305,
            departure_datetime=datetime.now() + timedelta(days=1),
            available_seats=2,
            total_fare=Decimal("15.00"),
        )

        published = create_trip(payload, self.db, driver)

        self.assertEqual(published.origin, "Outside USM pickup")
        self.assertEqual(published.destination, "Nearby student residence")
        self.assertEqual(published.origin_lat, 5.367)
        self.assertEqual(published.destination_lng, 100.305)

    def test_map_trip_requires_coordinates_for_both_locations(self):
        with self.assertRaises(ValidationError):
            TripCreateRequest(
                origin="Outside USM pickup",
                destination="Nearby student residence",
                origin_lat=5.367,
                departure_datetime=datetime.now() + timedelta(days=1),
                available_seats=2,
                total_fare=Decimal("15.00"),
            )

    def test_map_click_is_resolved_to_a_human_readable_address(self):
        response_body = (
            b'{"results":[{"formattedAddress":"USM Library, Gelugor, Penang",'
            b'"location":{"latitude":5.3535,"longitude":100.3012}}]}'
        )
        with patch.dict("os.environ", {"GOOGLE_GEOCODING_API_KEY": "test-key"}), patch(
            "module2_trip.urlopen",
            return_value=BytesIO(response_body),
        ) as urlopen:
            result = geocode_trip_location(5.3535, 100.3012, None, self.trip.driver)

        self.assertEqual(result["label"], "USM Library, Gelugor, Penang")
        self.assertEqual(result["latitude"], 5.3535)
        request = urlopen.call_args.args[0]
        self.assertIn("/v4/geocode/location/5.3535,100.3012", request.full_url)
        self.assertEqual(request.get_header("X-goog-api-key"), "test-key")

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
