import unittest
from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import Booking, BookingStatus, Trip, TripStatus, User, UserRole
from module4_dashboard import create_booking_review, flag_review, list_driver_reviews
from schemas_dashboard import ReviewCreateRequest, ReviewFlagRequest
from security import create_access_token, get_current_user


class ReviewModerationTests(unittest.TestCase):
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
            full_name="Review Target",
            email="driver@student.usm.my",
            password_hash="unused",
            role=UserRole.DRIVER,
            is_verified=True,
        )
        self.passenger = User(
            full_name="Passenger",
            email="passenger@student.usm.my",
            password_hash="unused",
            role=UserRole.PASSENGER,
            is_verified=True,
        )
        self.admin = User(
            full_name="Admin",
            email="admin@student.usm.my",
            password_hash="unused",
            role=UserRole.ADMIN,
            is_verified=True,
        )
        self.trip = Trip(
            driver=self.driver,
            origin="USM Library",
            destination="Sungai Dua",
            departure_datetime=datetime.now() - timedelta(hours=1),
            total_seats=2,
            available_seats=1,
            total_fare=Decimal("10.00"),
            status=TripStatus.COMPLETED,
        )
        self.booking = Booking(
            trip=self.trip,
            passenger=self.passenger,
            seats_booked=1,
            estimated_fare=Decimal("5.00"),
            status=BookingStatus.COMPLETED,
        )
        self.db.add_all([self.driver, self.passenger, self.admin, self.booking])
        self.db.commit()
        self.db.refresh(self.booking)

    def test_low_rating_warns_without_suspending_driver(self):
        review = create_booking_review(
            self.booking.booking_id,
            ReviewCreateRequest(rating=2, comment="Unsafe driving"),
            self.db,
            self.passenger,
        )

        self.db.refresh(self.driver)
        self.assertEqual(review.rating, 2)
        self.assertEqual(self.driver.warning_count, 1)
        self.assertIsNone(self.driver.suspended_until)
        self.assertIsNone(self.driver.suspension_reason)

        token = create_access_token(self.driver.user_id, self.driver.role.value)
        authenticated_driver = get_current_user(
            HTTPAuthorizationCredentials(scheme="Bearer", credentials=token),
            self.db,
        )
        self.assertEqual(authenticated_driver.user_id, self.driver.user_id)

    def test_admin_flagged_comment_warns_without_suspending_driver(self):
        review = create_booking_review(
            self.booking.booking_id,
            ReviewCreateRequest(rating=5, comment="Excellent trip"),
            self.db,
            self.passenger,
        )

        flagged = flag_review(
            review.review_id,
            ReviewFlagRequest(reason="Contains prohibited personal information"),
            self.db,
            self.admin,
        )

        self.db.refresh(self.driver)
        self.assertIsNotNone(flagged.flagged_at)
        self.assertEqual(self.driver.warning_count, 1)
        self.assertIsNone(self.driver.suspended_until)

    def test_driver_can_read_public_passenger_reviews(self):
        review = create_booking_review(
            self.booking.booking_id,
            ReviewCreateRequest(rating=5, comment="Excellent trip"),
            self.db,
            self.passenger,
        )

        reviews = list_driver_reviews(self.driver.user_id, self.db, self.driver)

        self.assertEqual([item.review_id for item in reviews], [review.review_id])

    def test_flagging_low_rating_does_not_duplicate_warning_or_suspend_driver(self):
        review = create_booking_review(
            self.booking.booking_id,
            ReviewCreateRequest(rating=1, comment="Unsafe driving"),
            self.db,
            self.passenger,
        )
        flag_review(
            review.review_id,
            ReviewFlagRequest(reason="Contains prohibited personal information"),
            self.db,
            self.admin,
        )

        self.db.refresh(self.driver)
        self.assertEqual(self.driver.warning_count, 1)
        self.assertIsNone(self.driver.suspended_until)

    def test_review_is_only_available_after_completed_booking(self):
        self.booking.status = BookingStatus.CONFIRMED
        self.db.commit()

        with self.assertRaises(HTTPException) as raised:
            create_booking_review(
                self.booking.booking_id,
                ReviewCreateRequest(rating=5, comment="Good"),
                self.db,
                self.passenger,
            )

        self.assertEqual(raised.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
