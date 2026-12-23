import os
import unittest
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import module3_booking
from database import Base
from models import (
    Booking,
    BookingStatus,
    Payment,
    PaymentStatus,
    Trip,
    TripStatus,
    User,
    UserRole,
)
from schemas_module3 import BookingCancellationRequest
from trip_locations import save_participant_location


class ArrivalCancellationPenaltyTests(unittest.TestCase):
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
        self.environment = patch.dict(os.environ, {
            "STRIPE_SECRET_KEY": "sk_test_unit_test",
            "STRIPE_WEBHOOK_SECRET": "whsec_unit_test",
            "APP_BASE_URL": "https://usmove.example/app",
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)

        self.driver = User(
            full_name="Driver",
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
        self.trip = Trip(
            driver=self.driver,
            origin="USM Library",
            destination="Sungai Dua",
            origin_lat=5.3535,
            origin_lng=100.3012,
            departure_datetime=datetime(2027, 1, 1, 8),
            total_seats=2,
            available_seats=1,
            total_fare=Decimal("12.00"),
            status=TripStatus.ACTIVE,
            arrived_at=datetime.utcnow(),
        )
        self.booking = Booking(
            trip=self.trip,
            passenger=self.passenger,
            seats_booked=1,
            estimated_fare=Decimal("12.00"),
            status=BookingStatus.CONFIRMED,
        )
        self.db.add(self.booking)
        self.db.commit()
        self.db.refresh(self.booking)
        save_participant_location(
            self.db,
            self.trip.trip_id,
            self.passenger.user_id,
            5.3535,
            100.3012,
            10,
        )
        self.db.commit()
        self.original_stripe_key = module3_booking.stripe.api_key
        self.addCleanup(setattr, module3_booking.stripe, "api_key", self.original_stripe_key)

    def test_arrival_cancellation_requires_stripe_penalty_before_releasing_seat(self):
        with patch.object(
            module3_booking.stripe.checkout.Session,
            "create",
            return_value=SimpleNamespace(
                id="cs_test_penalty",
                url="https://checkout.stripe.test/penalty",
            ),
        ) as create_session:
            response = module3_booking.cancel_booking(
                self.booking.booking_id,
                BookingCancellationRequest(reason="Passenger cancelled after arrival"),
                self.db,
                self.passenger,
            )

        self.assertEqual(response["penalty_amount"], Decimal("3.00"))
        self.assertEqual(response["checkout_url"], "https://checkout.stripe.test/penalty")
        self.db.refresh(self.booking)
        self.db.refresh(self.trip)
        payment = (
            self.db.query(Payment)
            .filter(Payment.payment_type == "Cancellation penalty")
            .one()
        )
        self.assertEqual(payment.status, PaymentStatus.PENDING)
        self.assertEqual(self.booking.status, BookingStatus.CONFIRMED)
        self.assertIsNotNone(self.booking.cancellation_requested_at)
        self.assertEqual(self.trip.available_seats, 1)
        self.assertEqual(
            create_session.call_args.kwargs["line_items"][0]["price_data"]["unit_amount"],
            300,
        )

        event = {
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_test_penalty",
                    "metadata": {
                        "payment_id": str(payment.payment_id),
                        "booking_id": str(self.booking.booking_id),
                    },
                    "payment_status": "paid",
                    "currency": "myr",
                    "amount_total": 300,
                }
            },
        }
        module3_booking._apply_stripe_checkout_event(event, self.db)

        self.db.refresh(payment)
        self.db.refresh(self.booking)
        self.db.refresh(self.trip)
        self.assertEqual(payment.status, PaymentStatus.RECORDED)
        self.assertEqual(self.booking.status, BookingStatus.CANCELLED)
        self.assertIsNone(self.booking.cancellation_requested_at)
        self.assertEqual(self.trip.available_seats, 2)


if __name__ == "__main__":
    unittest.main()
