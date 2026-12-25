import os
import unittest
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import module3_booking
from database import Base
from models import Booking, BookingStatus, PaymentStatus, Trip, TripStatus, User, UserRole


class StripeCheckoutTests(unittest.TestCase):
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
            "APP_BASE_URL": "http://localhost:8000/app",
        })
        self.environment.start()
        self.addCleanup(self.environment.stop)

        self.driver = User(
            full_name="Test Driver",
            email="driver@student.usm.my",
            password_hash="unused",
            role=UserRole.DRIVER,
            is_verified=True,
        )
        self.passenger = User(
            full_name="Test Passenger",
            email="passenger@student.usm.my",
            password_hash="unused",
            role=UserRole.PASSENGER,
            is_verified=True,
        )
        self.booking = Booking(
            trip=Trip(
                driver=self.driver,
                origin="USM Library",
                destination="Sungai Dua",
                departure_datetime=datetime(2027, 1, 1, 8),
                total_seats=2,
                available_seats=1,
                total_fare=Decimal("10.00"),
                status=TripStatus.ACTIVE,
            ),
            passenger=self.passenger,
            seats_booked=1,
            estimated_fare=Decimal("8.50"),
            status=BookingStatus.COMPLETED,
        )
        self.db.add(self.booking)
        self.db.commit()
        self.db.refresh(self.booking)
        self.original_stripe_key = module3_booking.stripe.api_key
        self.addCleanup(setattr, module3_booking.stripe, "api_key", self.original_stripe_key)

    def create_checkout(self):
        with patch.object(
            module3_booking.stripe.checkout.Session,
            "create",
            return_value=SimpleNamespace(id="cs_test_123", url="https://checkout.stripe.test/session"),
        ) as create_session:
            response = module3_booking.create_stripe_checkout(
                self.booking.booking_id,
                self.db,
                self.passenger,
            )
        self.db.refresh(self.booking)
        payment = self.booking.payments[0]
        return response, payment, create_session

    def test_checkout_uses_server_fare_and_test_card_flow(self):
        response, payment, create_session = self.create_checkout()

        self.assertEqual(response["checkout_url"], "https://checkout.stripe.test/session")
        self.assertEqual(payment.amount, Decimal("8.50"))
        self.assertEqual(payment.status, PaymentStatus.PENDING)
        self.assertEqual(payment.method, "Stripe Checkout")
        self.assertEqual(payment.stripe_checkout_session_id, "cs_test_123")
        create_session.assert_called_once()
        args = create_session.call_args.kwargs
        self.assertNotIn("payment_method_types", args)
        self.assertEqual(args["line_items"][0]["price_data"]["currency"], "myr")
        self.assertEqual(args["line_items"][0]["price_data"]["unit_amount"], 850)
        self.assertEqual(args["metadata"]["payment_id"], str(payment.payment_id))

    def test_checkout_rejects_live_key(self):
        with patch.dict(os.environ, {"STRIPE_SECRET_KEY": "sk_live_not_allowed"}):
            with self.assertRaises(HTTPException) as raised:
                module3_booking.create_stripe_checkout(
                    self.booking.booking_id,
                    self.db,
                    self.passenger,
                )

        self.assertEqual(raised.exception.status_code, 503)

    def test_signed_checkout_event_records_matching_payment(self):
        _, payment, _ = self.create_checkout()
        event = {
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_test_123",
                    "metadata": {
                        "payment_id": str(payment.payment_id),
                        "booking_id": str(self.booking.booking_id),
                    },
                    "payment_status": "paid",
                    "currency": "myr",
                    "amount_total": 850,
                }
            },
        }

        module3_booking._apply_stripe_checkout_event(event, self.db)

        self.db.refresh(payment)
        self.assertEqual(payment.status, PaymentStatus.RECORDED)
        self.assertIsNotNone(payment.recorded_at)

    def test_sync_asks_stripe_when_webhook_never_arrives(self):
        _, payment, _ = self.create_checkout()
        session = {
            "id": "cs_test_123",
            "status": "complete",
            "payment_status": "paid",
            "metadata": {
                "payment_id": str(payment.payment_id),
                "booking_id": str(self.booking.booking_id),
            },
            "currency": "myr",
            "amount_total": 850,
        }
        with patch.object(module3_booking.stripe.checkout.Session, "retrieve", return_value=session):
            result = module3_booking.sync_stripe_payments(self.db, self.passenger)

        self.db.refresh(payment)
        self.assertEqual(result["updated"], 1)
        self.assertEqual(payment.status, PaymentStatus.RECORDED)

    def test_sync_leaves_unfinished_checkout_pending(self):
        _, payment, _ = self.create_checkout()
        with patch.object(
            module3_booking.stripe.checkout.Session,
            "retrieve",
            return_value={"id": "cs_test_123", "status": "open", "payment_status": "unpaid"},
        ):
            module3_booking.sync_stripe_payments(self.db, self.passenger)

        self.db.refresh(payment)
        self.assertEqual(payment.status, PaymentStatus.PENDING)

    def test_async_checkout_completion_waits_for_payment_confirmation(self):
        _, payment, _ = self.create_checkout()
        unpaid_event = {
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_test_123",
                    "metadata": {
                        "payment_id": str(payment.payment_id),
                        "booking_id": str(self.booking.booking_id),
                    },
                    "payment_status": "unpaid",
                    "currency": "myr",
                    "amount_total": 850,
                }
            },
        }

        module3_booking._apply_stripe_checkout_event(unpaid_event, self.db)

        self.db.refresh(payment)
        self.assertEqual(payment.status, PaymentStatus.PENDING)

        unpaid_event["type"] = "checkout.session.async_payment_succeeded"
        unpaid_event["data"]["object"]["payment_status"] = "paid"
        module3_booking._apply_stripe_checkout_event(unpaid_event, self.db)

        self.db.refresh(payment)
        self.assertEqual(payment.status, PaymentStatus.RECORDED)
        self.assertIsNotNone(payment.recorded_at)

    def test_checkout_event_with_wrong_amount_is_rejected(self):
        _, payment, _ = self.create_checkout()
        event = {
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_test_123",
                    "metadata": {
                        "payment_id": str(payment.payment_id),
                        "booking_id": str(self.booking.booking_id),
                    },
                    "payment_status": "paid",
                    "currency": "myr",
                    "amount_total": 1,
                }
            },
        }

        with self.assertRaises(HTTPException) as raised:
            module3_booking._apply_stripe_checkout_event(event, self.db)

        self.assertEqual(raised.exception.status_code, 400)
        self.db.refresh(payment)
        self.assertEqual(payment.status, PaymentStatus.PENDING)

    def test_passenger_can_cancel_checkout_and_retry_after_expiry(self):
        _, payment, _ = self.create_checkout()
        with (
            patch.object(
                module3_booking.stripe.checkout.Session,
                "retrieve",
                return_value=SimpleNamespace(status="open"),
            ),
            patch.object(
                module3_booking.stripe.checkout.Session,
                "expire",
                return_value=SimpleNamespace(status="expired"),
            ) as expire_session,
        ):
            result = module3_booking.cancel_stripe_checkout(
                payment.payment_id,
                self.db,
                self.passenger,
            )

        self.db.refresh(payment)
        self.assertEqual(result["status"], PaymentStatus.FAILED.value)
        self.assertEqual(payment.status, PaymentStatus.FAILED)
        expire_session.assert_called_once_with("cs_test_123")


if __name__ == "__main__":
    unittest.main()
