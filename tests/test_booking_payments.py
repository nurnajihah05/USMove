import unittest
from decimal import Decimal
from unittest.mock import Mock

from fastapi import HTTPException

from models import BookingStatus, PaymentStatus
from module3_booking import record_booking_payment
from schemas_module3 import PaymentCreateRequest


class BookingPaymentTests(unittest.TestCase):
    def setUp(self):
        self.booking = Mock(
            booking_id=7,
            passenger_id=10,
            status=BookingStatus.CONFIRMED,
            estimated_fare=Decimal("8.50"),
            finalized_fare=None,
        )
        self.db = Mock()
        booking_query = Mock()
        booking_query.filter.return_value.first.return_value = self.booking
        self.payment_query = Mock()
        self.payment_query.filter.return_value.first.return_value = None
        self.db.query.side_effect = [booking_query, self.payment_query]
        self.passenger = Mock(user_id=10)

    def test_confirmed_passenger_can_record_cash_payment(self):
        result = record_booking_payment(
            7, PaymentCreateRequest(method="Cash"), self.db, self.passenger
        )

        self.db.add.assert_called_once_with(result)
        self.db.commit.assert_called_once()
        self.assertEqual(result.amount, Decimal("8.50"))
        self.assertEqual(result.status, PaymentStatus.RECORDED)

    def test_electronic_payment_is_rejected_without_gateway(self):
        with self.assertRaises(HTTPException) as raised:
            record_booking_payment(
                7, PaymentCreateRequest(method="Debit Card"), self.db, self.passenger
            )

        self.assertEqual(raised.exception.status_code, 501)
        self.db.add.assert_not_called()

    def test_only_the_booking_passenger_can_pay(self):
        self.passenger.user_id = 11
        with self.assertRaises(HTTPException) as raised:
            record_booking_payment(
                7, PaymentCreateRequest(method="Cash"), self.db, self.passenger
            )

        self.assertEqual(raised.exception.status_code, 403)
        self.db.add.assert_not_called()

    def test_booking_must_be_confirmed_before_payment(self):
        self.booking.status = BookingStatus.PENDING

        with self.assertRaises(HTTPException) as raised:
            record_booking_payment(
                7, PaymentCreateRequest(method="Cash"), self.db, self.passenger
            )

        self.assertEqual(raised.exception.status_code, 400)
        self.db.add.assert_not_called()

    def test_duplicate_payment_is_rejected(self):
        self.payment_query.filter.return_value.first.return_value = Mock()

        with self.assertRaises(HTTPException) as raised:
            record_booking_payment(
                7, PaymentCreateRequest(method="Cash"), self.db, self.passenger
            )

        self.assertEqual(raised.exception.status_code, 409)
        self.db.add.assert_not_called()


if __name__ == "__main__":
    unittest.main()
