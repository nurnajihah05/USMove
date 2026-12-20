import unittest
from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (
    DriverDocument,
    User,
    UserRole,
    Vehicle,
    VerificationStatus,
)
from module1_auth_profile import promote_pending_driver_applicants, register_student
from module2_trip import SUPPORTED_LOCATIONS, create_trip
from schemas import UserRegisterRequest
from schemas_module2 import TripCreateRequest


class DriverApplicationTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=engine)
        self.addCleanup(engine.dispose)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(self.db.close)

    def make_user(self, email, role=UserRole.PASSENGER):
        return User(
            full_name="Test Student",
            email=email,
            password_hash="unused",
            role=role,
            is_verified=True,
        )

    def test_registration_preserves_driver_role_selection(self):
        payload = UserRegisterRequest(
            full_name="Test Driver",
            email="driver@student.usm.my",
            password="SecurePass123",
            confirm_password="SecurePass123",
            intended_role=UserRole.DRIVER,
        )

        with patch("module1_auth_profile.send_verification_email"):
            register_student(payload, self.db)

        user = self.db.query(User).filter(User.email == payload.email).first()
        self.assertEqual(user.role, UserRole.DRIVER)

    def test_pending_applicants_become_drivers_but_rejected_applicants_do_not(self):
        pending = self.make_user("pending@student.usm.my")
        pending.documents = DriverDocument(
            driving_licence_path="licence.pdf",
            road_tax_path="roadtax.pdf",
            status=VerificationStatus.PENDING,
        )
        pending.vehicle = Vehicle(
            car_model="Test Car",
            licence_plate="TEST123",
            max_seats=4,
        )
        rejected = self.make_user("rejected@student.usm.my")
        rejected.documents = DriverDocument(
            driving_licence_path="rejected-licence.pdf",
            road_tax_path="rejected-roadtax.pdf",
            status=VerificationStatus.REJECTED,
        )
        self.db.add_all([pending, rejected])
        self.db.commit()

        promote_pending_driver_applicants(self.db)
        self.db.refresh(pending)
        self.db.refresh(rejected)

        self.assertEqual(pending.role, UserRole.DRIVER)
        self.assertEqual(rejected.role, UserRole.PASSENGER)

        payload = TripCreateRequest(
            origin=SUPPORTED_LOCATIONS[0],
            destination=SUPPORTED_LOCATIONS[1],
            departure_datetime=datetime.now() + timedelta(days=1),
            available_seats=1,
            total_fare=Decimal("10.00"),
        )
        with self.assertRaises(HTTPException) as raised:
            create_trip(payload, self.db, pending)
        self.assertEqual(raised.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
