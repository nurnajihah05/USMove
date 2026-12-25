import unittest
from decimal import Decimal
from unittest.mock import Mock

from fastapi import HTTPException
from pydantic import ValidationError

from models import BookingStatus, PaymentStatus
from module3_booking import create_manual_payment, confirm_manual_payment
from schemas_module3 import ManualPaymentCreateRequest


class BookingPaymentTests(unittest.TestCase):
    def setUp(self):
        self.booking = Mock(
            booking_id = 7,
            passenger_id = 10,
            status = BookingStatus.COMPLETED,
            estimated_fare = Decimal("8.50"),
            finalized_fare = None,
        )

        self.db = Mock()
        booking_query = Mock()
        booking_query.filter.return_value.first.return_value = self.booking
        self.payment_query = Mock()
        self.payment_query.filter.return_value.first.return_value = None
        self.db.query.side_effect = [booking_query, self.payment_query]
        self.passenger = Mock(user_id = 10)

    def test_completed_passenger_can_submit_bank_transfer(self):
        result = create_manual_payment(
            7, ManualPaymentCreateRequest(method = "Bank Transfer", reference = "TXN123456"), self.db, self.passenger
        )

        self.db.add.assert_called_once_with(result)
        self.db.commit.assert_called_once()
        self.assertEqual(result.amount, Decimal("8.50"))
        self.assertEqual(result.status, PaymentStatus.PENDING)
        self.assertEqual(result.reference, "TXN123456")

    def test_finalized_fare_is_used_when_present(self):
        self.booking.finalized_fare = Decimal("6.00")

        result = create_manual_payment(
            7, ManualPaymentCreateRequest(method = "Cash"), self.db, self.passenger
        )

        self.assertEqual(result.amount, Decimal("6.00"))

    def test_unsupported_method_is_rejected_by_schema(self):
        with self.assertRaises(ValidationError):
            ManualPaymentCreateRequest(method = "Debit Card")

    def test_only_the_booking_passenger_can_pay(self):
        self.passenger.user_id = 11
        with self.assertRaises(HTTPException) as raised:
            create_manual_payment(
                7, ManualPaymentCreateRequest(method = "Cash"), self.db, self.passenger
            )

        self.assertEqual(raised.exception.status_code, 403)
        self.db.add.assert_not_called()

    def test_booking_must_be_completed_before_payment(self):
        self.booking.status = BookingStatus.CONFIRMED

        with self.assertRaises(HTTPException) as raised:
            create_manual_payment(
                7, ManualPaymentCreateRequest(method = "Cash"), self.db, self.passenger
            )

        self.assertEqual(raised.exception.status_code, 400)
        self.db.add.assert_not_called()

    def test_duplicate_payment_is_rejected(self):
        self.payment_query.filter.return_value.first.return_value = Mock()

        with self.assertRaises(HTTPException) as raised:
            create_manual_payment(
                7, ManualPaymentCreateRequest(method = "Cash"), self.db, self.passenger
            )

        self.assertEqual(raised.exception.status_code, 409)
        self.db.add.assert_not_called()

    def test_bank_transfer_without_reference_is_rejected(self):
        with self.assertRaises(HTTPException) as raised:
            create_manual_payment(
                7, ManualPaymentCreateRequest(method = "Bank Transfer"), self.db, self.passenger
            )
        
        self.assertEqual(raised.exception.status_code, 400)
        self.db.add.assert_not_called()

    def test_bank_transfer_with_blank_reference_is_rejected(self):
        with self.assertRaises(HTTPException) as raised:
            create_manual_payment(
                7, ManualPaymentCreateRequest(method = "Bank Transfer", reference = "  "), self.db, self.passenger
            )

        self.assertEqual(raised.exception.status_code, 400)
        self.db.add.assert_not_called()

    def test_cash_does_not_need_a_reference(self):
        result = create_manual_payment(
            7, ManualPaymentCreateRequest(method = "Cash"), self.db, self.passenger
        )

        self.assertIsNone(result.reference)

class PaymentConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.payment = Mock(
            payment_id = 1,
            booking_id = 7,
            method = "Bank Transfer",
            status = PaymentStatus.PENDING,
        )
        booking = Mock(booking_id = 7, trip_id = 3)
        trip = Mock(trip_id = 3, driver_id = 20)

        queries = []
        for found in (self.payment, booking, trip):
            query = Mock()
            query.filter.return_value.first.return_value = found
            queries.append(query)

        self.db = Mock()
        self.db.query.side_effect = queries
        self.driver = Mock(user_id = 20)

    def test_trip_driver_can_confirm_pending_payment(self):
        result = confirm_manual_payment(1, self.db, self.driver)

        self.assertEqual(result.status, PaymentStatus.RECORDED)
        self.assertIsNotNone(result.recorded_at)
        self.db.commit.assert_called_once()

    def test_other_driver_cannot_confirm(self):
        self.driver.user_id = 21
        with self.assertRaises(HTTPException) as raised:
            confirm_manual_payment(1, self.db, self.driver)

        self.assertEqual(raised.exception.status_code, 403)
        self.db.commit.assert_not_called()

    def test_only_pending_payments_can_be_confirmed(self):
        self.payment.status = PaymentStatus.RECORDED
        with self.assertRaises(HTTPException) as raised:
            confirm_manual_payment(1, self.db, self.driver)

        self.assertEqual(raised.exception.status_code, 400)
        self.db.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
